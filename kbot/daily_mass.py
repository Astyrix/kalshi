"""Rows for the mass search over Kalshi's daily bracket markets (S&P 500,
Nasdaq-100, EUR/USD, USD/JPY, WTI oil, gold), from their hourly quotes only.

Features are what the market itself shows at that hour: the quote and its
recent moves, volume, the event's other brackets (overround, rank, the
favourite's price, how much probability lies further out than this bracket),
time to the close and the series. Trades and costs are those of
kbot.weather_mass (YES or NO; hold, or sell after 1 or 6 hours; no trade when
nothing is offered below $1).

Cross-test declared 2026-12-04, before any of this data was looked at: the one
weather rule that uses market features only ("buy NO when the YES mid is in
[0.5c, 2.5c), the event's overround in [2c, 6c) and the market has traded
fewer than ~433 contracts so far") is applied unchanged to these markets, all
periods, one trade per market, t over event days.

  python -m kbot.daily_mass --crosstest
  python -m kbot.mass_search --source daily
"""
from __future__ import annotations

import argparse
import gzip
import json
import math
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from .weather_mass import TNAMES, entry, fee, fee_n
from .weather_study import ev_date

SERIES = ["KXINX", "KXNASDAQ100", "KXEURUSD", "KXUSDJPY", "KXWTI", "KXGOLDD"]
NAMES = ["mid", "spread", "lead_h", "age_h", "hour_et", "dow", "dmid_1h", "dmid_6h", "dmid_24h", "vol_1h", "cumvol",
         "last_vs_mid", "overround", "rank_in_event", "fav_mid", "n_brackets", "stype", "strike_pos", "mass_beyond",
         "series"]


def strike_of(m):
    st, f, c = m["strike_type"], m["floor"], m["cap"]
    if st == "between":
        return (f + c) / 2
    return f if st == "greater" else c


def event_quotes(ms):
    """event -> t -> [(strike, mid, strike type, ticker)] for every quoted bracket."""
    ev = defaultdict(lambda: defaultdict(list))
    for m in ms:
        if m["strike_type"] not in ("between", "greater", "less"):
            continue
        k = strike_of(m)
        for t, yb, ya, *_ in m["candles"] or []:
            if yb is not None and ya is not None and ya >= yb:
                ev[m["event"]][t].append((k, (yb + ya) / 2, m["strike_type"], m["ticker"]))
    return ev


def market_rows(m, evq, si, won=None):
    """(t, x, trades) for one market at each hourly quote; evq: t -> brackets for its event.
    With won=None (live), trades are not computed."""
    st = m["strike_type"]
    d = ev_date(m["event"])
    q = [c for c in m["candles"] if c[1] is not None and c[2] is not None and c[2] >= c[1] and c[0] < m["close_ts"]]
    if not q:
        return
    qt = np.array([c[0] for c in q])
    mids = {c[0]: (c[1] + c[2]) / 2 for c in q}
    k0 = strike_of(m)
    cum = 0.0
    for t, yb, ya, last, vol in q:
        cum += vol or 0.0
        if yb < 0.01 and ya > 0.99:
            continue
        mid = (yb + ya) / 2
        e = evq.get(t, [])
        emids = sorted((x[1] for x in e), reverse=True)
        strikes = sorted({x[0] for x in e})
        pos = strikes.index(k0) / (len(strikes) - 1) if k0 in strikes and len(strikes) > 1 else math.nan
        if st == "between":                         # probability in brackets further out on this side
            side = 1 if pos == pos and pos >= 0.5 else -1
            beyond = sum(x[1] for x in e if x[2] == "between" and (x[0] - k0) * side > 0) + \
                sum(x[1] for x in e if x[2] == ("greater" if side > 0 else "less"))
        else:
            beyond = mid
        dm = lambda h: mid - mids[t - 3600 * h] if (t - 3600 * h) in mids else math.nan
        hour_et = ((t - 5 * 3600) % 86400) / 3600
        x = [mid, ya - yb, (m["close_ts"] - t) / 3600, (t - m["open_ts"]) / 3600, hour_et, d.weekday(),
             dm(1), dm(6), dm(24), math.log1p(vol or 0.0), math.log1p(cum),
             (last - mid) if last is not None else math.nan,
             sum(emids) - 1 if emids else math.nan,
             emids.index(mid) if mid in emids else math.nan, emids[0] if emids else math.nan, len(emids),
             {"between": 0, "greater": 1, "less": 2}[st], pos, beyond, si]
        if won is None:
            yield t, x, None
            continue
        ey, en = entry(ya), entry(round(1 - yb, 4))
        hy, hn = won - ey - fee_n(ey), (1 - won) - en - fee_n(en)
        ys = [hy, hn]
        for h in (1, 6):
            jx = np.searchsorted(qt, t + 3600 * h)
            if jx < len(q):
                _, yb2, ya2, *_ = q[jx]
                xy = yb2 - 0.01 - fee(yb2 - 0.01) - ey - fee_n(ey) if yb2 >= 0.02 else hy
                xn = (1 - ya2) - 0.01 - fee(1 - ya2 - 0.01) - en - fee_n(en) if ya2 <= 0.98 else hn
                ys += [xy, xn]
            else:
                ys += [hy, hn]
        yield t, x, ys


def build(data="data/kalshi_daily"):
    X, Y, W, T, S, C = [], [], [], [], [], []
    mid_of = 0
    for si, series in enumerate(SERIES):
        p = Path(data) / f"{series}.jsonl.gz"
        if not p.exists():
            continue
        ms = []
        try:
            with gzip.open(p, "rt") as fh:
                for l in fh:
                    if l.strip():
                        ms.append(json.loads(l))
        except (EOFError, OSError, ValueError):
            pass
        ev = event_quotes(ms)
        for m in ms:
            if m["strike_type"] not in ("between", "greater", "less") or m["result"] not in ("yes", "no") \
                    or not m["candles"]:
                continue
            d = ev_date(m["event"])
            mid_of += 1
            for t, x, ys in market_rows(m, ev[m["event"]], si, 1.0 if m["result"] == "yes" else 0.0):
                X.append(x)
                Y.append(ys)
                W.append(mid_of)
                T.append(t)
                S.append(int(datetime(d.year, d.month, d.day, tzinfo=timezone.utc).timestamp()))
                C.append(d.toordinal())
        print(f"{series}: rows so far {len(T)}", flush=True)
    return (np.array(X, dtype=np.float64), np.array(Y, dtype=np.float64), np.array(W), np.array(T),
            np.array(S), np.array(C))


def load_daily(cache="data/processed/daily_rows.npz", data="data/kalshi_daily"):
    p = Path(cache)
    if p.exists():
        z = np.load(p)
        X, Y, W, T, S, C = (z[k] for k in "XYWTSC")
    else:
        X, Y, W, T, S, C = build(data)
        p.parent.mkdir(parents=True, exist_ok=True)
        np.savez_compressed(p, X=X, Y=Y, W=W, T=T, S=S, C=C)
    o = np.argsort(T, kind="stable")
    return X[o], Y[o], W[o], T[o], S[o], C[o], list(NAMES), list(TNAMES)


def crosstest():
    X, Y, W, T, S, C, names, tn = load_daily()
    j = tn.index("no_hold")
    mid, ovr, cum = X[:, names.index("mid")], X[:, names.index("overround")], X[:, names.index("cumvol")]
    m = ((mid >= 0.005) & (mid < 0.025) & (ovr >= 0.020000000000000018) & (ovr < 0.06000000000000005)
         & (cum < 6.073044534100405) & ~np.isnan(Y[:, j]))           # exact bin edges from kbot/weather_rules.json
    rr = np.flatnonzero(m)
    _, fi = np.unique(W[rr], return_index=True)
    rr = rr[np.sort(fi)]
    out = {}
    for name, sel in [("all", np.ones(len(rr), bool))] + [(s, X[rr, -1] == i) for i, s in enumerate(SERIES)]:
        r = rr[sel]
        if len(r) == 0:
            continue
        p = Y[r, j]
        _, inv = np.unique(C[r], return_inverse=True)
        pd = np.bincount(inv, weights=p)
        t = float(pd.mean() / (pd.std(ddof=1) / math.sqrt(len(pd)))) if len(pd) > 2 and pd.std() > 0 else 0.0
        out[name] = dict(trades=len(r), losses=int((p < 0).sum()), per_contract_c=round(float(p.mean()) * 100, 3),
                         net_usd_10=round(float(p.sum()) * 10, 2), days=len(pd), t_days=round(t, 2))
    print(json.dumps(out, indent=1))
    Path("reports").mkdir(exist_ok=True)
    Path("reports/daily_crosstest.json").write_text(json.dumps(out, indent=1))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--crosstest", action="store_true")
    if ap.parse_args().crosstest:
        crosstest()
