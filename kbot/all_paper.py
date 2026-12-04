"""Forward paper test of the all-category tail-NO rules (frozen 2026-12-04).

The 2 rules in kbot/all_rules.json passed the all-category mass search's
holdout (29 million rules over 1.18 million markets, Holm-corrected). Both buy
NO on a market whose YES mid is under 5c:
* rule 0: politics, elections and world events whose quoted mids sum to
  94.5-100.5%;
* rule 1: sub-cent spreads in events with fewer than 10 quoted markets.
Nothing here is tuned on live data.

Once an hour, 2 minutes after Kalshi's hourly candle closes:
* list open markets (no multivariate combos, not the excluded series) that close
  within 170 hours, and keep the events that could qualify from their listed
  quotes (a loose pre-filter);
* fetch those events' hourly candles (batch endpoint) and compute the
  backtest's features with the backtest's code (kbot.all_mass.market_rows),
  binned as float32 like the search;
* if a rule fires on the hour just closed at one of the declared hours-left
  points and the market is not held, paper buy 10 NO at the live NO ask + 1c
  (at most 99c), and log the depth at the best YES bid;
* settle held markets from Kalshi's result.

Paper only: no orders are sent. State in state/all_paper/.

  python -m kbot.all_paper --minutes 115
"""
from __future__ import annotations

import argparse
import json
import math
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from .all_mass import CAT_GROUP, NAMES, Slow, candle_rows, event_mids, excluded, market_rows, series_of, ts
from .strategy import taker_fee
from .weather_data import f
from .weather_mass import entry
from .weather_paper import in_box

RULES = Path(__file__).with_name("all_rules.json")
STATE = Path("state/all_paper")
SERIES_CATS = Path("data/allk/series.json")
QTY = 10


def load_state():
    STATE.mkdir(parents=True, exist_ok=True)
    p = STATE / "trades.json"
    return json.loads(p.read_text()) if p.exists() else {}


def save_state(st):
    (STATE / "trades.json").write_text(json.dumps(st, indent=1))
    done = [t for t in st.values() if t.get("pnl") is not None]
    pn = [t["pnl"] for t in done]
    by_rule = defaultdict(list)
    for t in done:
        for r in t["rules"]:
            by_rule[r].append(t["pnl"])
    summ = dict(updated=datetime.now(timezone.utc).isoformat(timespec="seconds"), trades=len(st), settled=len(done),
                open=len(st) - len(done), losses=sum(1 for p in pn if p < 0),
                net_usd=round(sum(pn) * QTY, 2), per_contract_c=round(float(np.mean(pn)) * 100, 3) if pn else None,
                by_rule={str(k): dict(n=len(v), losses=sum(1 for p in v if p < 0), net_usd=round(sum(v) * QTY, 2))
                         for k, v in sorted(by_rule.items())})
    (STATE / "summary.json").write_text(json.dumps(summ, indent=1))
    return summ


class Cats:
    """Series -> category group, from the search's series list; new series looked up once and cached."""

    def __init__(self, cl):
        self.cl = cl
        self.p = STATE / "series_cats.json"
        self.c = json.loads(SERIES_CATS.read_text()) if SERIES_CATS.exists() else {}
        if self.p.exists():
            self.c.update(json.loads(self.p.read_text()))

    def group(self, s):
        if s not in self.c:
            d = self.cl.get(f"series/{s}", {}) or {}
            self.c[s] = (d.get("series") or {}).get("category")
            STATE.mkdir(parents=True, exist_ok=True)
            self.p.write_text(json.dumps({k: v for k, v in self.c.items()}))
        return CAT_GROUP.get(self.c[s], 5)


def open_markets(cl, tnow):
    out, cursor = {}, None
    while True:
        p = {"status": "open", "max_close_ts": tnow + 170 * 3600, "limit": 1000, "mve_filter": "exclude"}
        if cursor:
            p["cursor"] = cursor
        d = cl.get("markets", p) or {}
        for m in d.get("markets") or []:
            out[m["ticker"]] = m
        cursor = d.get("cursor")
        if not cursor:
            return list(out.values())


def cycle(cl, cats, rules, st, log):
    tnow = int(time.time())
    hour_end = tnow - tnow % 3600
    ms = [m for m in open_markets(cl, tnow) if not excluded(series_of(m["event_ticker"]))]
    by_ev = defaultdict(list)
    for m in ms:
        by_ev[m["event_ticker"]].append(m)
    events = set()
    for m in ms:                                  # loose pre-filter on the listed quotes
        yb, ya = f(m.get("yes_bid_dollars")), f(m.get("yes_ask_dollars"))
        if m["ticker"] in st or yb is None or ya is None or (yb + ya) / 2 >= 0.07:
            continue
        ev = m["event_ticker"]
        if cats.group(series_of(ev)) == 1 or (ya - yb < 0.015 and len(by_ev[ev]) < 15):
            events.add(ev)
    need = [m for ev in sorted(events) for m in by_ev[ev]]
    candles = {}
    for i in range(0, len(need), 40):
        bt = need[i:i + 40]
        d = cl.get("markets/candlesticks", {"market_tickers": ",".join(m["ticker"] for m in bt), "period_interval": 60,
                                             "start_ts": hour_end - 26 * 3600, "end_ts": hour_end}) or {}
        for x in d.get("markets") or []:
            candles[x["market_ticker"]] = [c for c in candle_rows(x.get("candlesticks") or []) if c[0] <= hour_end]
    fired = 0
    for ev in sorted(events):
        recs = [dict(ticker=m["ticker"], event=ev, series=series_of(ev), strike_type=m.get("strike_type"),
                     open_ts=ts(m["open_time"]), close_ts=ts(m["close_time"]), cat=cats.group(series_of(ev)),
                     candles=candles.get(m["ticker"], [])) for m in by_ev[ev]]
        evm = event_mids(recs)[ev]
        for r in recs:
            if r["ticker"] in st or not r["candles"]:
                continue
            rows = list(market_rows(r, evm, None))
            if not rows or rows[-1][0] != hour_end:
                continue
            x = [float(v) for v in np.array(rows[-1][1], dtype=np.float32)]    # binned as float32, like the search
            hits = [i for i, ru in enumerate(rules["rules"]) if in_box(x, ru, rules["edges"], NAMES)]
            if not hits:
                continue
            fired += 1
            book = cl.get(f"markets/{r['ticker']}/orderbook", {}) or {}
            o = book.get("orderbook_fp") or book.get("orderbook") or {}
            yes = [(float(p), float(q)) for p, q in (o.get("yes_dollars") or o.get("yes") or [])]
            if not yes:
                log(f"{r['ticker']}: rule {hits} fired but no YES bid (NO not offered)")
                continue
            ybid, depth = yes[-1]
            ask = round(1 - ybid, 4)
            px = entry(ask)
            if math.isnan(px):
                continue
            st[r["ticker"]] = dict(ticker=r["ticker"], series=r["series"], rules=hits, signal_hour=hour_end,
                                   entered=tnow, no_ask=ask, price=px, fee=taker_fee(px, QTY) / QTY,
                                   depth_at_best_yes_bid=depth, close_ts=r["close_ts"],
                                   features={n: (None if isinstance(v, float) and math.isnan(v) else round(v, 4))
                                             for n, v in zip(NAMES, x)}, result=None, pnl=None)
            log(f"PAPER BUY {QTY} NO {r['ticker']} at {px:.3f} (ask {ask:.3f}, {depth:.0f} YES bid at {ybid:.3f}); rules {hits}")
    log(f"cycle: {len(ms)} open markets, {len(events)} candidate events, {len(need)} markets read, {fired} fired")
    for tk, tr in st.items():
        if tr["pnl"] is None and tr["close_ts"] < tnow:
            m = (cl.get(f"markets/{tk}", {}) or {}).get("market") or {}
            if m.get("result") in ("yes", "no"):
                tr["result"] = m["result"]
                tr["pnl"] = round((1.0 if m["result"] == "no" else 0.0) - tr["price"] - tr["fee"], 4)
                log(f"SETTLED {tk}: {m['result']}, {tr['pnl'] * 100:+.1f}c/contract")


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--minutes", type=float, default=115)
    ap.add_argument("--once", action="store_true")
    a = ap.parse_args(argv)
    rules = json.loads(RULES.read_text())
    log = lambda s: print(f"{datetime.now(timezone.utc).isoformat(timespec='seconds')} {s}", flush=True)
    log(f"all-category tail-NO paper: {len(rules['rules'])} rules")
    cl = Slow(1.0)
    cats = Cats(cl)
    st = load_state()
    if a.once:
        cycle(cl, cats, rules, st, log)
        log(f"summary {json.dumps(save_state(st))}")
        return
    end = time.time() + a.minutes * 60
    last = None
    while time.time() < end:
        tnow = int(time.time())
        h = tnow - tnow % 3600
        if h != last and tnow % 3600 >= 120:              # once per hour, 2 min after the candle closes
            last = h
            try:
                cycle(cl, cats, rules, st, log)
            except Exception as e:                        # keep running through API hiccups
                log(f"cycle error: {e!r}")
            log(f"summary {json.dumps(save_state(st))}")
        time.sleep(20)


if __name__ == "__main__":
    main()
