"""Basket arbitrage inside mutually exclusive Kalshi events.

When Kalshi flags an event `mutually_exclusive`, at most one of its markets can
settle YES. Buying 1 NO on each of k markets then pays at least k - 1 whatever
happens (k if none of them wins). With NO bought at 1 - (YES bid), the
worst-case profit per basket is

    sum over the k legs of (YES bid - fee per contract) - 1,

so if the YES bids, after fees, add up to more than $1, the basket is a
locked-in profit, not a forecast. Every leg whose YES bid beats its fee
raises it, so the best basket takes all of them. (The mirror trade, YES on
every leg for under $1 in total, also needs the event to be exhaustive, which
Kalshi does not flag; it is logged as "yes_if_exhaustive" only, never counted.)

For each open mutually exclusive event (no multivariate combos), from the
listing's best YES bid and its size:
* q contracts on every leg whose bid shows at least q, for the q that pays best;
* the profit uses Kalshi's exact rounded fee per order;
* a positive basket is re-priced from each leg's order book.
Also kept: each event's sum of YES bids and of YES asks, to see how close
the market runs to the line.

Paper only: nothing is sent. Logs to state/basket_arb/.

  python -m kbot.basket_arb --once
  python -m kbot.basket_arb --minutes 115 --every 600
"""
from __future__ import annotations

import argparse
import json
import math
import time
from datetime import datetime, timezone
from pathlib import Path

from .all_mass import Slow
from .strategy import taker_fee
from .weather_data import f

STATE = Path("state/basket_arb")


def open_events(cl):
    out, cursor = [], None
    while True:
        p = {"status": "open", "limit": 200, "with_nested_markets": "true"}
        if cursor:
            p["cursor"] = cursor
        d = cl.get("events", p) or {}
        out += d.get("events") or []
        cursor = d.get("cursor")
        if not cursor or not d.get("events"):
            return out


def basket(ms):
    """Worst-case profit of buying NO on every leg whose YES bid beats its fee, at the smallest bid size."""
    legs = []
    for m in ms:
        yb, sz = f(m.get("yes_bid_dollars")), f(m.get("yes_bid_size_fp")) or 0.0
        if yb is None or yb < 0.01 or sz <= 0:
            continue
        c = round(1 - yb, 4)
        if yb - 0.07 * c * (1 - c) > 0:
            legs.append((m["ticker"], c, sz))
    best = None
    for q in sorted({int(sz) for *_, sz in legs if sz >= 1}):    # q contracts on every leg showing at least q
        s = [l for l in legs if l[2] >= q]
        if len(s) < 2:
            break
        paid = sum(q * (c + taker_fee(c, q)) for _, c, _ in s)
        edge = q * (len(s) - 1) - paid
        if best is None or edge > best["edge_usd"]:
            best = dict(legs=len(s), qty=q, cost_usd=round(paid, 4), worst_payout=q * (len(s) - 1),
                        edge_usd=round(edge, 4), tickers=[t for t, *_ in s], no_prices=[c for _, c, _ in s])
    return best


def confirm(cl, b):
    legs = []
    for tk in b["tickers"]:
        o = cl.get(f"markets/{tk}/orderbook", {}) or {}
        o = o.get("orderbook_fp") or o.get("orderbook") or {}
        yes = o.get("yes_dollars") or o.get("yes") or []
        if not yes:
            return None
        legs.append((round(1 - float(yes[-1][0]), 4), float(yes[-1][1])))
    q = int(min(sz for _, sz in legs))
    if q <= 0:
        return None
    paid = sum(q * (c + taker_fee(c, q)) for c, _ in legs)
    return dict(qty=q, cost_usd=round(paid, 4), edge_usd=round(q * (len(legs) - 1) - paid, 4))


def scan(cl, log):
    evs = open_events(cl)
    rows, hits = [], []
    for e in evs:
        if not e.get("mutually_exclusive") or e["event_ticker"].startswith("KXMVE"):
            continue
        ms = [m for m in e.get("markets") or [] if m.get("status") in ("active", "open")]
        if len(ms) < 2:
            continue
        yb = [f(m.get("yes_bid_dollars")) or 0.0 for m in ms]
        ya = [f(m.get("yes_ask_dollars")) for m in ms]
        sum_ask = sum(a for a in ya if a is not None) if all(a is not None and a > 0 for a in ya) else None
        b = basket(ms)
        rows.append(dict(event=e["event_ticker"], category=e.get("category"), n=len(ms), sum_bid=round(sum(yb), 4),
                         sum_ask=None if sum_ask is None else round(sum_ask, 4),
                         no_basket_edge=b["edge_usd"] if b else None,
                         yes_if_exhaustive=sum_ask is not None and sum_ask + 0.02 * len(ms) < 1))
        if b and b["edge_usd"] > 0:
            b.update(event=e["event_ticker"], title=e.get("title"), category=e.get("category"),
                     ts=datetime.now(timezone.utc).isoformat(timespec="seconds"))
            b["confirmed"] = confirm(cl, b)
            hits.append(b)
            c = b["confirmed"]
            log(f"BASKET {e['event_ticker']} ({b['legs']} NO legs x {b['qty']}): +${b['edge_usd']:.2f} on "
                f"${b['cost_usd']:.2f}; order books: {('+$%.2f on $%.2f x %d' % (c['edge_usd'], c['cost_usd'], c['qty'])) if c else 'gone'}")
    return evs, rows, hits


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--minutes", type=float, default=115)
    ap.add_argument("--every", type=float, default=600)
    a = ap.parse_args(argv)
    cl = Slow(1.0)
    log = lambda s: print(f"{datetime.now(timezone.utc).isoformat(timespec='seconds')} {s}", flush=True)
    STATE.mkdir(parents=True, exist_ok=True)
    end = time.time() + (0 if a.once else a.minutes * 60)
    while True:
        t0 = time.time()
        try:
            evs, rows, hits = scan(cl, log)
            with open(STATE / "hits.jsonl", "a") as fh:
                for h in hits:
                    fh.write(json.dumps(h) + "\n")
            with open(STATE / "events.jsonl", "a") as fh:
                for r in rows:
                    fh.write(json.dumps(dict(r, ts=int(t0))) + "\n")
            over = sorted((r for r in rows), key=lambda r: -r["sum_bid"])[:5]
            log(f"scan: {len(evs)} open events, {len(rows)} mutually exclusive, {len(hits)} with a locked-in NO basket, "
                f"{sum(r['yes_if_exhaustive'] for r in rows)} with YES asks under $1 (only an arb if exhaustive); "
                f"highest YES-bid sums: " + ", ".join(f"{r['event']} {r['sum_bid']:.3f} ({r['n']})" for r in over)
                + f"; {time.time() - t0:.0f}s")
        except Exception as e:
            log(f"scan error: {e!r}")
        if time.time() >= end:
            return
        time.sleep(max(5.0, a.every - (time.time() - t0)))


if __name__ == "__main__":
    main()
