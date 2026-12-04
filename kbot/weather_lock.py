"""Locked outcomes: buy the side the station's own readings have already decided.

Rules declared 2026-12-04, before this was run.

The daily high can only go up. Once the highest ASOS reading so far today
(local standard time, readings at least 10 minutes old at the quote) is past a
bracket, that bracket's result is fixed:

* "above f" (YES needs a high of f+1 or more): YES is locked once L >= f + 1.
* "a to b": NO is locked once L >= b + 1.
* "below c" (YES needs c-1 or less): NO is locked once L >= c.

where L = round(highest reading) - 1, a degree of slack for rounding and for
the climate report differing from the hourly readings.

Trades, one per market, held to settlement, 10 contracts:
* lock_any: at the first hourly quote where the outcome is locked, buy the
  locked side at its ask (the price is at most 99c on Kalshi).
* lock_le97 / lock_le95: the first locked quote whose ask is at most 97c / 95c.
* mkt_99: control without the readings: the first quote whose mid is at least
  98.5c, buying that side.
Costs: the ask, plus a second version with 1c slippage (capped at 99c), plus
Kalshi's taker fee. Reported by period (Dec-May, Jun-Aug, Sep-Dec) and by
city, with the number of losses: the only risk is a settlement that disagrees.

  python -m kbot.weather_lock
"""
from __future__ import annotations

import argparse
import gzip
import json
import math
from collections import defaultdict
from datetime import date, datetime, timezone
from pathlib import Path

import numpy as np

from .strategy import taker_fee
from .weather_data import CITIES
from .weather_study import CAL_END, STD_OFFSET, VAL_END, ev_date, load_asos

OBS_DELAY = 600


def locked_side(m, L):
    st, f, c = m["strike_type"], m["floor"], m["cap"]
    if st == "greater" and L >= f + 1:
        return "yes"
    if st == "between" and L >= c + 1:
        return "no"
    if st == "less" and L >= c:
        return "no"
    return None


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="data/weather")
    ap.add_argument("--out", default="reports/weather_lock.json")
    a = ap.parse_args(argv)
    trades = defaultdict(list)        # rule -> [(period, city, pnl_ask, pnl_slip, ask, hours_after_lock)]
    asks_at_lock = []
    for series, (stn, _lat, _lon, tz) in CITIES.items():
        mp, apth = Path(a.data) / f"{series}.jsonl.gz", Path(a.data) / "wx" / f"{stn}_asos.csv.gz"
        if not (mp.exists() and apth.exists()):
            continue
        ats, atf = load_asos(apth)
        off = STD_OFFSET[tz] * 3600
        for l in gzip.open(mp, "rt"):
            if not l.strip():
                continue
            m = json.loads(l)
            if m["result"] not in ("yes", "no") or not m["candles"]:
                continue
            d = ev_date(m["event"])
            period = "calibration" if d < CAL_END else ("validation" if d < VAL_END else "holdout")
            day0 = int(datetime(d.year, d.month, d.day, tzinfo=timezone.utc).timestamp()) - off
            done = set()
            lock_t = None
            for t, yb, ya, _, _ in m["candles"]:
                if yb is None or ya is None or ya < yb or t >= m["close_ts"]:
                    continue
                side_q = None
                if t > day0:
                    i0, i1 = np.searchsorted(ats, day0), np.searchsorted(ats, t - OBS_DELAY, side="right")
                    if i1 > i0:
                        side_q = locked_side(m, round(float(atf[i0:i1].max())) - 1)
                cands = []
                if side_q:
                    lock_t = lock_t or t
                    ask = ya if side_q == "yes" else round(1 - yb, 4)
                    cands += [("lock_any", side_q, ask)]
                    if ask <= 0.97:
                        cands.append(("lock_le97", side_q, ask))
                    if ask <= 0.95:
                        cands.append(("lock_le95", side_q, ask))
                    if "lock_any" not in done:
                        asks_at_lock.append(ask)
                mid = (yb + ya) / 2
                if mid >= 0.985:
                    cands.append(("mkt_99", "yes", ya))
                elif mid <= 0.015:
                    cands.append(("mkt_99", "no", round(1 - yb, 4)))
                for rule, side, ask in cands:
                    if rule in done or ask <= 0 or ask > 0.99:
                        continue
                    done.add(rule)
                    win = (m["result"] == side)
                    p1 = (1.0 if win else 0.0) - ask - taker_fee(ask, 10)
                    s = min(ask + 0.01, 0.99)
                    p2 = (1.0 if win else 0.0) - s - taker_fee(s, 10)
                    trades[rule].append((period, series, p1, p2, ask, (t - lock_t) / 3600 if lock_t else math.nan,
                                         m["ticker"]))
    rep = {"asks_at_first_lock": {}}
    aa = np.array(asks_at_lock)
    for lo, hi in ((0, 0.9), (0.9, 0.95), (0.95, 0.97), (0.97, 0.98), (0.98, 0.99), (0.99, 1.01)):
        rep["asks_at_first_lock"][f"{lo:.2f}-{hi:.2f}"] = int(((aa >= lo) & (aa < hi)).sum())
    for rule, tr in trades.items():
        for per in ("calibration", "validation", "holdout", "all"):
            v = [x for x in tr if per == "all" or x[0] == per]
            if not v:
                continue
            p1, p2 = np.array([x[2] for x in v]), np.array([x[3] for x in v])
            rep.setdefault(rule, {})[per] = dict(
                trades=len(v), losses=int((p1 < 0).sum()), mean_ask_c=round(float(np.mean([x[4] for x in v])) * 100, 2),
                per_contract_c=round(float(p1.mean()) * 100, 3), net_usd_10=round(float(p1.sum()) * 10, 2),
                per_contract_slip_c=round(float(p2.mean()) * 100, 3), net_usd_10_slip=round(float(p2.sum()) * 10, 2),
                losers=[x[6] for x in v if x[2] < 0][:10])
        cities = defaultdict(list)
        for x in tr:
            cities[x[1]].append(x[2])
        rep[rule]["by_city_c"] = {c: [len(v), round(float(np.mean(v)) * 100, 3), int((np.array(v) < 0).sum())]
                                  for c, v in cities.items()}
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(rep, indent=1))
    print(json.dumps(rep, indent=1))


if __name__ == "__main__":
    main()
