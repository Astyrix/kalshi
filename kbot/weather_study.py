"""Do public NWS forecasts beat Kalshi's daily-high-temperature prices?

Rules declared 2026-12-03, before any result was looked at.

Model, for city c, target day D (the market's date), at quote time t:
* mu, sigma: the National Blend of Models text guidance (NBS) from the latest
  run whose run time is at least 90 minutes before t: TXN (max temperature)
  and XND (its standard deviation) at forecast time (D+1) 00Z.
* Bias and spread scale per city, fitted on the calibration period only
  (Dec 2025 - May 2026): T ~ Normal(mu + bias, (k * sigma)^2), where T is the
  settled high (the market's expiration value).
* Once day D has started (local standard time, as the climate report uses), the
  highest ASOS temperature so far, m, is known: the high is at least
  round(m) - 1 (1 F slack for rounding and 5-minute peaks the hourly reports
  miss). The normal is truncated there.
* P(yes) for "a to b" = P(a - 0.5 < T < b + 0.5); "above f" = P(T > f + 0.5);
  "below c" = P(T < c - 0.5).

Trades: at each hourly quote, buy YES if P(yes) - ask >= E, or NO if
P(no) - (1 - bid) >= E, for E in 3, 5, 10 and 15c. The ask must be 3-97c, at
most one trade per market (the first signal), held to settlement. Costs:
ask + 1c, plus Kalshi's taker fee (10 contracts). Results are reported per
period: calibration (Dec-May), validation (Jun-Aug), holdout (Sep-Dec), and
by how far ahead the trade is (more than 24 h, 6-24 h, under 6 h before the
close).

  python -m kbot.weather_study
"""
from __future__ import annotations

import argparse
import csv
import gzip
import json
import math
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import numpy as np

from .strategy import taker_fee
from .weather_data import CITIES

STD_OFFSET = {"America/New_York": -5, "America/Chicago": -6, "America/Denver": -7, "America/Phoenix": -7,
              "America/Los_Angeles": -8}
MON = {m: i for i, m in enumerate(["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"], 1)}
EDGES = (0.03, 0.05, 0.10, 0.15)
CAL_END = date(2026, 6, 1)
VAL_END = date(2026, 9, 1)


def ev_date(event: str) -> date:
    s = event.split("-")[1]                       # 26DEC02
    return date(2000 + int(s[:2]), MON[s[2:5]], int(s[5:7]))


def parse_utc(s: str) -> int:
    return int(datetime.strptime(s[:16], "%Y-%m-%d %H:%M").replace(tzinfo=timezone.utc).timestamp())


def load_nbs(path):
    """target day D -> sorted list of (run_ts, mu, sigma) for TXN at (D+1) 00Z."""
    with gzip.open(path, "rt") as fh:
        return parse_nbs(csv.DictReader(fh))


def parse_nbs(rows):
    out = defaultdict(list)
    if True:
        for r in rows:
            if not r.get("txn") or not r.get("xnd") or not r["ftime"].endswith("00:00:00") or r["ftime"][11:13] != "00":
                continue
            try:
                mu, sd = float(r["txn"]), float(r["xnd"])
            except ValueError:
                continue
            d = (datetime.strptime(r["ftime"][:10], "%Y-%m-%d").date() - timedelta(days=1))
            out[d].append((parse_utc(r["runtime"]), mu, max(sd, 0.5)))
    for d in out:
        out[d].sort()
    return out


def load_asos(path):
    ts, tf = [], []
    with gzip.open(path, "rt") as fh:
        for r in csv.DictReader(fh):
            if r.get("tmpf") in (None, "", "M"):
                continue
            try:
                ts.append(parse_utc(r["valid"]))
                tf.append(float(r["tmpf"]))
            except ValueError:
                continue
    o = np.argsort(ts)
    return np.array(ts)[o], np.array(tf)[o]


def latest(runs, t, lag=5400):
    best = None
    for rt, mu, sd in runs:
        if rt + lag <= t:
            best = (rt, mu, sd)
        else:
            break
    return best


def phi(x):
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def p_yes(m, mu, sd, floor_obs=None):
    """P(yes) for market m under T ~ N(mu, sd), optionally truncated at T >= floor_obs."""
    st, fl, cp = m["strike_type"], m["floor"], m["cap"]
    if st == "between":
        lo, hi = fl - 0.5, cp + 0.5
    elif st == "greater":
        lo, hi = fl + 0.5, math.inf
    elif st == "less":
        lo, hi = -math.inf, cp - 0.5
    else:
        return None
    cdf = lambda x: 0.0 if x == -math.inf else (1.0 if x == math.inf else phi((x - mu) / sd))
    if floor_obs is None:
        return cdf(hi) - cdf(lo)
    L = floor_obs - 0.5
    den = 1 - cdf(L)
    if den < 1e-9:
        return 1.0 if hi > L and (lo <= L) else 0.0
    return max(0.0, cdf(hi) - cdf(max(lo, L))) / den


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="data/weather")
    ap.add_argument("--out", default="reports/weather_study.json")
    ap.add_argument("--series", default=",".join(CITIES))
    a = ap.parse_args(argv)
    report = {"calibration": {}, "rules": {}}
    trades = []                                        # (edge, period, lead, city, pnl, side)
    rows_all = []
    for series, (stn, lat, lon, tz) in CITIES.items():
        if series not in a.series.split(","):
            continue
        mp = Path(a.data) / f"{series}.jsonl.gz"
        nb = Path(a.data) / "wx" / f"{stn}_NBS.csv.gz"
        ap_ = Path(a.data) / "wx" / f"{stn}_asos.csv.gz"
        if not (mp.exists() and nb.exists() and ap_.exists()):
            continue
        nbs = load_nbs(nb)
        ats, atf = load_asos(ap_)
        ms = []
        try:                                          # a city still downloading: use what is complete
            with gzip.open(mp, "rt") as fh:
                for l in fh:
                    if l.strip():
                        ms.append(json.loads(l))
        except (EOFError, OSError, ValueError):
            pass
        off = STD_OFFSET[tz] * 3600
        # calibration: one residual per day, from the last run >= 18 h before the day starts
        highs = {}
        for m in ms:
            if m.get("expiration_value") is not None:
                highs[ev_date(m["event"])] = m["expiration_value"]
        res, sig = [], []
        for d, T in highs.items():
            if d >= CAL_END or d not in nbs:
                continue
            day0 = int(datetime(d.year, d.month, d.day, tzinfo=timezone.utc).timestamp()) - off
            r = latest(nbs[d], day0 - 6 * 3600)
            if r is None:
                continue
            res.append(T - r[1])
            sig.append(r[2])
        if len(res) < 30:
            continue
        res, sig = np.array(res), np.array(sig)
        bias = float(res.mean())
        k = float(np.std((res - bias) / sig))
        report["calibration"][series] = dict(days=len(res), bias_f=round(bias, 2), sigma_scale=round(k, 2),
                                             mean_abs_err_f=round(float(np.mean(np.abs(np.array(res) - bias))), 2))
        for m in ms:
            d = ev_date(m["event"])
            if d not in nbs or not m["candles"]:
                continue
            day0 = int(datetime(d.year, d.month, d.day, tzinfo=timezone.utc).timestamp()) - off
            period = "calibration" if d < CAL_END else ("validation" if d < VAL_END else "holdout")
            won_yes = m["result"] == "yes"
            done = {e: False for e in EDGES}
            for t, yb, ya, _, _ in m["candles"]:
                if yb is None or ya is None or t >= m["close_ts"] or ya < yb:
                    continue
                r = latest(nbs[d], t)
                if r is None:
                    continue
                mu, sd = r[1] + bias, r[2] * k
                fl = None
                if t > day0:
                    i0, i1 = np.searchsorted(ats, day0), np.searchsorted(ats, t, side="right")
                    if i1 > i0:
                        fl = round(float(atf[i0:i1].max())) - 1
                p = p_yes(m, mu, sd, fl)
                if p is None:
                    continue
                lead = (m["close_ts"] - t) / 3600
                lb = ">24h" if lead > 24 else ("6-24h" if lead > 6 else "<6h")
                rows_all.append((period, p, (yb + ya) / 2, 1.0 if won_yes else 0.0))
                for e in EDGES:
                    if done[e]:
                        continue
                    for side, prob, ask in (("yes", p, ya), ("no", 1 - p, round(1 - yb, 4))):
                        if not (0.03 <= ask <= 0.97) or prob - ask < e:
                            continue
                        buy = min(ask + 0.01, 0.99)
                        win = won_yes if side == "yes" else not won_yes
                        pnl = (1.0 if win else 0.0) - buy - taker_fee(buy, 10)
                        trades.append((e, period, lb, series, pnl, side, fl is not None))
                        done[e] = True
                        break
    # model vs market calibration
    for per in ("calibration", "validation", "holdout"):
        rr = [x for x in rows_all if x[0] == per]
        if rr:
            p, mid, y = (np.array([x[i] for x in rr]) for i in (1, 2, 3))
            report.setdefault("brier", {})[per] = dict(n=len(rr), model=round(float(np.mean((p - y) ** 2)), 4),
                                                       market=round(float(np.mean((mid - y) ** 2)), 4))
    for e in EDGES:
        for per in ("calibration", "validation", "holdout"):
            for lb in (None, ">24h", "6-24h", "<6h"):
                v = np.array([t[4] for t in trades if t[0] == e and t[1] == per and (lb is None or t[2] == lb)])
                if len(v) == 0:
                    continue
                tt = float(v.mean() / (v.std(ddof=1) / math.sqrt(len(v)))) if len(v) > 2 and v.std() > 0 else 0.0
                report["rules"][f"{int(e * 100)}c|{per}|{lb or 'all'}"] = dict(
                    trades=len(v), net_usd_10=round(float(v.sum()) * 10, 2), per_contract_c=round(float(v.mean()) * 100, 2),
                    t=round(tt, 2), win=round(float((v > 0).mean()), 3))
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(report, indent=1))
    print(json.dumps(report["calibration"], indent=0))
    print(json.dumps(report.get("brier"), indent=0))
    for k_, v in report["rules"].items():
        print(k_, v)


if __name__ == "__main__":
    main()
