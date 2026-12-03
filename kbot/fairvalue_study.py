"""Does a spot fair-value model beat Kalshi's 15-minute crypto prices?

This tests the method shown by third-party "odds vs Kalshi price" dashboards
(for example one seen on TikTok, Dec 2026, for XRP 15-minute markets):
work out the chance that the coin finishes above the target from Coinbase
spot, time left and recent volatility, compare it with Kalshi's price, buy
the side the model says is cheap, and sell it about 10c higher.

Rules, declared 2026-12-03 before any result was looked at:

* Fair value: P(up) = N(ln(S/K) / (sigma * sqrt(t_eff))), where
  - S is the Coinbase 1-minute close at the quote time,
  - K is the market's strike,
  - sigma is the standard deviation of the previous 60 one-minute log returns,
  - t_eff = max(seconds left - 40, 5) / 60 minutes. Settlement averages the
    last 60 seconds, which removes about 40 s of variance.
  Only data at or before the quote time is used.
* Signal: fair(side) - ask(side) >= E, for E in 3, 5, 10 and 15c. The ask
  must be 10-90c, with at least 2 minutes left. At most one trade per market:
  the first signal.
* Costs: pay ask + 1c plus Kalshi's taker fee (10 contracts); sell at
  bid - 1c plus the fee. Settlement has no exit fee.
* Exits:
  hold    hold to settlement.
  tp10    sell once a later minute's bid - 1c >= entry + 10c, else hold.
  tp10x   the same, but sell at the last quote (about 1 minute left) if the
          target is never reached.
  fair    sell once the bid reaches the model's fair value, else hold.

Kalshi quotes are 1-minute candle closes. Fills at those quotes are optimistic
for fast moves; see kbot.fill_check.

  python -m kbot.fairvalue_study --coins XRP,BTC,ETH,SOL
"""
from __future__ import annotations

import argparse
import gzip
import json
import math
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import requests

from .strategy import taker_fee
from .sweep import load_cached

QTY = 10
SLIP = 0.01
EDGES = (0.03, 0.05, 0.10, 0.15)
EXITS = ("hold", "tp10", "tp10x", "fair")
CB = "https://api.exchange.coinbase.com/products/{}-USD/candles"


def coinbase_1m(coin: str, start: int, end: int, cache="data/cache/CB-1m") -> dict[int, float]:
    """minute-end timestamp -> Coinbase close, cached on disk."""
    path = Path(cache) / f"{coin}.json.gz"
    have: dict[int, float] = {}
    if path.exists():
        with gzip.open(path, "rt") as fh:
            have = {int(k): v for k, v in json.load(fh).items()}
    t = start - start % 60
    s = requests.Session()
    while t < end:
        hi = min(t + 300 * 60, end)
        if all((m + 60) in have for m in range(t, hi, 60 * 50)):
            t = hi
            continue
        iso = lambda x: datetime.fromtimestamp(x, timezone.utc).isoformat()
        for attempt in range(5):
            r = s.get(CB.format(coin), params={"granularity": 60, "start": iso(t), "end": iso(hi - 60)}, timeout=20)
            if r.status_code == 200:
                break
            time.sleep(1 + attempt)
        else:
            r.raise_for_status()
        for row in r.json():          # [start, low, high, open, close, volume]
            have[int(row[0]) + 60] = float(row[4])
        t = hi
        time.sleep(0.15)
    path.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(path, "wt") as fh:
        json.dump(have, fh)
    return have


def phi(x: float) -> float:
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def fair_up(cb: dict[int, float], t: int, strike: float, close_ts: int) -> float | None:
    s = cb.get(t)
    if s is None or strike <= 0:
        return None
    closes = [cb.get(t - 60 * k) for k in range(60, -1, -1)]
    closes = [c for c in closes if c]
    if len(closes) < 40:
        return None
    r = np.diff(np.log(closes))
    sig = float(np.std(r))
    if sig <= 0:
        return None
    t_eff = max(close_ts - t - 40, 5) / 60
    return phi(math.log(s / strike) / (sig * math.sqrt(t_eff)))


def legs(w):
    up, dn = [], []
    for t, yb, ya, _ in w.quotes:
        if yb is None or ya is None or not (0.005 < yb <= ya < 0.995) or t >= w.close_ts:
            continue
        up.append((t, yb, ya))
        dn.append((t, round(1 - ya, 4), round(1 - yb, 4)))
    return {"up": up, "dn": dn}


def trade(w, cb, edge):
    """First signal in this market -> {exit rule: net $ for QTY contracts}, plus details."""
    lg = legs(w)
    for i, (t, yb, ya) in enumerate(lg["up"]):
        if w.close_ts - t < 120:
            break
        fu = fair_up(cb, t, w.strike, w.close_ts)
        if fu is None:
            continue
        for side, fair, (_, bid, ask) in (("up", fu, lg["up"][i]), ("dn", 1 - fu, lg["dn"][i])):
            if not (0.10 <= ask <= 0.90) or fair - ask < edge:
                continue
            buy = min(ask + SLIP, 0.99)
            cost = buy + taker_fee(buy, QTY)
            won = (w.result == "yes") == (side == "up")
            settle = (1.0 if won else 0.0) - cost
            later = lg[side][i + 1:]
            out = {"hold": settle}
            # take profit at +10c
            tp = None
            for t2, b2, _ in later:
                sell = b2 - SLIP
                if sell >= buy + 0.10:
                    tp = sell - taker_fee(sell, QTY) - cost
                    break
            out["tp10"] = settle if tp is None else tp
            if tp is None and later:
                sell = max(later[-1][1] - SLIP, 0.01)
                out["tp10x"] = sell - taker_fee(sell, QTY) - cost
            else:
                out["tp10x"] = out["tp10"]
            # sell at fair value
            fv = None
            for t2, b2, _ in later:
                f2 = fair_up(cb, t2, w.strike, w.close_ts)
                if f2 is None:
                    continue
                f2 = f2 if side == "up" else 1 - f2
                if b2 - SLIP >= f2 and b2 - SLIP > 0.01:
                    sell = b2 - SLIP
                    fv = sell - taker_fee(sell, QTY) - cost
                    break
            out["fair"] = settle if fv is None else fv
            return {k: v * QTY for k, v in out.items()}, dict(side=side, t=t, ask=ask, fair=fair, won=won)
    return None, None


def calibration(ws, cb):
    """Does (fair - mid) predict (outcome - mid)? Slope > 0 means the model adds
    information the price lacks."""
    xs, ys, bm, bf = [], [], [], []
    for w in ws:
        for t, yb, ya, _ in w.quotes:
            if yb is None or ya is None or not (0.02 < yb <= ya < 0.98) or not (120 <= w.close_ts - t <= 840):
                continue
            fu = fair_up(cb, t, w.strike, w.close_ts)
            if fu is None:
                continue
            mid = (yb + ya) / 2
            y = 1.0 if w.result == "yes" else 0.0
            xs.append(fu - mid)
            ys.append(y - mid)
            bm.append((mid - y) ** 2)
            bf.append((fu - y) ** 2)
    x, y = np.array(xs), np.array(ys)
    slope = float((x * y).sum() / (x * x).sum()) if len(x) else float("nan")
    return dict(n=len(x), slope=round(slope, 3), brier_market=round(float(np.mean(bm)), 4),
                brier_model=round(float(np.mean(bf)), 4), mean_abs_gap=round(float(np.mean(np.abs(x))), 4))


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--coins", default="XRP,BTC,ETH,SOL")
    ap.add_argument("--days", type=float, default=400)
    ap.add_argument("--last-days", type=float, default=31, help="use each coin's last N days of cached markets")
    ap.add_argument("--out", default="reports/fairvalue_study.json")
    a = ap.parse_args(argv)
    report = {}
    for coin in a.coins.split(","):
        ws = [w for w in load_cached(coin, a.days) if w.result in ("yes", "no")]
        if not ws:
            continue
        last = ws[-1].close_ts
        ws = [w for w in ws if w.close_ts >= last - a.last_days * 86400]
        cb = coinbase_1m(coin, ws[0].open_ts - 7200, ws[-1].close_ts + 60)
        mid_ts = (ws[0].close_ts + ws[-1].close_ts) / 2
        cal = calibration(ws, cb)
        rows = {}
        for e in EDGES:
            res = defaultdict(list)
            n_win = 0
            for w in ws:
                pnl, d = trade(w, cb, e)
                if pnl is None:
                    continue
                half = "first" if w.close_ts < mid_ts else "second"
                n_win += d["won"]
                for k, v in pnl.items():
                    res[k].append((half, v))
            row = {"trades": len(res["hold"]), "won_at_settle": n_win}
            for k in EXITS:
                v = np.array([x for _, x in res[k]]) if res[k] else np.array([0.0])
                z = float(v.mean() / (v.std(ddof=1) / math.sqrt(len(v)))) if len(v) > 2 and v.std() > 0 else 0.0
                row[k] = dict(net=round(float(v.sum()), 2), per_contract_c=round(float(v.mean()) / QTY * 100, 2),
                              z=round(z, 2),
                              first_half=round(sum(x for h, x in res[k] if h == "first"), 2),
                              second_half=round(sum(x for h, x in res[k] if h == "second"), 2))
            rows[f"{int(round(e * 100))}c"] = row
        span = [datetime.fromtimestamp(ws[0].open_ts, timezone.utc).date().isoformat(),
                datetime.fromtimestamp(ws[-1].close_ts, timezone.utc).date().isoformat()]
        report[coin] = dict(markets=len(ws), span=span, calibration=cal, rules=rows)
        print(json.dumps({coin: report[coin]}, indent=1))
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(report, indent=1))


if __name__ == "__main__":
    main()
