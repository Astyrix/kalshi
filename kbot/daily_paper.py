"""Forward paper test of the gold/oil tail-NO rules (frozen 2026-12-04).

The 2 rules in kbot/daily_rules.json passed the daily mass search's holdout
(Sep-Dec 2026, 39 million rules scored, Holm-corrected). Both buy NO on a far
"above X" rung of a gold (or 40-rung oil) ladder whose YES trades under 3.5c,
only for events that settle on a Monday or Tuesday. Nothing here is tuned on
live data.

Once an hour, just after Kalshi's hourly candle closes, for every open market
of the series the rules can reach (gold, oil):
* rebuild every market's hourly candles for its event, compute the same
  features as the backtest (kbot.daily_mass.market_rows);
* if a rule fires on the hour just closed and the market is not held, paper
  buy 10 NO at the live NO ask + 1c (at most 99c), and log the depth at the best
  YES bid;
* settle held markets from Kalshi's result.

Paper only: no orders are sent. State in state/daily_paper/.

  python -m kbot.daily_paper --minutes 115
"""
from __future__ import annotations

import argparse
import json
import math
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from .daily_mass import NAMES, SERIES, event_quotes, market_rows
from .strategy import taker_fee
from .weather_data import Client, f, ts
from .weather_mass import entry
from .weather_paper import in_box

RULES = Path(__file__).with_name("daily_rules.json")
STATE = Path("state/daily_paper")
QTY = 10
LIVE_SERIES = ["KXGOLDD", "KXWTI"]       # the only ladders with 34+ rungs; rule 1 is gold only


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


def open_markets(cl, series):
    out, cursor = [], None
    while True:
        p = {"series_ticker": series, "status": "open", "limit": 1000}
        if cursor:
            p["cursor"] = cursor
        d = cl.get("markets", p) or {}
        out += d.get("markets") or []
        cursor = d.get("cursor")
        if not cursor or not d.get("markets"):
            return out


def cycle(cl, rules, st, log):
    tnow = int(time.time())
    hour_end = tnow - tnow % 3600
    for series in LIVE_SERIES:
        si = SERIES.index(series)
        recs = []
        for m in open_markets(cl, series):
            rec = dict(ticker=m["ticker"], event=m["event_ticker"], strike_type=m.get("strike_type"),
                       floor=f(m.get("floor_strike")), cap=f(m.get("cap_strike")), open_ts=ts(m["open_time"]),
                       close_ts=ts(m["close_time"]))
            if rec["strike_type"] not in ("between", "greater", "less"):
                continue
            rec["candles"] = [c for c in cl.candles(series, {**m, "close_time": datetime.fromtimestamp(
                min(tnow, rec["close_ts"]), timezone.utc).isoformat()}) if c[0] <= hour_end]
            recs.append(rec)
        evq = event_quotes(recs)
        for m in recs:
            if m["ticker"] in st or not m["candles"]:
                continue
            rows = list(market_rows(m, evq[m["event"]], si))
            if not rows or rows[-1][0] != hour_end:
                continue
            _, x, _ = rows[-1]
            hits = [i for i, r in enumerate(rules["rules"]) if in_box(x, r, rules["edges"], NAMES)]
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
    a = ap.parse_args(argv)
    rules = json.loads(RULES.read_text())
    log = lambda s: print(f"{datetime.now(timezone.utc).isoformat(timespec='seconds')} {s}", flush=True)
    log(f"gold/oil tail-NO paper: {len(rules['rules'])} rules on {', '.join(LIVE_SERIES)}")
    cl = Client()
    st = load_state()
    end = time.time() + a.minutes * 60
    last = None
    while time.time() < end:
        tnow = int(time.time())
        h = tnow - tnow % 3600
        if h != last and tnow % 3600 >= 120:              # once per hour, 2 min after the candle closes
            last = h
            try:
                cycle(cl, rules, st, log)
            except Exception as e:                        # keep running through API hiccups
                log(f"cycle error: {e!r}")
            log(f"summary {json.dumps(save_state(st))}")
        time.sleep(20)


if __name__ == "__main__":
    main()
