"""Rows for the mass search over Kalshi daily-high-temperature markets.

One row per market per hourly quote (11 cities, Dec 2025 - Dec 2026). Features
are what a trader could know at that hour: the quote and its recent moves, the
event's other brackets, the latest NWS forecast that was out at least 90
minutes earlier (and how it changed), and the station's observations so far.
Model inputs (bias and spread scale per city) are fitted on Dec-May only, the
discovery period.

Trades (10 contracts, ask + 1c in (at most 99c), bid - 1c out, Kalshi taker
fee each way): buy YES or NO, then hold to settlement, or sell after 1 or 6
hours (held to settlement when no later quote or no bid exists). A side with
no offer below $1 cannot be bought: that trade is missing (NaN) for the row.

Used by:  python -m kbot.mass_search --source weather
"""
from __future__ import annotations

import gzip
import json
import math
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from .strategy import taker_fee
from .weather_data import CITIES
from .weather_study import CAL_END, STD_OFFSET, ev_date, latest, load_asos, load_nbs, p_yes

NAMES = ["mid", "spread", "p_model", "edge", "edge_raw", "logit_edge", "lead_h", "day_h", "sigma", "z_strike",
         "width", "stype", "obs_max_vs_mu", "obs_max_vs_lo", "temp_now_vs_mu", "dmid_1h", "dmid_6h", "dmid_24h",
         "vol_1h", "cumvol", "mu_chg_run", "mu_chg_24h", "run_age_h", "overround", "rank_in_event", "fav_mid",
         "n_brackets", "dow", "last_vs_mid", "age_h"]
TNAMES = ["yes_hold", "no_hold", "yes_1h", "no_1h", "yes_6h", "no_6h"]
FEE = {}


def fee(p):
    p = round(p, 2)
    if p not in FEE:
        FEE[p] = taker_fee(p, 10)
    return FEE[p]


def entry(ask):
    """Price paid: ask + 1c, but never above 99c; no trade when the ask is $1 (no offer)."""
    if ask > 0.99 + 1e-9 or ask <= 0:
        return math.nan
    return min(ask + 0.01, 0.99)


def fee_n(p):
    return math.nan if math.isnan(p) else fee(p)


def logit(p):
    p = min(max(p, 0.005), 0.995)
    return math.log(p / (1 - p))


def calibrate(ms, nbs, off):
    """Bias and spread scale from discovery days (before CAL_END), as in weather_study."""
    highs = {ev_date(m["event"]): m["expiration_value"] for m in ms if m.get("expiration_value") is not None}
    res, sig = [], []
    for d, T in highs.items():
        if d >= CAL_END or d not in nbs:
            continue
        day0 = int(datetime(d.year, d.month, d.day, tzinfo=timezone.utc).timestamp()) - off
        r = latest(nbs[d], day0 - 6 * 3600)
        if r is not None:
            res.append(T - r[1])
            sig.append(r[2])
    if len(res) < 30:
        return None
    res, sig = np.array(res), np.array(sig)
    bias = float(res.mean())
    return bias, float(np.std((res - bias) / sig))


def market_rows(m, runs, ats, atf, bias, k, off, evq_event, won=None):
    """Feature rows (t, x, trades) for one market at each hourly quote. runs: the
    NBS runs for its day; ats/atf: station readings; evq_event: t -> [(mid, ticker)]
    for the event's brackets. With won=None (live), trades are not computed."""
    d = ev_date(m["event"])
    day0 = int(datetime(d.year, d.month, d.day, tzinfo=timezone.utc).timestamp()) - off
    q = [c for c in m["candles"] if c[1] is not None and c[2] is not None and c[2] >= c[1] and c[0] < m["close_ts"]]
    if not q:
        return
    qt = np.array([c[0] for c in q])
    mids = {c[0]: (c[1] + c[2]) / 2 for c in q}
    cum = 0.0
    st, fl_, cp = m["strike_type"], m["floor"], m["cap"]
    stype = {"between": 0, "greater": 1, "less": 2}.get(st)
    if stype is None:
        return
    lo_edge = fl_ - 0.5 if st == "between" else (fl_ + 0.5 if st == "greater" else -math.inf)
    for i, (t, yb, ya, last, vol) in enumerate(q):
        cum += vol or 0.0
        if yb < 0.01 and ya > 0.99:
            continue
        r = latest(runs, t)
        if r is None:
            continue
        ri = runs.index(r)
        mu, sd = r[1] + bias, r[2] * k
        prev = runs[ri - 1] if ri > 0 else None
        r24 = latest(runs, r[0] - 24 * 3600 + 1, lag=0)
        fl = None
        obs_max = math.nan
        if t > day0:
            i0, i1 = np.searchsorted(ats, day0), np.searchsorted(ats, t, side="right")
            if i1 > i0:
                obs_max = float(atf[i0:i1].max())
                fl = round(obs_max) - 1
        j = np.searchsorted(ats, t, side="right") - 1
        temp_now = float(atf[j]) - mu if j >= 0 and t - ats[j] <= 3 * 3600 else math.nan
        p = p_yes(m, mu, sd, fl)
        p_raw = p_yes(m, r[1], r[2], None)
        mid = (yb + ya) / 2
        if st == "between":
            z = ((fl_ + cp) / 2 - mu) / sd
        elif st == "greater":
            z = (fl_ + 0.5 - mu) / sd
        else:
            z = (cp - 0.5 - mu) / sd
        emids = sorted((x[0] for x in evq_event.get(t, [])), reverse=True)
        rank = emids.index(mid) if mid in emids else math.nan
        dm = lambda h: mid - mids[t - 3600 * h] if (t - 3600 * h) in mids else math.nan
        x = [mid, ya - yb, p, p - mid, p_raw - mid, logit(p) - logit(mid), (m["close_ts"] - t) / 3600,
             (t - day0) / 3600, sd, z, (cp - fl_ + 1) if st == "between" else math.nan, stype,
             obs_max - mu, (obs_max - lo_edge) if lo_edge > -math.inf and not math.isnan(obs_max) else math.nan,
             temp_now, dm(1), dm(6), dm(24), math.log1p(vol or 0.0), math.log1p(cum),
             (r[1] - prev[1]) if prev else math.nan, (r[1] - r24[1]) if r24 else math.nan,
             (t - r[0]) / 3600, sum(emids) - 1 if emids else math.nan, rank,
             emids[0] if emids else math.nan, len(emids), d.weekday(),
             (last - mid) if last is not None else math.nan, (t - m["open_ts"]) / 3600]
        if won is None:
            yield t, x, None
            continue
        ey, en = entry(ya), entry(round(1 - yb, 4))          # NaN: nobody offering below $1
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


def build(data="data/weather", cities=CITIES):
    X, Y, W, T, S, C = [], [], [], [], [], []
    mid_of = 0
    for ci, (series, (stn, _lat, _lon, tz)) in enumerate(cities.items()):
        mp, nb, apth = (Path(data) / f"{series}.jsonl.gz", Path(data) / "wx" / f"{stn}_NBS.csv.gz",
                        Path(data) / "wx" / f"{stn}_asos.csv.gz")
        if not (mp.exists() and nb.exists() and apth.exists()):
            continue
        nbs = load_nbs(nb)
        ats, atf = load_asos(apth)
        ms = [json.loads(l) for l in gzip.open(mp, "rt") if l.strip()]
        off = STD_OFFSET[tz] * 3600
        cal = calibrate(ms, nbs, off)
        if cal is None:
            continue
        bias, k = cal
        ev_q = defaultdict(lambda: defaultdict(list))            # event -> t -> [(mid, ticker)]
        for m in ms:
            for t, yb, ya, *_ in m["candles"] or []:
                if yb is not None and ya is not None and ya >= yb:
                    ev_q[m["event"]][t].append(((yb + ya) / 2, m["ticker"]))
        for m in ms:
            d = ev_date(m["event"])
            if d not in nbs or not m["candles"] or m["result"] not in ("yes", "no"):
                continue
            mid_of += 1
            for t, x, ys in market_rows(m, nbs[d], ats, atf, bias, k, off, ev_q[m["event"]],
                                        1.0 if m["result"] == "yes" else 0.0):
                X.append(x)
                Y.append(ys)
                W.append(mid_of)
                T.append(t)
                S.append(int(datetime(d.year, d.month, d.day, tzinfo=timezone.utc).timestamp()))   # split by event day
                C.append(d.toordinal())                                                           # cluster: event day
        print(f"{series}: bias {bias:.2f} k {k:.2f}; rows so far {len(T)}", flush=True)
    return (np.array(X, dtype=np.float64), np.array(Y, dtype=np.float64), np.array(W), np.array(T),
            np.array(S), np.array(C))


def load_weather(cache="data/processed/weather_rows.npz", data="data/weather"):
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
