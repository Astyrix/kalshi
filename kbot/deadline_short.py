"""Short-dated deadline NO: buy NO only when the deadline is 7-30 days away.

Declared 2026-12-07 (~16:50 UTC), before the rule below was run on any data.

Where the lead comes from (exploration, so it is not evidence): kbot.kalshi_nothing passed
(1,198 trades, +5.6c a contract, t 4.55), with capital tied up a median 92 days. Splitting
its trades by days to the deadline at entry (computed 2026-12-07 after the result, five
buckets) gave: 7-30 days +5.3c a contract, t 2.25 over 142 events, about 96% a year on
capital held; 31-90 days +2.2c, t 1.07; 91-180 +6.1c, t 2.79; 181-365 +8.4c, t 4.10; 365+
+10.0c, t 2.19. If the short end holds, the same edge turns capital over several times
faster. One bucket of five, picked after looking, so it needs an independent check.
(A first split by days held was discarded: markets that resolve YES close early, so days
held depends on the outcome.)

Rule (a strategy, not a slice of old entries): on the 1st of each month 00:00 UTC, every
open deadline market (opened 2+ days earlier, still open) whose deadline is 7 to 30 days
away and whose YES price is 5-40c gets one NO buy, held to resolution. Once per market.

Verdict, once: Polymarket (kbot.poly_nothing's universe, primary group, data already on
disk; its full-period test failed at +0.07c, t 0.04, and this window was never split out).
Deadline = endDate; YES price = last CLOB point in the 48 h before the snapshot; buy NO
at 1 - p + 1c, no fee. Profit summed per event. PASS if the mean per event is above 0, t
over events >= 2 and both halves (by entry date) positive.

Reported only: the same with Kalshi's taker fee; the same rule on Kalshi's kalshi_nothing
universe (not independent: the lead came from it) and on deadline_oos's universe (other
wordings, independent but small), with kalshi_nothing's prices (NO at 1 - YES bid plus fee).

  python -m kbot.deadline_short run      # writes reports/deadline_short.json

Result (2026-12-07, first and only run): FAIL. Polymarket: 596 trades on 472 events,
+1.5c a contract, t 1.02, first half +$10.9, second half -$1.8 (with Kalshi's fee +0.6c,
t 0.40). Reported: Kalshi kalshi_nothing universe +4.8c, t 2.73 over 202 events (not
independent: the lead came from it); deadline_oos universe +2.6c, t 0.48 over 29 events.
The short end is not confirmed: keep deadline NO as declared (all deadlines 7+ days out),
and do not size toward the 7-30 day window.
"""
from __future__ import annotations

import argparse
import json
import math
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

from . import deadline_oos as do
from . import kalshi_nothing as kn
from . import poly_nothing as pn
from .strategy import taker_fee

LO, HI = 7, 30
REPORT = Path("reports/deadline_short.json")


def poly_entries(U, H, band=pn.BAND):
    out = []
    for m in U:
        h = sorted(H.get(m["id"]) or [])
        if not h:
            continue
        s0, c0, e0 = pn.ts(m["startDate"]), pn.ts(m["closedTime"]), pn.ts(m["endDate"])
        for d in pn.snaps():
            left = (e0 - d) / 86400
            if not (s0 + 2 * 86400 <= d < c0 and LO <= left <= HI):
                continue
            pts = [p for t, p in h if d - 48 * 3600 <= t <= d]
            if not pts:
                continue
            p = pts[-1]
            if band[0] <= p <= band[1]:
                op = [float(x) for x in pn.jl(m["outcomePrices"])]
                if len(op) != 2:
                    break
                out.append(dict(id=m["id"], event=m.get("event") or m["id"], d=d, p=p, no=op[1],
                                days=max(1.0, (c0 - d) / 86400)))
                break
    return out


def kalshi_entries(U, C, S, band=kn.BAND):
    out = []
    for m in U:
        cs = C.get(m["ticker"]) or []
        o, c = kn.ts(m["open_time"]), kn.ts(m["close_time"])
        for d in S:
            left = (m["deadline"] - d) / 86400
            if not (o + 2 * 86400 <= d < c and LO <= left <= HI):
                continue
            q = [(t, b, a) for t, b, a in cs if d - 48 * 3600 < t <= d and b is not None and a is not None and 0 < a - b <= 0.10]
            if not q:
                continue
            t, b, a = max(q)
            p = (a + b) / 2
            if band[0] <= p <= band[1]:
                buy = 1 - b
                out.append(dict(ticker=m["ticker"], event=m["event"], d=d, p=p, buy=buy, fee=taker_fee(buy, 100),
                                no=1.0 if m["result"] == "no" else 0.0, days=max(1.0, (c - d) / 86400)))
                break
    return out


def summarize(E, pnl):
    if not E:
        return {"trades": 0}
    ev = defaultdict(float)
    for e, x in zip(E, pnl):
        ev[e["event"]] += x
    v = list(ev.values())
    n = len(v)
    mu = sum(v) / n
    sd = math.sqrt(sum((x - mu) ** 2 for x in v) / (n - 1)) if n > 1 else 0
    med = sorted(e["d"] for e in E)[len(E) // 2]
    h1 = sum(x for e, x in zip(E, pnl) if e["d"] < med)
    h2 = sum(x for e, x in zip(E, pnl) if e["d"] >= med)
    cap = sum(e["capital"] * e["days"] for e in E)
    return dict(trades=len(E), events=n, yes_rate=round(sum(e["no"] < 0.5 for e in E) / len(E), 4),
                mean_yes=round(sum(e["p"] for e in E) / len(E), 4), per_contract_c=round(100 * sum(pnl) / len(E), 2),
                total=round(sum(pnl), 2), mean_per_event=round(mu, 4),
                t_events=round(mu / sd * math.sqrt(n), 2) if sd else None, half1=round(h1, 2), half2=round(h2, 2),
                median_entry=datetime.fromtimestamp(med, timezone.utc).date().isoformat(),
                return_per_year_of_capital=round(sum(pnl) / (cap / 365), 3) if cap else None,
                median_days_held=round(sorted(e["days"] for e in E)[len(E) // 2], 1))


def run():
    U = [m for m in pn.universe() if m["group"] == "primary"]
    H = pn.read_prices()
    E = poly_entries(U, H)
    for e in E:
        e["capital"] = 1 - e["p"] + pn.COST
    main = summarize(E, [e["no"] - (1 - e["p"] + pn.COST) for e in E])
    kfee = summarize(E, [e["no"] - (1 - e["p"] + pn.COST) - taker_fee(min(0.99, 1 - e["p"] + pn.COST), 100) for e in E])
    ok = bool(main.get("trades")) and main["mean_per_event"] > 0 and (main["t_events"] or 0) >= 2 \
        and main["half1"] > 0 and main["half2"] > 0

    KU, _ = kn.universe()
    KC = {}
    import gzip
    for line in gzip.open(kn.DATA / "candles.jsonl.gz", "rt"):
        x = json.loads(line)
        KC[x["ticker"]] = x["candles"]
    KE = kalshi_entries(KU, KC, kn.snaps())
    for e in KE:
        e["capital"] = e["buy"] + e["fee"]
    kal = summarize(KE, [e["no"] - e["buy"] - e["fee"] for e in KE])

    OU, _ = do.universe()
    OE = kalshi_entries(OU, do.read_candles(), do.snaps())
    for e in OE:
        e["capital"] = e["buy"] + e["fee"]
    oos = summarize(OE, [e["no"] - e["buy"] - e["fee"] for e in OE])

    rep = dict(declared="kbot/deadline_short.py docstring", polymarket=main, PASS=ok,
               reported=dict(polymarket_kalshi_fee=kfee, kalshi_nothing_universe=kal, deadline_oos_universe=oos))
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(rep, indent=1))
    print(json.dumps(rep, indent=1))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["run"])
    ap.parse_args()
    run()


if __name__ == "__main__":
    main()
