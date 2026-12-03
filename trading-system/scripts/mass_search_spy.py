"""Mass rule search for SPY 9:30-11:00 on 2010-2019 minute data (in-sample only).

Every one-, two- and three-feature box over ~40 causal features, for 2 sides x 6 exits,
scored at once with prefix sums (the engine in kbot/mass_search.py). Data split by time,
each stage seeing fewer rules:

  discovery   2010-2015   score every box; keep the best per trade
  validation  2016-2017   one trade per day (first qualifying decision time); pass if
                          t >= 2.5 and profitable in both years
  holdout     2018-2019   top 20 distinct passers, scored once, Holm 5% one-sided

2020+ stays untouched (the project's frozen out-of-sample period).

Decision times: 9:35, 9:40, 9:45, 9:50, 10:00, 10:15, 10:30, 10:45. The signal is read at the
close of the previous bar and filled at the next bar's open. Exits: after 5, 15 or 30 minutes,
at 10:55, or with a stop/target (0.15%/0.30% and 0.25%/0.25%, stop first within a bar, flat at
10:55). Cost: 2.5 bp round trip (about the project's unfavorable share-cost scenario).
P&L is in basis points of SPY per trade.

  python scripts/mass_search_spy.py
  MASS_ROUND=2 python scripts/mass_search_spy.py   # 15 decision times, 9 exits, 14 more features;
                                                   # Holm counts round 1's holdout test
"""
from __future__ import annotations

import datetime as dt
import itertools
import json
import math
import os
import sys
import time
from multiprocessing import Pool
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT.parent))
import kbot.mass_search as ms  # noqa: E402
from tradesys.data_ingestion.free_sources import spy_equivalent  # noqa: E402
from tradesys.feature_engineering.features import daily_context, intraday  # noqa: E402
from tradesys.market_calendar import previous_session  # noqa: E402

COST_BP = 2.5
ROUND = int(os.environ.get("MASS_ROUND", "1"))
DECISIONS = (5, 10, 15, 20, 30, 45, 60, 75) if ROUND == 1 else tuple(range(5, 80, 5))
FLAT = 85                                   # 10:55 bar
EXITS = ("5m", "15m", "30m", "1055", "s15t30", "s25t25") if ROUND == 1 else \
    ("5m", "10m", "15m", "30m", "45m", "60m", "1055", "s15t30", "s25t25")
PRIOR_HOLDOUT_TESTS = 0 if ROUND == 1 else 1      # round 1 spent 1 test on 2018-2019


def load():
    yd = ROOT / "data" / "raw" / "yahoo"
    spy, spx = pd.read_parquet(yd / "SPY_1d.parquet"), pd.read_parquet(yd / "GSPC_1d.parquet")
    spy.index, spx.index = [d.date() for d in spy.index], [d.date() for d in spx.index]
    div = pd.read_parquet(yd / "SPY_dividends.parquet")["amount"]
    div.index = [d.date() for d in div.index]
    vix = pd.read_parquet(yd / "VIX_1d.parquet")["close"]
    vix.index = [d.date() for d in vix.index]
    raw = pd.read_parquet(ROOT / "data" / "raw" / "oanda" / "SPX500_USD_1m.parquet")
    raw = raw[(raw.index >= "2009-10-01") & (raw.index < "2020-01-01")]       # in-sample guard
    bars = spy_equivalent(raw, spy, spx)
    fomc = {dt.date.fromisoformat(x) for x in json.loads((ROOT / "data" / "raw" / "fed" / "fomc_dates.json").read_text())}
    return bars, div, vix, fomc


def build():
    bars, div, vix, fomc = load()
    dc = daily_context(bars, dividends=div, vix=vix)
    it = intraday(bars)
    full = it
    # previous session's last-hour return (known before today's open)
    lh = full.groupby("day").apply(lambda g: g["close"].iloc[-1] / g["close"][g["minute"] <= g["minute"].max() - 60].iloc[-1] - 1
                                   if (g["minute"] <= g["minute"].max() - 60).any() else np.nan)
    lh_prev = lh.shift(1).to_dict()
    vprev = dc["vix_prev"]
    vix_chg = (vprev / vprev.shift(1) - 1).to_dict()
    ret_d20 = (dc["prev_close"] / dc["prev_close"].shift(20) - 1).to_dict()
    it = it[it["minute"] <= FLAT]
    days = sorted(set(it["day"]))
    days = [d for d in days if dt.date(2010, 1, 1) <= d <= dt.date(2019, 12, 31)]
    di = {d: i for i, d in enumerate(days)}
    it = it[it["day"].isin(di)]
    nD = len(days)
    O = np.full((nD, FLAT + 1), np.nan); H = O.copy(); L = O.copy(); C = O.copy()
    r = di_idx = it["day"].map(di).to_numpy()
    m = it["minute"].to_numpy()
    O[r, m], H[r, m], L[r, m], C[r, m] = it["open"], it["high"], it["low"], it["close"]
    feats_rows, Yrows, G, T = [], [], [], []
    it_idx = {(d, mm): k for k, (d, mm) in enumerate(zip(it["day"], it["minute"]))}
    itv = it.reset_index(drop=True)
    for d in days:
        i = di[d]
        ctx = dc.loc[d] if d in dc.index else None
        if ctx is None or not np.isfinite(ctx["prev_close"]):
            continue
        for dm in DECISIONS:
            k = it_idx.get((d, dm - 1))
            if k is None or not np.isfinite(O[i, dm]):
                continue
            row = itv.iloc[k]
            c = row["close"]
            sr = row["sess_high"] - row["sess_low"]
            f = {
                "minute": dm,
                "gap_adj": ctx["gap_adj"],
                "ret_open": row["ret_open"],
                "ret_prev_close": c / ctx["prev_close"] - 1,
                "roc5": row["roc5"], "roc15": row["roc15"], "rsi14": row["rsi14"],
                "vwap_dist": c / row["vwap"] - 1 if row["vwap"] == row["vwap"] else np.nan,
                "ema20_dist": c / row["ema20"] - 1,
                "ema9_20": row["ema9"] / row["ema20"] - 1,
                "macd_hist": (row["macd"] - row["macd_sig"]) / c,
                "bb_pos": (c - row["bb_dn"]) / (row["bb_up"] - row["bb_dn"]) if row["bb_up"] > row["bb_dn"] else np.nan,
                "range_pos": (c - row["sess_low"]) / sr if sr > 0 else np.nan,
                "sess_range_atr": sr / ctx["atr_d14"] if ctx["atr_d14"] > 0 else np.nan,
                "noise_pos": row["ret_open"] / row["noise_sigma"] if row["noise_sigma"] > 0 else np.nan,
                "rv30": row["rv30"], "atr14_pct": row["atr14"] / c,
                "relvol": row["relvol"], "cum_relvol": row["cum_relvol"],
                "or5_pos": _orpos(c, row.get("or5_high"), row.get("or5_low")),
                "or15_pos": _orpos(c, row.get("or15_high"), row.get("or15_low")),
                "or30_pos": _orpos(c, row.get("or30_high"), row.get("or30_low")),
                "prev_hi_dist": c / ctx["prev_high"] - 1, "prev_lo_dist": c / ctx["prev_low"] - 1,
                "pm_hi_dist": c / ctx["pm_high"] - 1 if ctx["pm_high"] == ctx["pm_high"] else np.nan,
                "pm_lo_dist": c / ctx["pm_low"] - 1 if ctx["pm_low"] == ctx["pm_low"] else np.nan,
                "high20_dist": c / ctx["high20"] - 1, "low20_dist": c / ctx["low20"] - 1,
                "ret_d1": ctx["ret_d1"], "ret_d5": ctx["ret_d5"], "sma_d20_dist": ctx["sma_d20_dist"],
                "rv_d20": ctx["rv_d20"], "atr_d14_pct": ctx["atr_d14"] / ctx["prev_close"],
                "prev_range_atr": ctx["prev_range"] / ctx["atr_d14"] if ctx["atr_d14"] > 0 else np.nan,
                "vix_prev": ctx.get("vix_prev", np.nan),
                "dow": d.weekday(), "month": d.month, "tom": float(bool(ctx["tom"])),
                "pre_holiday": float(bool(ctx["pre_holiday"])),
                "nr7": float(bool(ctx["nr7"])) if ctx["nr7"] is not pd.NA else np.nan,
                "fomc": float(d in FOMC), "fomc_eve": float(d in FOMC_EVE),
            }
            if ROUND >= 2:
                f.update(_extra(O[i], H[i], L[i], C[i], dm, c, ctx, row, d, lh_prev, vix_chg, ret_d20))
            y = _targets(O[i], H[i], L[i], dm)
            if y is None:
                continue
            feats_rows.append(f); Yrows.append(y); G.append(i); T.append(i * 100 + dm)
    names = list(feats_rows[0])
    X = np.array([[fr[n] for n in names] for fr in feats_rows], dtype=np.float64)
    tnames = [f"{s}_{e}" for s in ("long", "short") for e in EXITS]
    Y = np.array(Yrows, dtype=np.float64)
    return X.astype(np.float32), Y, np.array(G), np.array(T), names, tnames, days


def _extra(o, h, l, cl, dm, c, ctx, row, d, lh_prev, vix_chg, ret_d20):
    """Round-2 features, all known at the close of bar dm-1."""
    atr = ctx["atr_d14"]
    seg = cl[max(0, dm - 15):dm]
    seg_o = o[max(0, dm - 15):dm]
    up = np.nanmean(seg > seg_o) if len(seg) else np.nan
    dirs = np.sign(cl[:dm] - o[:dm])
    k, last = 0, 0.0
    for v in dirs[::-1]:
        if not np.isfinite(v) or v == 0 or (last and v != last):
            break
        last = v
        k += 1
    hh, ll = h[:dm], l[:dm]
    pc = ctx["prev_close"]
    rng_prev = ctx["prev_high"] - ctx["prev_low"]
    return {
        "first5_ret": cl[4] / o[0] - 1 if dm >= 5 and np.isfinite(cl[4]) else np.nan,
        "first5_range_atr": (np.nanmax(h[:5]) - np.nanmin(l[:5])) / atr if dm >= 5 and atr > 0 else np.nan,
        "up_bars_15": up,
        "consec": k * last,
        "since_high": dm - 1 - int(np.nanargmax(hh)) if np.isfinite(hh).any() else np.nan,
        "since_low": dm - 1 - int(np.nanargmin(ll)) if np.isfinite(ll).any() else np.nan,
        "gap_filled": float(np.nanmin(ll) <= pc <= np.nanmax(hh)) if np.isfinite(hh).any() else np.nan,
        "gap_atr": (o[0] - pc) / atr if atr > 0 else np.nan,
        "pm_range_atr": (ctx["pm_high"] - ctx["pm_low"]) / atr if atr > 0 and ctx["pm_high"] == ctx["pm_high"] else np.nan,
        "round_dist": c - round(c),
        "vix_chg": vix_chg.get(d, np.nan),
        "yday_last_hour": lh_prev.get(d, np.nan),
        "yday_close_loc": (pc - ctx["prev_low"]) / rng_prev if rng_prev > 0 else np.nan,
        "ret_d20": ret_d20.get(d, np.nan),
    }


def _orpos(c, hi, lo):
    if hi is None or lo is None or not (hi == hi) or not (lo == lo) or hi <= lo:
        return np.nan
    return (c - lo) / (hi - lo)


def _targets(o, h, l, dm):
    e = o[dm]
    if not np.isfinite(e) or not np.isfinite(o[FLAT]):
        return None
    out = {}
    for side, sg in (("long", 1), ("short", -1)):
        vals = []
        for ex in EXITS:
            if ex.endswith("m"):
                j = min(dm + int(ex[:-1]), FLAT)
                x = o[j]
                if not np.isfinite(x):
                    return None
                ret = sg * (x / e - 1)
            elif ex == "1055":
                ret = sg * (o[FLAT] / e - 1)
            else:
                s, t = (0.0015, 0.0030) if ex == "s15t30" else (0.0025, 0.0025)
                ret = None
                for j in range(dm, FLAT):
                    if not np.isfinite(h[j]):
                        continue
                    if sg == 1:
                        if l[j] <= e * (1 - s):
                            ret = -s; break
                        if h[j] >= e * (1 + t):
                            ret = t; break
                    else:
                        if h[j] >= e * (1 + s):
                            ret = -s; break
                        if l[j] <= e * (1 - t):
                            ret = t; break
                if ret is None:
                    ret = sg * (o[FLAT] / e - 1)
            vals.append(ret * 1e4 - COST_BP)
        out[side] = vals
    return out["long"] + out["short"]


FOMC: set = set()
FOMC_EVE: set = set()


def stats(Bn, Y, G, rows, cand):
    _, _, _, tgt, cols, lo, hi = cand
    m = ms.box_mask(Bn, cols, lo, hi, rows)
    r = rows[m]
    if len(r) == 0:
        return dict(n=0, net_bp=0.0, mean_bp=0.0, t=0.0, win=0.0)
    g = G[r]
    first = np.r_[True, g[1:] != g[:-1]]
    p = Y[r[first], tgt]
    n = len(p)
    sd = p.std(ddof=1) if n > 1 else 0.0
    return dict(n=int(n), net_bp=round(float(p.sum()), 1), mean_bp=round(float(p.mean()), 2),
                t=round(float(p.mean() / (sd / math.sqrt(n))) if sd > 0 else 0.0, 2),
                win=round(float((p > 0).mean()), 3),
                usd_per_trade_100k=round(float(p.mean()) * 10, 2))


def main():
    global FOMC, FOMC_EVE
    t0 = time.time()
    fomc = {dt.date.fromisoformat(x) for x in json.loads((ROOT / "data" / "raw" / "fed" / "fomc_dates.json").read_text())}
    FOMC = fomc
    FOMC_EVE = {previous_session(d) for d in fomc}
    cache = ROOT / "data" / "processed" / f"mass_rows_spy{'' if ROUND == 1 else f'_r{ROUND}'}.npz"
    if cache.exists():
        z = np.load(cache, allow_pickle=True)
        X, Y, G, T, names, tnames = z["X"], z["Y"], z["G"], z["T"], list(z["names"]), list(z["tnames"])
        days = list(z["days"])
    else:
        X, Y, G, T, names, tnames, days = build()
        cache.parent.mkdir(parents=True, exist_ok=True)
        np.savez(cache, X=X, Y=Y, G=G, T=T, names=np.array(names, dtype=object),
                 tnames=np.array(tnames, dtype=object), days=np.array(days, dtype=object))
    order = np.argsort(T, kind="stable")
    X, Y, G, T = X[order], Y[order], G[order], T[order]
    yr = np.array([days[g].year for g in G])
    disc = np.flatnonzero(yr <= 2015)
    val = np.flatnonzero((yr >= 2016) & (yr <= 2017))
    hold = np.flatnonzero((yr >= 2018) & (yr <= 2019))
    Bn, nb, edges = ms.bin_features(X, np.isin(np.arange(len(T)), disc))
    print(f"rows {len(T)} ({len(days)} sessions): discovery {len(disc)}, validation {len(val)}, holdout {len(hold)}; "
          f"{len(names)} features, {len(tnames)} trades; {time.time() - t0:.0f}s", flush=True)
    ms.MIN_ROWS = 150
    Yt = np.ascontiguousarray(Y[disc].T)
    state = dict(Bd=np.ascontiguousarray(Bn[disc]), Yt=Yt, Yt2=Yt * Yt, nb=nb, per_combo=8)
    usable = [j for j in range(len(names)) if nb[j] >= 2]
    nr = {j: int(nb[j]) * (int(nb[j]) + 1) // 2 - 1 for j in usable}
    combos = [(j,) for j in usable] + list(itertools.combinations(usable, 2)) + list(itertools.combinations(usable, 3))
    nbox = sum(math.prod(nr[c] for c in cb) for cb in combos)
    with Pool(os.cpu_count() or 2, initializer=ms._init, initargs=(state,)) as pool:
        res = pool.map(ms.score_combo, combos, chunksize=16)
    cands = [c for r in res for c in r]
    print(f"scored {nbox * len(tnames):,} rules ({nbox:,} boxes x {len(tnames)} trades) in {time.time() - t0:.0f}s", flush=True)
    by_t: dict = {}
    for c in cands:
        by_t.setdefault(c[3], []).append(c)
    kept = []
    for t, cs in by_t.items():
        cs.sort(key=lambda c: -c[0])
        kept += cs[:ms.KEEP]
    y16, y17 = val[yr[val] == 2016], val[yr[val] == 2017]
    passed = []
    for c in kept:
        sv = stats(Bn, Y, G, val, c)
        if sv["n"] < 20 or sv["t"] < 2.5:
            continue
        if stats(Bn, Y, G, y16, c)["net_bp"] <= 0 or stats(Bn, Y, G, y17, c)["net_bp"] <= 0:
            continue
        passed.append((c, stats(Bn, Y, G, disc, c), sv))
    passed.sort(key=lambda x: -x[2]["t"])
    seen, final = set(), []
    for c, sd, sv in passed:
        if (c[3], c[4]) in seen:
            continue
        seen.add((c[3], c[4]))
        final.append((c, sd, sv))
    final = final[:ms.TOP_HOLDOUT]
    print(f"discovery kept {len(kept)}; validation passed {len(passed)}; {len(final)} distinct to holdout", flush=True)
    rows, pv = [], []
    for c, sd, sv in final:
        sh = stats(Bn, Y, G, hold, c)
        p = 0.5 * math.erfc(sh["t"] / math.sqrt(2)) if sh["n"] > 1 else 1.0
        pv.append(p)
        rows.append(dict(rule=ms.describe(c, names, edges, tnames), discovery=sd, validation=sv, holdout=sh,
                         holdout_p_one_sided=round(p, 5)))
    ok = ms.holm(np.array(pv), prior=PRIOR_HOLDOUT_TESTS) if pv else []
    for r_, o in zip(rows, ok):
        r_["passes_holm"] = bool(o) and r_["holdout"]["net_bp"] > 0
    summary = dict(rules_scored=int(nbox * len(tnames)), rows=len(T), sessions=len(days),
                   kept_after_discovery=len(kept), passed_validation=len(passed), sent_to_holdout=len(final),
                   passed_holdout=int(sum(r_["passes_holm"] for r_ in rows)), cost_bp=COST_BP, round=ROUND,
                   prior_holdout_tests=PRIOR_HOLDOUT_TESTS,
                   finalists=rows, seconds=round(time.time() - t0))
    out = ROOT / "reports" / "research" / f"mass_search_spy{'' if ROUND == 1 else f'_r{ROUND}'}.json"
    out.write_text(json.dumps(summary, indent=1, default=str))
    for r_ in rows:
        print(json.dumps(r_, default=str))
    print(json.dumps({k: v for k, v in summary.items() if k != "finalists"}))


if __name__ == "__main__":
    main()
