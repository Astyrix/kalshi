"""Locked-profit baskets inside every open Kalshi strike ladder.

kbot.struct_arb looks for baskets whose worst-case payout beats their cost in
BTC, ETH, S&P 500 and Nasdaq-100 ladders only. Many other events are ladders
on one number too (views, temperatures, prices, counts): their markets carry
strike_type greater / less / between with floor_strike / cap_strike. Within
one event, YES on "above 15.4M" and NO on "above 15.5M" always pay at least $1
together; struct_arb.solve finds the best such basket over all of an event's
markets with a linear program, at the listing's best prices and sizes, after
Kalshi's taker fee. A positive basket is re-priced from each leg's order book.

Every open event is read (no multivariate combos), so this covers all
categories. An event can hold several ladders (two players' passing yards,
each team's winning margin): markets are grouped by their custom_strike and close time
(one strike on several dates is a time series, not a ladder), a group that
repeats a strike range is skipped, and only markets of one group are combined. Paper only: nothing is sent. Logs to state/ladder_arb/.

  python -m kbot.ladder_arb --once
  python -m kbot.ladder_arb --minutes 115 --every 900
"""
from __future__ import annotations

import argparse
import json
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

from .all_mass import Slow
from .basket_arb import open_events
from .struct_arb import cheapest, confirm, region, solve

STATE = Path("state/ladder_arb")


class Client(Slow):
    def get(self, path, params=None):              # struct_arb.confirm calls get(path) with no params
        return super().get(path, params or {})


def log(s):
    print(f"{datetime.now(timezone.utc).isoformat(timespec='seconds')} {s}", flush=True)


def scan(cl):
    evs = open_events(cl)
    n_lad, near, hits, cats = 0, [], [], Counter()
    for e in evs:
        if e["event_ticker"].startswith("KXMVE"):
            continue
        groups = defaultdict(list)          # one event can hold several ladders (two players, two teams' margins):
        for m in e.get("markets") or []:    # markets measure the same number only if their custom_strike matches
            if m.get("status") in ("active", "open") and region(m):
                groups[json.dumps(m.get("custom_strike"), sort_keys=True) + " " + str(m.get("close_time"))].append(m)
        for key, ms in groups.items():                # same strike on several dates is a time series, not a ladder
            regs = [region(m) for m in ms]
            if len(ms) < 2 or len(set(regs)) < len(regs):
                continue
            n_lad += 1
            cats[e.get("category")] += 1
            cc = cheapest(ms)
            if cc and cc[1] is not None:
                near.append(cc[1])
            r = solve(ms)
            if not r:
                continue
            r.update(event=e["event_ticker"], ladder=key, title=e.get("title"), category=e.get("category"),
                     ts=datetime.now(timezone.utc).isoformat(timespec="seconds"))
            r["confirmed"] = confirm(cl, r) if r["legs"] <= 60 else None
            hits.append(r)
            c = r["confirmed"]
            log(f"ARB {e['event_ticker']} {key[:60]} ({e.get('category')}): +${r['edge_usd']:.2f} on ${r['cost_usd']:.2f} "
                f"({r['legs']} legs); order books: {('+$%.2f on $%.2f' % (c['edge_usd'], c['cost_usd'])) if c else 'gone'}")
    return len(evs), n_lad, near, hits, cats


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--minutes", type=float, default=115)
    ap.add_argument("--every", type=float, default=900)
    ap.add_argument("--gap", type=float, default=0.3)
    a = ap.parse_args(argv)
    STATE.mkdir(parents=True, exist_ok=True)
    cl = Client(a.gap)
    t_end = time.time() + a.minutes * 60
    while True:
        t0 = time.time()
        n_ev, n_lad, near, hits, cats = scan(cl)
        near.sort()
        conf = [h for h in hits if h.get("confirmed") and h["confirmed"]["edge_usd"] > 0]
        s = dict(ts=datetime.now(timezone.utc).isoformat(timespec="seconds"), events=n_ev, ladders=n_lad,
                 hits=len(hits), confirmed=len(conf), confirmed_usd=round(sum(h["confirmed"]["edge_usd"] for h in conf), 2),
                 cheapest_with_fees=dict(n=len(near), under_1=sum(x < 1 for x in near), p01=near[len(near) // 100] if near else None,
                                         p10=near[len(near) // 10] if near else None),
                 categories=dict(cats.most_common()), secs=round(time.time() - t0))
        with open(STATE / "scans.jsonl", "a") as fh:
            fh.write(json.dumps(s) + "\n")
        with open(STATE / "hits.jsonl", "a") as fh:
            for h in hits:
                fh.write(json.dumps(h) + "\n")
        log(f"scan {json.dumps(s)}")
        if a.once or time.time() + a.every > t_end:
            break
        time.sleep(max(0, a.every - (time.time() - t0)))


if __name__ == "__main__":
    main()
