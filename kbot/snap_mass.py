"""Mass rule search on monthly snapshots of long-dated Kalshi markets.

Declared 2026-12-06 ~04:45 UTC, before the search was run (the code below is
the declaration). The data are the samples the declared tests already used:
kalshi_nothing (deadline markets), deadline_oos (other deadline wordings) and
kalshi_longdated (12,008 long-dated non-deadline markets). Their aggregate
results are known (deadline NO made money; long-dated NO lost), so the
search will re-find deadline NO; what it adds is a disciplined look at
everything else, guarded by a time-split holdout.

Rows: every (market, month start 2024-01 .. 2026-11) where the market is open
(open 2+ days, before close, horizon 7+ days ahead; horizon = deadline for
deadline markets, latest_expiration_time otherwise) and the daily candle in
the 48 h before has a YES bid and ask no more than 10c apart.

Features (binned with fixed edges, written below, not fitted):
  kind      deadline / other
  cat       Kalshi category (categories with < 300 rows -> "Other")
  p         YES mid: 2, 5, 10, 20, 30, 40, 60, 80, 90, 95, 98c
  days      days to horizon: 7, 30, 90, 180, 365, inf
  spread    YES ask - bid: 0-2c, 2-5c, 5-10c
  nev       markets in the event: 1, 2-5, 6-20, 21+
  age       days since open: 2-14, 14-60, 60-180, 180+
  mom       mid now - mid 30 days earlier: < -5c, -5..+5c, > +5c (missing: no box)

A rule is a box over one to three features (a single category for kind and
cat, any contiguous range of bins for the others) and a side: buy YES at the
YES ask or NO at 1 - YES bid, plus the taker fee (per 100 contracts), held to
settlement, 1 contract. A rule trades each market once, at its first
qualifying snapshot. Profit is summed per event; t is over events.

Splits by snapshot date, at the 50% and 75% quantiles of all rows' dates
(rounded down to a month start; computed before any payoff is read):
1. discovery: every rule; keep those with >= 25 events, mean > 0, t >= 3;
   the best 1,000 per side by t go on;
2. validation: pass with >= 15 events, t >= 2.5 and both halves (by date)
   positive;
3. holdout: the 20 passing rules with the best validation t, scored once;
   one-sided p from t over events, Holm at 5%.

  python -m kbot.snap_mass build
  python -m kbot.snap_mass search
"""
from __future__ import annotations

import argparse
import gzip
import itertools
import json
import math
import pickle
import time
from collections import Counter
from datetime import datetime, timezone
from multiprocessing import Pool
from pathlib import Path

import numpy as np

from . import deadline_oos as OOS
from . import kalshi_longdated as LD
from . import kalshi_nothing as KN
from .kalshi_nothing import log, taker_fee, ts

ROWS = Path("data/snap_mass/rows.pkl")
REPORT = Path("reports/snap_mass.json")
P_EDGES = [0.02, 0.05, 0.10, 0.20, 0.30, 0.40, 0.60, 0.80, 0.90, 0.95, 0.98]
D_EDGES = [7, 30, 90, 180, 365, 1e9]
S_EDGES = [0.0, 0.02, 0.05, 0.1000001]
N_EDGES = [1, 2, 6, 21, 1e9]
A_EDGES = [2, 14, 60, 180, 1e9]
M_EDGES = [-1.0, -0.05, 0.05, 1.0]
FEATS = ["kind", "cat", "p", "days", "spread", "nev", "age", "mom"]
ORDINAL = {"p", "days", "spread", "nev", "age", "mom"}
MIN_EV_D, T_D, KEEP = 25, 3.0, 1000
MIN_EV_V, T_V, TOP_H = 15, 2.5, 20
G: dict = {}


def months():
    out, y, mo = [], 2024, 1
    while (y, mo) <= (2026, 11):
        out.append(datetime(y, mo, 1, tzinfo=timezone.utc).timestamp())
        y, mo = (y + 1, 1) if mo == 12 else (y, mo + 1)
    return out


def binof(x, edges):
    for i in range(len(edges) - 1):
        if edges[i] <= x < edges[i + 1]:
            return i
    return -1


def build():
    S = months()
    srcs = []
    U, _ = KN.universe()
    C = {}
    for line in gzip.open(KN.DATA / "candles.jsonl.gz", "rt"):
        x = json.loads(line)
        C[x["ticker"]] = x["candles"]
    srcs.append(("deadline", U, C, lambda m: m["deadline"]))
    U2, _ = OOS.universe()
    srcs.append(("deadline", U2, OOS.read_candles(), lambda m: m["deadline"]))
    U3, _ = LD.universe()
    srcs.append(("other", U3, LD.read_candles(), lambda m: ts(m["latest"])))
    rows, mk, ev = [], {}, {}
    for kind, U, C, hz in srcs:
        nev = Counter(m["event"] for m in U)
        for m in U:
            cs = C.get(m["ticker"]) or []
            if not cs:
                continue
            o, c, h = ts(m["open_time"]), ts(m["close_time"]), hz(m)
            win = 1.0 if m["result"] == "yes" else 0.0
            for d in S:
                if not (o + 2 * 86400 <= d < c and h - d >= 7 * 86400):
                    continue
                q = [(t, b, a) for t, b, a in cs if d - 48 * 3600 < t <= d and b is not None and a is not None and 0 < a - b <= 0.10]
                if not q:
                    continue
                t, b, a = max(q)
                p = (a + b) / 2
                if not 0.02 <= p < 0.98:
                    continue
                q0 = [(t, b, a) for t, b, a in cs if d - 30 * 86400 - 48 * 3600 < t <= d - 30 * 86400 and b is not None and a is not None and a > b]
                mom = p - (q0[-1][1] + q0[-1][2]) / 2 if q0 else None
                n_ev = m.get("n_in_event") or nev[m["event"]]
                rows.append(dict(mk=mk.setdefault(m["ticker"], len(mk)), ev=ev.setdefault(m["event"], len(ev)), d=d,
                                 kind=kind, cat=m.get("category") or "None", p=binof(p, P_EDGES), days=binof((h - d) / 86400, D_EDGES),
                                 spread=binof(a - b, S_EDGES), nev=binof(n_ev, N_EDGES), age=binof((d - o) / 86400, A_EDGES),
                                 mom=binof(mom, M_EDGES) if mom is not None else -1,
                                 yes=win - a - taker_fee(a, 100), no=(1 - win) - (1 - b) - taker_fee(1 - b, 100)))
    rows.sort(key=lambda r: (r["mk"], r["d"]))
    ds = sorted(r["d"] for r in rows)
    def floor_month(x):
        dt = datetime.fromtimestamp(x, timezone.utc)
        return datetime(dt.year, dt.month, 1, tzinfo=timezone.utc).timestamp()
    D1, D2 = floor_month(ds[len(ds) // 2]), floor_month(ds[3 * len(ds) // 4])
    cats = Counter(r["cat"] for r in rows if r["d"] < D1)
    keep = {c for c, n in cats.items() if n >= 300}
    for r in rows:
        if r["cat"] not in keep:
            r["cat"] = "Other"
    ROWS.parent.mkdir(parents=True, exist_ok=True)
    pickle.dump(dict(rows=rows, D1=D1, D2=D2), open(ROWS, "wb"))
    log(f"{len(rows)} rows, {len(mk)} markets, {len(ev)} events; discovery < {datetime.fromtimestamp(D1, timezone.utc).date()}, "
        f"holdout >= {datetime.fromtimestamp(D2, timezone.utc).date()}; categories {sorted(keep)}")


def atoms(name, vals):
    if name not in ORDINAL:
        return [((v,), str(v)) for v in vals]
    vs = sorted(v for v in vals if v >= 0)
    out = []
    for i in range(len(vs)):
        for j in range(i, len(vs)):
            if i == 0 and j == len(vs) - 1:
                continue
            out.append((tuple(vs[i:j + 1]), f"{vs[i]}-{vs[j]}"))
    return out


def score(idx, pay, ev, n_min):
    if len(idx) == 0:
        return None
    s = np.bincount(ev[idx], weights=pay[idx])
    cnt = np.bincount(ev[idx])
    v = s[cnt > 0]
    n = len(v)
    if n < n_min:
        return None
    mu, sd = v.mean(), v.std(ddof=1)
    return dict(n_ev=n, trades=len(idx), mean=float(mu), t=float(mu / sd * math.sqrt(n)) if sd > 0 else 0.0, total=float(v.sum()))


def first_per_market(mask):
    idx = np.flatnonzero(mask)
    if len(idx) == 0:
        return idx
    mk = G["mk"][idx]
    return idx[np.r_[True, mk[1:] != mk[:-1]]]


def eval_rule(rule):
    (combo, side) = rule
    m = np.ones(G["n"], dtype=bool)
    for f, vals, _ in combo:
        m &= G["A"][f][vals]
    idx = first_per_market(m)
    d = G["d"][idx]
    pay = G[side]
    return idx, d, pay


def disc_worker(rules):
    out = []
    for rule in rules:
        idx, d, pay = eval_rule(rule)
        r = score(idx[d < G["D1"]], pay, G["ev"], MIN_EV_D)
        if r and r["mean"] > 0 and r["t"] >= T_D:
            out.append((r["t"], rule, r))
    return out


def init(rows, D1, D2):
    G["n"] = len(rows)
    G["mk"] = np.array([r["mk"] for r in rows])
    G["ev"] = np.array([r["ev"] for r in rows])
    G["d"] = np.array([r["d"] for r in rows], dtype=float)
    G["yes"] = np.array([r["yes"] for r in rows])
    G["no"] = np.array([r["no"] for r in rows])
    G["D1"], G["D2"] = D1, D2
    G["A"] = {}
    for f in FEATS:
        col = np.array([r[f] for r in rows])
        G["A"][f] = {}
        for vals, _ in atoms(f, set(col.tolist())):
            G["A"][f][vals] = np.isin(col, vals)


def search():
    X = pickle.load(open(ROWS, "rb"))
    rows, D1, D2 = X["rows"], X["D1"], X["D2"]
    init(rows, D1, D2)
    AT = {f: [(f, vals, lab) for vals, lab in atoms(f, set(r[f] for r in rows))] for f in FEATS}
    rules = []
    for k in (1, 2, 3):
        for fs in itertools.combinations(FEATS, k):
            for combo in itertools.product(*(AT[f] for f in fs)):
                for side in ("yes", "no"):
                    rules.append((combo, side))
    log(f"{len(rules)} rules over {len(rows)} rows")
    chunks = [rules[i::16] for i in range(16)]
    with Pool(4) as pool:
        res = [x for part in pool.map(disc_worker, chunks) for x in part]
    log(f"discovery: {len(res)} rules with t >= {T_D}")
    kept = []
    for side in ("yes", "no"):
        kept += sorted((x for x in res if x[1][1] == side), key=lambda x: -x[0])[:KEEP]
    val = []
    for t, rule, rd in kept:
        idx, d, pay = eval_rule(rule)
        sel = idx[(d >= D1) & (d < D2)]
        r = score(sel, pay, G["ev"], MIN_EV_V)
        if not r or r["t"] < T_V:
            continue
        dm = np.median(G["d"][sel])
        h1, h2 = pay[sel[G["d"][sel] < dm]].sum(), pay[sel[G["d"][sel] >= dm]].sum()
        if h1 > 0 and h2 > 0:
            val.append((r["t"], rule, rd, r))
    val.sort(key=lambda x: -x[0])
    log(f"validation: {len(val)} pass")
    top = val[:TOP_H]
    hold = []
    for tv, rule, rd, rv in top:
        idx, d, pay = eval_rule(rule)
        r = score(idx[d >= D2], pay, G["ev"], 1) or dict(n_ev=0, trades=0, mean=0.0, t=0.0, total=0.0)
        p = 0.5 * math.erfc(r["t"] / math.sqrt(2)) if r["n_ev"] > 1 else 1.0
        hold.append(dict(rule=" & ".join(f"{f}={lab}" for f, _, lab in rule[0]) + f" -> buy {rule[1].upper()}",
                         discovery=rd, validation=rv, holdout=r, p=p))
    order = sorted(range(len(hold)), key=lambda i: hold[i]["p"])
    alive = True
    for k, i in enumerate(order):
        alive = alive and hold[i]["p"] <= 0.05 / (len(hold) - k)
        hold[i]["holm_pass"] = alive
    rep = dict(declared="kbot/snap_mass.py docstring", rules=len(rules), rows=len(rows),
               discovery_hits=len(res), validation_pass=len(val), holdout=hold)
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(rep, indent=1, default=str))
    for h in hold:
        print(("PASS " if h["holm_pass"] else "fail ") + h["rule"], {k: round(v, 3) if isinstance(v, float) else v for k, v in h["holdout"].items()})


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["build", "search"])
    a = ap.parse_args(argv)
    {"build": build, "search": search}[a.cmd]()


if __name__ == "__main__":
    main()
