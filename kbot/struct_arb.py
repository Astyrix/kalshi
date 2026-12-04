"""Structural arbitrage scan inside Kalshi: range brackets vs above/below ladders.

Kalshi lists the same settlement value in two formats at once, for example
"BTC between $X and $Y at 5 pm" (KXBTC) and "BTC above $X at 5 pm" (KXBTCD),
both settled on CF Benchmarks' 60-second BRTI average; or the S&P 500 close as
ranges (KXINX) and as a ladder (KXINXU). Every market pays $1 on a set of
outcomes, so a basket of YES and NO buys has a payout fixed by where the value
lands. If some basket pays at least as much as it costs in every outcome,
after Kalshi's taker fees, that is a locked-in profit, not a forecast.

For each event time shared by a pair of series, from the best bid/ask and its
size (market listing):
* outcomes: every strike, and every gap between strikes;
* buys: YES at the ask, NO at 1 - the YES bid, at most the size shown;
* linear program (HiGHS): maximize the worst-case payout minus cost, with the
  fee 0.07 p (1 - p) a contract; the result is re-priced with Kalshi's exact
  rounded fee per order before it counts.

Paper only: nothing is sent. Logs to state/struct_arb/.

  python -m kbot.struct_arb --once            # one scan, print what it finds
  python -m kbot.struct_arb --minutes 115     # scan every 2 minutes, log hits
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
from scipy.optimize import linprog

from .strategy import taker_fee
from .weather_data import Client, f

PAIRS = [("KXBTC", "KXBTCD"), ("KXETH", "KXETHD"), ("KXSOL", "KXSOLD"), ("KXINX", "KXINXU"),
         ("KXNASDAQ100", "KXNASDAQ100U")]
STATE = Path("state/struct_arb")


def region(m):
    """YES region as (lo, lo_closed, hi, hi_closed)."""
    st, fl, cp = m.get("strike_type"), f(m.get("floor_strike")), f(m.get("cap_strike"))
    if st == "greater":
        return fl, False, math.inf, False
    if st == "greater_or_equal":
        return fl, True, math.inf, False
    if st == "less":
        return -math.inf, False, cp, False
    if st == "less_or_equal":
        return -math.inf, False, cp, True
    if st == "between":
        return fl, True, cp, True
    return None


def inside(v, r):
    lo, lc, hi, hc = r
    return (v > lo or (lc and v == lo)) and (v < hi or (hc and v == hi))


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


def solve(ms):
    """Best basket for one event time. Returns dict or None."""
    regs, legs = [], []
    for m in ms:
        r = region(m)
        if r is None:
            continue
        yb, ya = f(m.get("yes_bid_dollars")), f(m.get("yes_ask_dollars"))
        ybs, yas = f(m.get("yes_bid_size_fp")) or 0.0, f(m.get("yes_ask_size_fp")) or 0.0
        i = len(regs)
        regs.append(r)
        if ya is not None and 0 < ya <= 0.99 and yas > 0:
            legs.append((i, "yes", ya, yas, m["ticker"]))
        if yb is not None and 0.01 <= yb < 1 and ybs > 0:
            legs.append((i, "no", round(1 - yb, 4), ybs, m["ticker"]))
    if not legs:
        return None
    pts = sorted({x for r in regs for x in (r[0], r[2]) if math.isfinite(x)})
    states = [pts[0] - 1.0] + pts + [(a + b) / 2 for a, b in zip(pts, pts[1:])] + [pts[-1] + 1.0]
    P = np.zeros((len(states), len(legs)))
    for j, (i, side, *_r) in enumerate(legs):
        for s, v in enumerate(states):
            win = inside(v, regs[i])
            P[s, j] = 1.0 if (win if side == "yes" else not win) else 0.0
    cost = np.array([p + 0.07 * p * (1 - p) for _, _, p, _, _ in legs])
    # variables: x (contracts per leg), t (worst-case payout); maximize t - cost.x
    c = np.concatenate([cost, [-1.0]])
    A = np.hstack([-P, np.ones((len(states), 1))])          # t - P x <= 0
    bounds = [(0, q) for _, _, _, q, _ in legs] + [(None, None)]
    res = linprog(c, A_ub=A, b_ub=np.zeros(len(states)), bounds=bounds, method="highs")
    if res.status != 0 or -res.fun <= 1e-6:
        return None
    x = np.floor(res.x[:-1] + 1e-9)                         # whole contracts
    if x.sum() == 0:
        return None
    worst = float((P @ x).min())
    paid = sum(q * (p + taker_fee(p, int(q))) for q, (_, _, p, _, _) in zip(x, legs) if q > 0)
    edge = worst - paid
    if edge <= 0:
        return None
    basket = [dict(ticker=tk, side=side, price=p, qty=int(q), shown=sz)
              for q, (_, side, p, sz, tk) in zip(x, legs) if q > 0]
    return dict(edge_usd=round(edge, 4), worst_payout=worst, cost_usd=round(paid, 4), legs=len(basket),
                basket=basket)


def cheapest(ms):
    """Cost of the cheapest basket paying $1 in every outcome, sizes ignored: (before fees, with fees)."""
    regs, legs = [], []
    for m in ms:
        r = region(m)
        if r is None:
            continue
        yb, ya = f(m.get("yes_bid_dollars")), f(m.get("yes_ask_dollars"))
        i = len(regs)
        regs.append(r)
        if ya is not None and 0 < ya <= 0.99:
            legs.append((i, "yes", ya))
        if yb is not None and 0.01 <= yb < 1:
            legs.append((i, "no", round(1 - yb, 4)))
    if not legs:
        return None
    pts = sorted({x for r in regs for x in (r[0], r[2]) if math.isfinite(x)})
    states = [pts[0] - 1.0] + pts + [(a + b) / 2 for a, b in zip(pts, pts[1:])] + [pts[-1] + 1.0]
    P = np.array([[1.0 if (inside(v, regs[i]) if sd == "yes" else not inside(v, regs[i])) else 0.0
                   for i, sd, _ in legs] for v in states])
    out = []
    for c in (np.array([p for *_, p in legs]), np.array([p + 0.07 * p * (1 - p) for *_, p in legs])):
        r = linprog(c, A_ub=-P, b_ub=-np.ones(len(states)), bounds=[(0, None)] * len(legs), method="highs")
        out.append(round(float(r.fun), 4) if r.status == 0 else None)
    return tuple(out)


def confirm(cl, hit):
    """Re-price a basket from each leg's order book (best level); scale it to the smallest share shown."""
    scale, legs = 1.0, []
    for b in hit["basket"]:
        o = (cl.get(f"markets/{b['ticker']}/orderbook") or {})
        o = o.get("orderbook_fp") or o.get("orderbook") or {}
        other = o.get("no_dollars") if b["side"] == "yes" else o.get("yes_dollars")
        if not other:
            return None
        bid, sz = float(other[-1][0]), float(other[-1][1])
        px = round(1 - bid, 4)
        scale = min(scale, sz / b["qty"])
        legs.append((b, px))
    q = [math.floor(b["qty"] * scale) for b, _ in legs]
    if min(q) <= 0:
        return None
    k = min(qq / b["qty"] for qq, (b, _) in zip(q, legs))
    worst = hit["worst_payout"] * k
    paid = sum(qq * (px + taker_fee(px, qq)) for qq, (_, px) in zip(q, legs))
    return dict(edge_usd=round(worst - paid, 4), cost_usd=round(paid, 4), scale=round(k, 3))


def scan(cl, log=print, near=None):
    hits = []
    for a, b in PAIRS:
        groups = defaultdict(list)
        for s in (a, b):
            for m in open_markets(cl, s):
                groups[m["event_ticker"].split("-", 1)[1]].append(m)
        for key, ms in groups.items():
            ser = {m["event_ticker"].split("-")[0] for m in ms}
            if len(ser) == 2:                    # re-read just this event time, both formats back to back
                fresh = []
                for s in (a, b):
                    d = cl.get("markets", {"event_ticker": f"{s}-{key}", "limit": 1000}) or {}
                    fresh += d.get("markets") or []
                ms = fresh or ms
            r = solve(ms)
            tag = f"{a}/{b} {key} ({len(ms)} markets, {'both' if len(ser) == 2 else 'one'} format)"
            if near is not None and len(ser) == 2:
                cc = cheapest(ms)
                if cc:
                    near.append(dict(ts=int(time.time()), pair=f"{a}/{b}", event=key, markets=len(ms),
                                     cost=cc[0], cost_fee=cc[1]))
            if r:
                r.update(group=tag, ts=datetime.now(timezone.utc).isoformat(timespec="seconds"))
                r["confirmed"] = confirm(cl, r) if r["legs"] <= 60 else None
                hits.append(r)
                c = r["confirmed"]
                log(f"ARB {tag}: +${r['edge_usd']:.2f} on ${r['cost_usd']:.2f} ({r['legs']} legs); "
                    f"order books: {('+$%.2f on $%.2f' % (c['edge_usd'], c['cost_usd'])) if c else 'gone'}")
    return hits


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--minutes", type=float, default=115)
    ap.add_argument("--every", type=float, default=120)            # seconds between scans
    a = ap.parse_args(argv)
    cl = Client()
    log = lambda s: print(f"{datetime.now(timezone.utc).isoformat(timespec='seconds')} {s}", flush=True)
    if a.once:
        hits = scan(cl, log)
        log(f"{len(hits)} baskets with a locked-in edge")
        for h in hits[:5]:
            print(json.dumps(h)[:1500])
        return
    STATE.mkdir(parents=True, exist_ok=True)
    end = time.time() + a.minutes * 60
    while time.time() < end:
        t0 = time.time()
        try:
            near = []
            hits = scan(cl, log, near)
            with open(STATE / "hits.jsonl", "a") as fh:
                for h in hits:
                    fh.write(json.dumps(h) + "\n")
            with open(STATE / "near.jsonl", "a") as fh:
                for n in near:
                    fh.write(json.dumps(n) + "\n")
            log(f"scan done: {len(hits)} hits in {time.time() - t0:.0f}s")
        except Exception as e:
            log(f"scan error: {e!r}")
        time.sleep(max(5.0, a.every - (time.time() - t0)))


if __name__ == "__main__":
    main()
