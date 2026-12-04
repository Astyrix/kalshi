"""Forward paper test of the weather tail-NO rules (frozen 2026-12-04).

The 14 rules in kbot/weather_rules.json passed the weather mass search's
holdout (Sep-Dec 2026). All buy NO on a bracket whose YES trades at 1-2c, in
conditions where the forecast and the tape say the bracket is near impossible.
Nothing here is tuned on live data.

Once an hour, just after Kalshi's hourly candle closes, for every open
daily-high market in the 11 cities:
* rebuild the market's hourly candles (Kalshi), the latest NBS forecast runs
  (Iowa State IEM) and today's station readings (api.weather.gov), and compute
  the same features as the backtest (kbot.weather_mass.market_rows);
* if any rule fires on the hour just closed and the market is not held, paper
  buy 10 NO at the live NO ask + 1c (at most 99c), and log the depth at the best
  YES bid (what a larger order could take);
* settle held markets from Kalshi's result.

Paper only: no orders are sent. State in state/weather_paper/.

  python -m kbot.weather_paper --minutes 115
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import math
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import requests

from .strategy import taker_fee
from .weather_data import CITIES, Client, f, ts
from .weather_mass import NAMES, calibrate, entry, market_rows
from .weather_study import STD_OFFSET, ev_date, load_asos, load_nbs, parse_nbs

RULES = Path(__file__).with_name("weather_rules.json")
STATE = Path("state/weather_paper")
QTY = 10


def now_ts():
    return int(time.time())


class Feeds:
    def __init__(self):
        self.s = requests.Session()
        self.s.headers["User-Agent"] = "kbot-research/0.1"

    def _get(self, url, params=None, tries=5):
        for k in range(tries):
            try:
                r = self.s.get(url, params=params, timeout=60)
                if r.status_code == 200:
                    return r
            except requests.RequestException:
                pass
            time.sleep(10 * (k + 1))
        return None

    def nbs(self, stn):
        n = datetime.now(timezone.utc)
        r = self._get("https://mesonet.agron.iastate.edu/cgi-bin/request/mos.py",
                      {"station": stn, "model": "NBS", "sts": (n - timedelta(days=3)).strftime("%Y-%m-%dT%H:00Z"),
                       "ets": (n + timedelta(hours=1)).strftime("%Y-%m-%dT%H:00Z"), "format": "csv"})
        if r is None or "ftime" not in r.text[:500]:
            return None
        return parse_nbs(csv.DictReader(io.StringIO(r.text)))

    def obs(self, stn, since):
        r = self._get(f"https://api.weather.gov/stations/{stn}/observations",
                      {"start": datetime.fromtimestamp(since, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")})
        if r is None:
            return None
        t_, f_ = [], []
        for ft in r.json().get("features", []):
            p = ft["properties"]
            v = (p.get("temperature") or {}).get("value")
            if v is None:
                continue
            t_.append(ts(p["timestamp"]))
            f_.append(v * 9 / 5 + 32)
        o = np.argsort(t_)
        return np.array(t_)[o], np.array(f_)[o]


def in_box(x, rule, edges, names=NAMES):
    for c, lo, hi in zip(rule["cols"], rule["lo"], rule["hi"]):
        v = x[names.index(c)]
        if v is None or (isinstance(v, float) and math.isnan(v)):
            return False
        b = int(np.searchsorted(edges[c], v, side="right"))
        if not (lo <= b <= hi):
            return False
    return True


def load_state():
    STATE.mkdir(parents=True, exist_ok=True)
    p = STATE / "trades.json"
    return json.loads(p.read_text()) if p.exists() else {}


def save_state(st):
    (STATE / "trades.json").write_text(json.dumps(st, indent=1))
    done = [t for t in st.values() if t.get("pnl") is not None]
    pn = [t["pnl"] for t in done]
    summ = dict(updated=datetime.now(timezone.utc).isoformat(timespec="seconds"), trades=len(st), settled=len(done),
                open=len(st) - len(done), losses=sum(1 for p in pn if p < 0),
                net_usd=round(sum(pn) * QTY, 2), per_contract_c=round(float(np.mean(pn)) * 100, 3) if pn else None)
    (STATE / "summary.json").write_text(json.dumps(summ, indent=1))
    return summ


def cycle(cl, feeds, rules, cal, st, log):
    tnow = now_ts()
    hour_end = tnow - tnow % 3600                      # the hourly candle that just closed
    for series, (stn, _lat, _lon, tz) in CITIES.items():
        if series not in cal:
            continue
        bias, k = cal[series]
        off = STD_OFFSET[tz] * 3600
        d = cl.get("markets", {"series_ticker": series, "status": "open", "limit": 200}) or {}
        mk = d.get("markets") or []
        if not mk:
            continue
        nbs = feeds.nbs(stn)
        time.sleep(2)
        if not nbs:
            log(f"{series}: no NBS")
            continue
        days = sorted({ev_date(m["event_ticker"]) for m in mk})
        d0 = days[0]
        since = int(datetime(d0.year, d0.month, d0.day, tzinfo=timezone.utc).timestamp()) - off - 3600
        ob = feeds.obs(stn, since)
        if ob is None:
            log(f"{series}: no observations")
            continue
        ats, atf = ob
        recs = []
        for m in mk:
            rec = dict(ticker=m["ticker"], event=m["event_ticker"], strike_type=m.get("strike_type"),
                       floor=f(m.get("floor_strike")), cap=f(m.get("cap_strike")), open_ts=ts(m["open_time"]),
                       close_ts=ts(m["close_time"]))
            rec["candles"] = [c for c in cl.candles(series, {**m, "close_time": datetime.fromtimestamp(
                min(tnow, rec["close_ts"]), timezone.utc).isoformat()}) if c[0] <= hour_end]
            recs.append(rec)
        evq = defaultdict(lambda: defaultdict(list))
        for m in recs:
            for t, yb, ya, *_ in m["candles"]:
                if yb is not None and ya is not None and ya >= yb:
                    evq[m["event"]][t].append(((yb + ya) / 2, m["ticker"]))
        for m in recs:
            dd = ev_date(m["event"])
            if m["ticker"] in st or dd not in nbs or not m["candles"]:
                continue
            rows = list(market_rows(m, nbs[dd], ats, atf, bias, k, off, evq[m["event"]]))
            if not rows or rows[-1][0] != hour_end:
                continue
            t, x, _ = rows[-1]
            hits = [i for i, r in enumerate(rules["rules"]) if in_box(x, r, rules["edges"])]
            if not hits:
                continue
            book = cl.get(f"markets/{m['ticker']}/orderbook") or {}
            o = book.get("orderbook_fp") or book.get("orderbook") or {}
            yes = [(float(p), float(q)) for p, q in (o.get("yes_dollars") or o.get("yes") or [])]
            if not yes:
                log(f"{m['ticker']}: rule {hits} fired but no YES bid (NO not offered)")
                continue
            ybid, depth = yes[-1]
            ask = round(1 - ybid, 4)
            px = entry(ask)
            if math.isnan(px):
                continue
            st[m["ticker"]] = dict(ticker=m["ticker"], series=series, rules=hits, signal_hour=hour_end,
                                   entered=tnow, no_ask=ask, price=px, fee=taker_fee(px, QTY) / QTY,
                                   depth_at_best_yes_bid=depth, close_ts=m["close_ts"],
                                   features={n: (None if isinstance(v, float) and math.isnan(v) else round(v, 4))
                                             for n, v in zip(NAMES, x)}, result=None, pnl=None)
            log(f"PAPER BUY {QTY} NO {m['ticker']} at {px:.2f} (ask {ask:.2f}, {depth:.0f} YES bid at {ybid:.2f}); rules {hits}")
    # settle
    for tk, tr in st.items():
        if tr["pnl"] is None and tr["close_ts"] < tnow:
            m = (cl.get(f"markets/{tk}") or {}).get("market") or {}
            if m.get("result") in ("yes", "no"):
                tr["result"] = m["result"]
                tr["pnl"] = round((1.0 if m["result"] == "no" else 0.0) - tr["price"] - tr["fee"], 4)
                log(f"SETTLED {tk}: {m['result']}, {tr['pnl'] * 100:+.1f}c/contract")


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--minutes", type=float, default=115)
    ap.add_argument("--data", default="data/weather")
    a = ap.parse_args(argv)
    rules = json.loads(RULES.read_text())
    cal = {}
    for series, (stn, _lat, _lon, tz) in CITIES.items():
        mp, nb = Path(a.data) / f"{series}.jsonl.gz", Path(a.data) / "wx" / f"{stn}_NBS.csv.gz"
        if mp.exists() and nb.exists():
            import gzip
            ms = [json.loads(l) for l in gzip.open(mp, "rt") if l.strip()]
            c = calibrate(ms, load_nbs(nb), STD_OFFSET[tz] * 3600)
            if c:
                cal[series] = c
    log = lambda s: print(f"{datetime.now(timezone.utc).isoformat(timespec='seconds')} {s}", flush=True)
    log(f"weather tail-NO paper: {len(rules['rules'])} rules, {len(cal)} cities calibrated")
    cl, feeds = Client(), Feeds()
    st = load_state()
    end = time.time() + a.minutes * 60
    last = None
    while time.time() < end:
        tnow = now_ts()
        h = tnow - tnow % 3600
        if h != last and tnow % 3600 >= 90:              # once per hour, 90 s after the candle closes
            last = h
            try:
                cycle(cl, feeds, rules, cal, st, log)
            except Exception as e:                       # keep running through API hiccups
                log(f"cycle error: {e!r}")
            log(f"summary {json.dumps(save_state(st))}")
        time.sleep(20)


if __name__ == "__main__":
    main()
