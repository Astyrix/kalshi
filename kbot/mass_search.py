"""Mass strategy search: hundreds of millions of rules, with a guard against luck.

Each rule is a box: one to three features, each kept within a range of its
quantile bins (e.g. "time left in bins 2-3 AND mid in bins 0-1 AND 5m trend
in bin 4"), plus a trade (side and exit). Box sums come from prefix sums over
multi-dimensional histograms, so every box of every feature pair and triple is
scored at once.

Searching this many rules guarantees huge lucky winners, so the data is split
by time and each later stage sees fewer rules:

1. discovery (oldest): score every box; keep the best per trade.
2. validation (next): re-score the kept boxes as real strategies (one trade per
   market, the first minute that qualifies; t-stat over markets). A box passes
   with t >= 2.5 and a profit in both halves of the validation period.
3. holdout (newest): only the top 20 passing boxes are scored, once.
   Holm-corrected at 5%, one-sided.

Costs are those in kbot.trader: ask + 1c in, bid - 1c out, taker fees both
ways, 10 contracts. "hold" buys and holds to settlement.

  python -m kbot.mass_search --rows data/rows-v2-348.pkl
"""
from __future__ import annotations

import argparse
import gzip
import itertools
import json
import math
import os
import pickle
import time
from multiprocessing import Pool
from pathlib import Path

import numpy as np

from .strategy import taker_fee

NB = 6                       # quantile bins per continuous feature
MIN_ROWS = 400               # discovery rows a box needs
KEEP = 400                   # boxes kept per trade after discovery
TOP_HOLDOUT = 20

G: dict = {}                 # worker globals (fork-shared)


# ---------------------------------------------------------------- binning
def bin_features(X, disc):
    """Quantile bins fitted on discovery rows only. NaN -> its own bin (never in a box)."""
    n, d = X.shape
    Bn = np.zeros((n, d), dtype=np.int8)
    nb = np.zeros(d, dtype=np.int16)
    edges = []
    for j in range(d):
        x = X[:, j]
        xd = x[disc]
        xd = xd[~np.isnan(xd)]
        if len(xd) == 0:
            nb[j] = 0
            edges.append([])
            Bn[:, j] = 0
            continue
        qs = np.unique(np.quantile(xd, np.linspace(0, 1, NB + 1)[1:-1]))
        u = np.unique(xd)
        if len(u) <= NB:                               # categorical / binary
            e = (u[:-1] + u[1:]) / 2
        else:
            e = qs
        b = np.searchsorted(e, x, side="right").astype(np.int16)
        k = len(e) + 1
        b[np.isnan(x)] = k                             # NaN bin
        Bn[:, j] = b
        nb[j] = k
        edges.append(e.tolist())
    return Bn, nb, edges


def ranges(k):
    lo, hi = zip(*[(a, b) for a in range(k) for b in range(a, k)])
    return np.array(lo), np.array(hi)


# ---------------------------------------------------------------- box scoring
def score_combo(cols):
    """All boxes over these feature columns (1-3), every target. Returns the
    best boxes: list of (t, mean, n, target, cols, lo, hi)."""
    Bd, Yt, nb = G["Bd"], G["Yt"], G["nb"]
    k = [int(nb[c]) for c in cols]
    if min(k) < 2:
        return []
    shape = [kk + 1 for kk in k]                       # + NaN bin
    idx = np.zeros(Bd.shape[0], dtype=np.int64)
    for c, s in zip(cols, shape):
        idx = idx * s + Bd[:, c]
    size = int(np.prod(shape))
    nT = Yt.shape[0]
    S = np.empty((nT,) + tuple(shape))
    Q = np.empty_like(S)
    N = np.empty_like(S)                               # rows where the trade exists, per trade
    for t in range(nT):
        y = Yt[t]
        S[t] = np.bincount(idx, weights=y, minlength=size).reshape(shape)
        Q[t] = np.bincount(idx, weights=G["Yt2"][t], minlength=size).reshape(shape)
        N[t] = np.bincount(idx, weights=G["Vt"][t], minlength=size).reshape(shape)
    sl = (slice(None),) + tuple(slice(0, kk) for kk in k)   # drop NaN bins
    N, S, Q = N[sl], S[sl], Q[sl]

    def prefix(a, lead):
        p = a
        for ax in range(lead, a.ndim):
            p = np.cumsum(p, axis=ax)
        pad = [(0, 0)] * lead + [(1, 0)] * (a.ndim - lead)
        return np.pad(p, pad)

    Pc, Ps, Pq = prefix(N, 1), prefix(S, 1), prefix(Q, 1)
    R = [ranges(kk) for kk in k]
    dims = len(k)

    def boxsum(P, lead):
        out = 0
        for corner in itertools.product((0, 1), repeat=dims):
            ix = [(R[i][1] + 1) if corner[i] else R[i][0] for i in range(dims)]
            sign = (-1) ** (dims - sum(corner))
            sel = np.ix_(*ix)
            out = out + sign * (P[(slice(None),) * lead + sel])
        return out

    C = boxsum(Pc, 1)
    Ss = boxsum(Ps, 1)
    Qs = boxsum(Pq, 1)
    ok = C >= MIN_ROWS
    # a box whose range is full on some dim is a lower-order box: skip (scored by that combo)
    for i in range(dims):
        full = (R[i][0] == 0) & (R[i][1] == k[i] - 1)
        shp = [1] * (dims + 1)
        shp[i + 1] = -1
        ok &= ~full.reshape(shp)
    if not ok.any():
        return []
    Cn = np.where(ok, C, 1.0)
    out = []
    for t in range(nT):
        m = Ss[t] / Cn[t]
        v = np.maximum(Qs[t] / Cn[t] - m * m, 1e-12)
        tt = np.where(ok[t] & (m > 0), m / np.sqrt(v / Cn[t]), -np.inf)
        flat = tt.ravel()
        top = min(G["per_combo"], int(np.isfinite(flat).sum()))
        if top == 0:
            continue
        best = np.argpartition(-flat, top - 1)[:top]
        for b in best:
            pos = np.unravel_index(b, tt.shape)
            out.append((float(flat[b]), float(m[pos]), int(C[(t,) + pos]), t, tuple(cols),
                        tuple(int(R[i][0][pos[i]]) for i in range(dims)),
                        tuple(int(R[i][1][pos[i]]) for i in range(dims))))
    return out


def _init(state):
    G.update(state)


# ---------------------------------------------------------------- strategy eval
def box_mask(Bn, cols, lo, hi, rows):
    m = np.ones(len(rows), dtype=bool)
    for c, a, b in zip(cols, lo, hi):
        v = Bn[rows, c]
        m &= (v >= a) & (v <= b)
    return m


def strategy_stats(Bn, Y, W, rows, cand, C=None):
    """One trade per market: the first qualifying row (rows are time-ordered).
    t-stat over markets, or over clusters (e.g. event days) when C is given:
    trades in one cluster are summed first, since they share one outcome."""
    t_, _, _, tgt, cols, lo, hi = cand
    m = box_mask(Bn, cols, lo, hi, rows) & ~np.isnan(Y[rows, tgt])   # only rows where the trade exists
    r = rows[m]
    if len(r) == 0:
        return dict(n=0, net=0.0, mean_c=0.0, t=0.0, win=0.0)
    _, fi = np.unique(W[r], return_index=True)
    r = r[np.sort(fi)]
    p = Y[r, tgt]
    n = len(p)
    out = dict(n=int(n), net=round(float(p.sum()) * 10, 2), mean_c=round(float(p.mean()) * 100, 3),
               win=round(float((p > 0).mean()), 3))
    if C is not None:
        _, inv = np.unique(C[r], return_inverse=True)
        p = np.bincount(inv, weights=p)
        out["clusters"] = int(len(p))
    k = len(p)
    sd = p.std(ddof=1) if k > 1 else 0.0
    out["t"] = round(float(p.mean() / (sd / math.sqrt(k))) if sd > 0 else 0.0, 2)
    return out


def describe(cand, names, edges, tnames):
    _, _, _, tgt, cols, lo, hi = cand
    parts = []
    for c, a, b in zip(cols, lo, hi):
        e = edges[c]
        lo_v = "-inf" if a == 0 else f"{e[a - 1]:.4g}"
        hi_v = "+inf" if b >= len(e) else f"{e[b]:.4g}"
        parts.append(f"{names[c]} in [{lo_v}, {hi_v})")
    return f"{tnames[tgt]} when " + " AND ".join(parts)


def holm(pvals, alpha=0.05, prior=0):
    """Holm step-down, one-sided p-values. prior = holdout tests already spent on
    the same holdout by earlier runs; they enlarge m (counted as failed tests)."""
    order = np.argsort(pvals)
    m = len(pvals) + prior
    passed = np.zeros(len(pvals), dtype=bool)
    for rank, i in enumerate(order):
        if pvals[i] <= alpha / (m - rank):
            passed[i] = True
        else:
            break
    return passed


def single_excess(Bd, Yd, nb, usable):
    """Per feature: the best excess t (box mean vs the trade's overall mean) over
    its single-feature ranges and all trades, on discovery rows. Used only to pick
    which features get the full triple search, so it ranks information, not profit."""
    Yd = np.nan_to_num(Yd)
    mu, sd = Yd.mean(0), Yd.std(0)
    out = {}
    for j in usable:
        k = int(nb[j])
        b = Bd[:, j].astype(np.int64)
        cnt = np.bincount(b, minlength=k + 1)[:k].astype(float)
        S = np.stack([np.bincount(b, weights=Yd[:, t], minlength=k + 1)[:k] for t in range(Yd.shape[1])])
        Pc, Ps = np.r_[0, np.cumsum(cnt)], np.c_[np.zeros(len(mu)), np.cumsum(S, axis=1)]
        lo, hi = ranges(k)
        C = Pc[hi + 1] - Pc[lo]
        Sm = Ps[:, hi + 1] - Ps[:, lo]
        okc = (C >= MIN_ROWS) & ~((lo == 0) & (hi == k - 1))
        if not okc.any():
            continue
        ex = (Sm[:, okc] / C[okc] - mu[:, None]) / (sd[:, None] / np.sqrt(C[okc]))
        out[j] = float(ex.max())
    return out


def load_kalshi(path):
    r = pickle.load(open(path, "rb"))
    X, W, T, Bq, Aq, names = r["X"], r["W"], r["T"], r["B"], r["A"], r["names"]
    tnames = [k for k in r["Y"] if k != "idx_barrier"]
    Y = np.stack([np.asarray(r["Y"][k], dtype=np.float64) for k in tnames], axis=1)
    # hold to settlement, both sides
    res = {}
    for tk in set(r["tickers"]):
        p = Path("data/cache/BTC") / f"{tk}.json.gz"
        try:
            with gzip.open(p, "rt") as fh:
                res[tk] = json.load(fh)["result"]
        except Exception:
            res[tk] = None
    won_up = np.array([1.0 if res[r["tickers"][w]] == "yes" else 0.0 for w in W])
    known = np.array([res[r["tickers"][w]] in ("yes", "no") for w in W])
    hold = []
    for side, ask, won in (("up", Aq, won_up), ("dn", 1 - Bq, 1 - won_up)):
        entry = np.where(ask > 0.99 + 1e-9, np.nan, np.minimum(ask + 0.01, 0.99))   # no offer below $1: no trade
        fee = np.array([taker_fee(e, 10) if e == e else np.nan for e in entry])
        hold.append(won - entry - fee)
        tnames.append(f"{side}_hold")
    Y = np.concatenate([Y, np.stack(hold, axis=1)], axis=1)
    keep = known & ~np.isnan(Y[:, :-2]).any(axis=1)
    o = np.argsort(T[keep], kind="stable")
    sel = np.flatnonzero(keep)[o]
    return X[sel], Y[sel], W[sel], T[sel], names, tnames


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", choices=["kalshi", "weather", "daily", "all"], default="kalshi")
    ap.add_argument("--rows", default="data/rows-v2-348.pkl")
    ap.add_argument("--val-start", default="2026-07-01")
    ap.add_argument("--hold-start", default="2026-09-16")
    ap.add_argument("--triple-features", type=int, default=40)
    ap.add_argument("--procs", type=int, default=os.cpu_count() or 2)
    ap.add_argument("--out", default="reports/mass_search_kalshi.json")
    ap.add_argument("--prior-holdout-tests", type=int, default=0,
                    help="holdout tests spent by earlier runs on the same holdout (enlarges the Holm correction)")
    a = ap.parse_args(argv)
    t0 = time.time()
    Cl = None
    if a.source in ("weather", "daily", "all"):
        if a.source == "weather":
            from .weather_mass import load_weather as load
        elif a.source == "all":
            from .all_mass import load_all as load
        else:
            from .daily_mass import load_daily as load
        X, Y, W, T, Sp, Cl, names, tnames = load()
        keep = ~np.isnan(Y).all(axis=1)
        X, Y, W, T, Sp, Cl = X[keep], Y[keep], W[keep], T[keep], Sp[keep], Cl[keep]
    else:
        X, Y, W, T, names, tnames = load_kalshi(a.rows)
        Sp = T
    ts = lambda s: int(time.mktime(time.strptime(s, "%Y-%m-%d")))
    vs, hs = ts(a.val_start), ts(a.hold_start)
    disc = np.flatnonzero(Sp < vs)
    val = np.flatnonzero((Sp >= vs) & (Sp < hs))
    hold = np.flatnonzero(Sp >= hs)
    Bn, nb, edges = bin_features(X, np.isin(np.arange(len(T)), disc))
    print(f"rows {len(T)}: discovery {len(disc)}, validation {len(val)}, holdout {len(hold)}; "
          f"{len(names)} features, {len(tnames)} trades; loaded in {time.time() - t0:.0f}s", flush=True)

    Vt = np.ascontiguousarray(~np.isnan(Y[disc].T), dtype=np.float64)    # 0 where the trade cannot be made
    Yt = np.ascontiguousarray(np.nan_to_num(Y[disc].T))
    state = dict(Bd=np.ascontiguousarray(Bn[disc]), Yt=Yt, Yt2=Yt * Yt, Vt=Vt, nb=nb, per_combo=8)
    G.update(state)
    usable = [j for j in range(len(names)) if nb[j] >= 2]

    # count boxes
    nr = {j: int(nb[j]) * (int(nb[j]) + 1) // 2 - 1 for j in usable}      # ranges excluding full
    singles = sum(nr.values())

    # stage 1a: singles + all pairs
    combos = [(j,) for j in usable] + list(itertools.combinations(usable, 2))
    pairs_boxes = sum(nr[i] * nr[j] for i, j in itertools.combinations(usable, 2))
    with Pool(a.procs, initializer=_init, initargs=(state,)) as pool:
        res = pool.map(score_combo, combos, chunksize=64)
    cands = [c for r in res for c in r]
    print(f"singles+pairs: {singles + pairs_boxes:,} boxes x {len(tnames)} trades = "
          f"{(singles + pairs_boxes) * len(tnames):,} rules scored ({time.time() - t0:.0f}s)", flush=True)

    # stage 1b: triples over the features that score best alone (discovery only)
    best_single = single_excess(Bn[disc], Y[disc], nb, usable)
    top = sorted(best_single, key=best_single.get, reverse=True)[:a.triple_features]
    triples = list(itertools.combinations(top, 3))
    trip_boxes = sum(nr[i] * nr[j] * nr[k] for i, j, k in triples)
    with Pool(a.procs, initializer=_init, initargs=(state,)) as pool:
        res = pool.map(score_combo, triples, chunksize=8)
    cands += [c for r in res for c in r]
    total = (singles + pairs_boxes + trip_boxes) * len(tnames)
    print(f"triples over top {len(top)} features: {trip_boxes:,} boxes; total rules scored "
          f"{total:,} ({time.time() - t0:.0f}s)", flush=True)

    # keep best per trade
    by_t = {}
    for c in cands:
        by_t.setdefault(c[3], []).append(c)
    kept = []
    for t, cs in by_t.items():
        cs.sort(key=lambda c: -c[0])
        kept += cs[:KEEP]
    print(f"discovery: kept {len(kept)} boxes; best discovery t {max(c[0] for c in kept):.1f}", flush=True)

    # stage 2: validation as strategies
    vmid = np.median(Sp[val])
    v1, v2 = val[Sp[val] < vmid], val[Sp[val] >= vmid]
    passed = []
    for c in kept:
        sv = strategy_stats(Bn, Y, W, val, c, Cl)
        if sv["n"] < 30 or sv["t"] < 2.5:
            continue
        s1, s2 = strategy_stats(Bn, Y, W, v1, c, Cl), strategy_stats(Bn, Y, W, v2, c, Cl)
        if s1["net"] <= 0 or s2["net"] <= 0:
            continue
        sd = strategy_stats(Bn, Y, W, disc, c, Cl)
        passed.append((c, sd, sv))
    passed.sort(key=lambda x: -x[2]["t"])
    # drop near-duplicates (same trade, same features)
    seen, final = set(), []
    for c, sd, sv in passed:
        key = (c[3], c[4])
        if key in seen:
            continue
        seen.add(key)
        final.append((c, sd, sv))
    final = final[:TOP_HOLDOUT]
    print(f"validation: {len(passed)} of {len(kept)} pass; {len(final)} distinct go to the holdout", flush=True)

    # stage 3: holdout, once
    out_rows = []
    pv = []
    for c, sd, sv in final:
        sh = strategy_stats(Bn, Y, W, hold, c, Cl)
        p = 0.5 * math.erfc(sh["t"] / math.sqrt(2)) if sh["n"] > 1 else 1.0
        pv.append(p)
        out_rows.append(dict(rule=describe(c, names, edges, tnames), discovery=sd, validation=sv, holdout=sh,
                             holdout_p_one_sided=round(p, 5),
                             box=dict(trade=int(c[3]), cols=[int(x) for x in c[4]], lo=[int(x) for x in c[5]],
                                      hi=[int(x) for x in c[6]])))
    ok = holm(np.array(pv), prior=a.prior_holdout_tests) if pv else []
    for r_, o in zip(out_rows, ok):
        r_["passes_holm"] = bool(o) and r_["holdout"]["net"] > 0
    summary = dict(rules_scored=int(total), rows=len(T), discovery_rows=len(disc), validation_rows=len(val),
                   holdout_rows=len(hold), kept_after_discovery=len(kept), passed_validation=len(passed),
                   sent_to_holdout=len(final), passed_holdout=int(sum(r_["passes_holm"] for r_ in out_rows)),
                   splits=dict(validation_start=a.val_start, holdout_start=a.hold_start), finalists=out_rows,
                   names=names, trades=tnames, edges=edges,
                   seconds=round(time.time() - t0))
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(summary, indent=1))
    for r_ in out_rows:
        print(json.dumps(r_))
    print(json.dumps({k: v for k, v in summary.items() if k != "finalists"}))


if __name__ == "__main__":
    main()
