"""Daily rain markets: Kalshi's "Will it rain in <city> on <date>?" against the NWS forecast.

Declared 2026-12-08 (~05:00 UTC), before any Kalshi price of this test or any forecast
was downloaded. Seen before declaring: the listing of the series KXRAIN (live: 2,346
settled markets in 68 daily events, Oct 1 - Dec 7 2026, results 608 yes / 1,733 no /
5 scalar, median volume ~10.6k contracts; archive: 1,784 markets in 79 events, Jul 16 -
Oct 7 2026), the rules text (settlement station per city), the open/close times of a
few markets, and whether IEM serves NBS guidance and CLI reports for a few stations.

Why: Kalshi's daily-high temperature markets were priced close to the NWS forecast
(kbot.weather_study: tiny edges). Rain on a day is a different question: a yes/no on
"any measurable rain", which casual traders may price from the sky or from a phone app's
"30%". Whether these markets lean one way against NWS's calibrated probability of
precipitation has not been tested here.

Universe
* Every settled yes/no market of series KXRAIN (live and historical endpoints); "scalar"
  results are dropped and counted. Day D = the date in the event ticker (KXRAIN-26DEC06).
* Station: from the rules text "total precipitation at <X> in ...": CLIxxx -> Kxxx, a K
  identifier as is; CLIDJT (West Palm Beach after the airport's rename) -> NBS from KPBI
  or KDJT, CLI from KDJT or KPBI (whichever IEM serves for that date).

Snapshots (fixed clock times, both before day D starts in every US time zone, so no
part of the day's weather is known and no market can have closed on its outcome):
  S1 = D-1 16:00 UTC, S2 = D 03:00 UTC.
Kalshi quote: the hourly candle ending at the snapshot (YES bid and YES ask at its close),
no fill-forward; needs open_time + 1 h <= t < close_time; skipped when bid < 1c and
ask > 99c.

Forecast: NWS National Blend of Models text guidance (NBS) from Iowa State's IEM archive,
the latest run with runtime <= t - 3 h (S1: the 13Z run of D-1; S2: the 19Z run of D-1).
Features from that run: the 6-hour PoP (p06) and QPF (q06) of the four 6-h periods
ending at 12Z D, 18Z D, 00Z D+1 and 06Z D+1 (their midpoints fall inside day D in local
standard time for ET, CT, MT and PT):
  pc = 1 - prod(1 - p06/100), pm = max(p06)/100, qs = sum(q06).
No model for a snapshot if any of the four p06 is missing.

Model: logistic regression y ~ 1 + logit(pc) + logit(pm) + log1p(qs) (p clipped to
0.005-0.995), one fit per snapshot slot, pooled over all stations of the universe, fit
ONLY on days D from 2025-07-01 to 2026-07-15 (before the first KXRAIN day; see Corrections) with
y = CLI daily precipitation > 0 (trace "T" = 0, missing = skipped). The test period
(Jul 16 - Dec 7 2026) is never used to fit anything.

Rule (one trade per market, its first trigger in time S1 then S2, held to settlement)
* buy YES when p - entry(ask) - fee >= M; else buy NO when (1 - p) - entry(1 - bid) - fee >= M.
  entry() and fee_n() are kbot.weather_mass's: the ask + 1c (at most 99c), Kalshi taker fee
  at 10 contracts (KXRAIN: quadratic, multiplier 1).
* M = 5c is the test; 3c and 10c are printed for context only.

Verdict (M = 5c): PASS only if at least 100 trades in at least 30 clusters, mean profit per
contract > 0, t >= 2 over cluster sums, and both halves (clusters in date order) > 0.
Cluster = day D (all cities of a day share weather systems and one event).
Validity check, declared: on test-period markets with a CLI report, the share where
"CLI precip > 0" equals Kalshi's result. If it is under 95%, the model's target is not
what the markets settle on and the verdict is reported as INVALID, whatever the P&L.
Descriptive only: by snapshot, side, city, model-p bucket, month; Brier of the model vs
the Kalshi mid (pooled and per-cluster gain with t); fit coefficients and training
Brier; no-model baselines (always NO at S1, always YES at S1).

Corrections (2026-12-08 04:12 UTC, after the listing, before any price, forecast or CLI
report was downloaded): the declaration was committed at 04:10 UTC (1138389), not ~05:00.
The listing's first KXRAIN day is Jul 15 2026, not Jul 16, so the fit window now ends
Jul 14 2026 and no test day is in it. Listing: 3,925 markets, 3,920 yes/no, 40 stations,
days Jul 15 - Dec 6 2026; 3,895 have at least one snapshot.

Result (2026-12-08 ~05:05 UTC, first and only run): FAIL. 3,920 markets listed, 3,895 used
(40 stations, none missing), 7,003 snapshots with a model price. Validity check passes:
CLI "precip > 0" matches Kalshi's result in 3,893 of 3,893 markets (trace counts as no).
Fit (14,721 station-days, Jul 2025 - Jul 14 2026, rain on 26.3%): Brier 0.084 (S1) and
0.079 (S2). M = 5c: 1,206 trades in 138 day clusters, +1.3c a contract, t 1.02 (needs 2),
halves +34.7 / -19.0. M = 3c +1.2c (t 1.01), M = 10c +2.8c (t 1.61); both lose in the
second half. The edge was there when the series was new and is gone now: by month
Jul +9.8c, Aug +7.8c, Sep +0.4c, Oct -3.5c, Nov -4.1c, Dec +0.5c. Kalshi's mid is better
calibrated than the model (Brier 0.0767 vs 0.0793; per day the model is better on 69 of
139, gain t 0.09). No-model baselines lose: always NO at S1 -2.5c (t -3.86), always YES
-4.9c. No forward test.

  python -m kbot.rain_day list              # KXRAIN settled markets -> data/rain_day/markets.jsonl.gz
  python -m kbot.rain_day wx                # IEM NBS guidance + CLI daily reports per station
  python -m kbot.rain_day fetch --part 0/2  # Kalshi hourly candles (and --part 1/2, own files)
  python -m kbot.rain_day run               # writes reports/rain_day.json
"""
from __future__ import annotations

import argparse
import csv
import gzip
import io
import json
import math
import re
import time
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import requests

from .all_mass import Slow
from .crypto_touch import ARCHIVE_TS, _page, block, get_once, ts, verdict
from .weather_data import f
from .weather_mass import entry, fee_n

DATA = Path("data/rain_day")
WX = DATA / "wx"
OUT = Path("reports/rain_day.json")
SERIES = "KXRAIN"
H = 3600
D = 86400
FIT_START, FIT_END = date(2025, 7, 1), date(2026, 7, 14)
WX_END = date(2026, 12, 8)
M_TEST = 0.05
SLOTS = {"S1": (-1, 16), "S2": (0, 3)}       # (day offset from D, UTC hour)
RUN_LAG = 3 * H
PERIOD_ENDS = [(0, 12), (0, 18), (1, 0), (1, 6)]  # (day offset from D, UTC hour) of the 6-h periods
IEM = "https://mesonet.agron.iastate.edu"
MON = {m: i + 1 for i, m in enumerate("JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split())}
ALIASES = {"KDJT": ["KDJT", "KPBI"]}        # West Palm Beach: try both identifiers


def log(s):
    print(f"{datetime.now(timezone.utc).isoformat(timespec='seconds')} {s}", flush=True)


def station_of(rules):
    m = re.search(r"precipitation at (\S+?)\s+in\b", rules or "")
    if not m:
        return None
    x = m.group(1).upper()
    if x.startswith("CLI") and len(x) == 6:
        return "K" + x[3:]
    if re.fullmatch(r"K[A-Z]{3}", x):
        return x
    return None


def day_of(event):
    m = re.search(r"-(\d\d)([A-Z]{3})(\d\d)$", event)
    if not m or m.group(2) not in MON:
        return None
    return date(2000 + int(m.group(1)), MON[m.group(2)], int(m.group(3)))


def at(d, off, hour):
    return int(datetime(d.year, d.month, d.day, tzinfo=timezone.utc).timestamp()) + off * D + hour * H


# ---------------------------------------------------------------- listing
def list_markets():
    DATA.mkdir(parents=True, exist_ok=True)
    cl = Slow(0.2)
    got = {}
    for path, prm in (("markets", {"series_ticker": SERIES, "status": "settled"}), ("historical/markets", {"series_ticker": SERIES})):
        for m in _page(cl, path, prm):
            got.setdefault(m["ticker"], m)
    rows, n = [], defaultdict(int)
    for m in got.values():
        if m.get("result") not in ("yes", "no"):
            n["not_yes_no"] += 1
            continue
        st, d = station_of(m.get("rules_primary")), day_of(m["event_ticker"])
        if not st or not d:
            n["no_station_or_day"] += 1
            continue
        rows.append(dict(ticker=m["ticker"], event=m["event_ticker"], station=st, day=d.isoformat(),
                         open_ts=ts(m["open_time"]), close_ts=ts(m["close_time"]), result=m["result"]))
    with gzip.open(DATA / "markets.jsonl.gz", "wt") as fh:
        for r in sorted(rows, key=lambda r: r["ticker"]):
            fh.write(json.dumps(r) + "\n")
    log(f"{len(got)} listed, {len(rows)} kept, dropped {dict(n)}; stations {len({r['station'] for r in rows})}")


def markets():
    with gzip.open(DATA / "markets.jsonl.gz", "rt") as fh:
        return [json.loads(l) for l in fh]


def snapshots(m):
    d = date.fromisoformat(m["day"])
    out = []
    for slot, (off, hr) in SLOTS.items():
        t = at(d, off, hr)
        if m["open_ts"] + H <= t < m["close_ts"]:
            out.append((slot, t))
    return out


# ---------------------------------------------------------------- weather
def iem_get(s, url, params, tries=10):
    for k in range(tries):
        try:
            r = s.get(url, params=params, timeout=300)
            if r.status_code == 200 and "Too many requests" not in r.text[:200]:
                return r.text
        except requests.RequestException:
            pass
        time.sleep(10 * (k + 1))
    raise RuntimeError(f"IEM failed: {url} {params}")


def months(a, b):
    y, m = a.year, a.month
    while date(y, m, 1) <= b:
        n = date(y + (m == 12), m % 12 + 1, 1)
        yield date(y, m, 1), min(n, b)
        y, m = n.year, n.month


def fetch_wx():
    WX.mkdir(parents=True, exist_ok=True)
    s = requests.Session()
    s.headers["User-Agent"] = "kbot-research/0.1"
    stations = sorted({m["station"] for m in markets()})
    log(f"{len(stations)} stations")
    for st in stations:
        ids = ALIASES.get(st, [st])
        path = WX / f"{st}_NBS.csv.gz"
        if not path.exists():
            keep = ("runtime", "ftime", "p06", "q06")
            rows = []
            for m0, m1 in months(FIT_START, WX_END):
                for sid in ids:
                    txt = iem_get(s, f"{IEM}/cgi-bin/request/mos.py",
                                  {"station": sid, "model": "NBS", "sts": f"{m0}T00:00Z", "ets": f"{m1}T00:00Z", "format": "csv"})
                    time.sleep(3.0)
                    got = [{k: r.get(k, "") for k in keep} for r in csv.DictReader(io.StringIO(txt))]
                    if got:
                        rows += got
                        break
            with gzip.open(path, "wt", newline="") as fh:
                w = csv.DictWriter(fh, fieldnames=list(keep))
                w.writeheader()
                w.writerows(rows)
            log(f"  {st} NBS: {len(rows)} rows")
        path = WX / f"{st}_CLI.json"
        if not path.exists():
            out = {}
            for sid in ids:
                for y in range(FIT_START.year, WX_END.year + 1):
                    txt = iem_get(s, f"{IEM}/json/cli.py", {"station": sid, "year": y})
                    time.sleep(3.0)
                    for r in json.loads(txt).get("results") or []:
                        out.setdefault(r["valid"], r.get("precip"))
            path.write_text(json.dumps(out))
            log(f"  {st} CLI: {len(out)} days")


class Wx:
    """NBS runs and CLI precipitation of one station."""

    def __init__(self, st):
        self.runs = defaultdict(dict)        # runtime ts -> {ftime ts: (p06, q06)}
        with gzip.open(WX / f"{st}_NBS.csv.gz", "rt") as fh:
            for r in csv.DictReader(fh):
                p = f(r["p06"])
                if p is None:
                    continue
                rt = ts(r["runtime"].replace(" ", "T") + "Z")
                ft = ts(r["ftime"].replace(" ", "T") + "Z")
                self.runs[rt][ft] = (p, f(r["q06"]) or 0.0)
        self.rts = np.array(sorted(self.runs))
        self.cli = json.loads((WX / f"{st}_CLI.json").read_text())

    def y(self, d):
        v = self.cli.get(d.isoformat())
        if v is None or v == "M":
            return None
        if v == "T":
            return 0
        v = f(v)
        return None if v is None else int(v > 0)

    def feats(self, d, t):
        i = int(np.searchsorted(self.rts, t - RUN_LAG, side="right")) - 1
        if i < 0:
            return None
        rt = int(self.rts[i])
        if t - rt > 2 * D:                   # no recent run
            return None
        run = self.runs[rt]
        ps, qs = [], 0.0
        for off, hr in PERIOD_ENDS:
            v = run.get(at(d, off, hr))
            if v is None:
                return None
            ps.append(min(max(v[0] / 100.0, 0.0), 1.0))
            qs += max(v[1], 0.0)
        pc = 1 - float(np.prod([1 - p for p in ps]))
        return pc, max(ps), qs


def lg(p):
    p = min(max(p, 0.005), 0.995)
    return math.log(p / (1 - p))


def xrow(ft):
    pc, pm, qs = ft
    return [1.0, lg(pc), lg(pm), math.log1p(qs)]


def fit_logit(X, y, iters=50):
    X, y = np.asarray(X, float), np.asarray(y, float)
    w = np.zeros(X.shape[1])
    for _ in range(iters):
        p = 1 / (1 + np.exp(-X @ w))
        g = X.T @ (y - p)
        Hm = (X * (p * (1 - p))[:, None]).T @ X + 1e-6 * np.eye(X.shape[1])
        step = np.linalg.solve(Hm, g)
        w += step
        if np.abs(step).max() < 1e-8:
            break
    return w


def prob(w, ft):
    return float(1 / (1 + math.exp(-float(np.dot(w, xrow(ft))))))


# ---------------------------------------------------------------- kalshi candles
def candle_file(part):
    return DATA / f"candles_{part}.jsonl.gz"


def fetch(part, parts):
    ms = [m for m in markets() if snapshots(m)]
    done = set()
    for fp in sorted(DATA.glob("candles_*.jsonl.gz")):
        try:
            with gzip.open(fp, "rt") as fh:
                for l in fh:
                    done.add(json.loads(l)["ticker"])
        except (EOFError, OSError, ValueError):
            pass
    todo = [m for i, m in enumerate(ms) if i % parts == part and m["ticker"] not in done]
    log(f"part {part}/{parts}: {len(ms)} markets with snapshots, {len(done)} saved, {len(todo)} to fetch")
    cl = Slow(0.25)
    t0 = time.time()
    with gzip.open(candle_file(part), "at") as fh:
        for i, m in enumerate(todo):
            sn = [t for _, t in snapshots(m)]
            a, b = sn[0] - 2 * H, sn[-1] + H
            rows = []
            paths = [f"series/{SERIES}/markets/{m['ticker']}/candlesticks", f"historical/markets/{m['ticker']}/candlesticks"]
            if m["close_ts"] < ARCHIVE_TS:
                paths.reverse()
            for path in paths:
                d = get_once(cl, path, {"start_ts": a, "end_ts": b, "period_interval": 60}) or {}
                cs = d.get("candlesticks") or []
                for c in cs:
                    yb, ya = c.get("yes_bid") or {}, c.get("yes_ask") or {}
                    g = lambda o: f(o.get("close_dollars", o.get("close")))
                    rows.append([int(c["end_period_ts"]), g(yb), g(ya)])
                if cs:
                    break
            fh.write(json.dumps(dict(ticker=m["ticker"], candles=rows)) + "\n")
            if i % 500 == 0:
                fh.flush()
                log(f"  part {part}: {i}/{len(todo)} ({time.time() - t0:.0f}s)")
    log(f"part {part} done ({time.time() - t0:.0f}s)")


# ---------------------------------------------------------------- run
def run():
    from .crypto_touch import tstat
    ms = {m["ticker"]: m for m in markets()}
    for fp in sorted(DATA.glob("candles_*.jsonl.gz")):
        with gzip.open(fp, "rt") as fh:
            for l in fh:
                try:
                    c = json.loads(l)
                except ValueError:
                    continue
                if c["ticker"] in ms:
                    ms[c["ticker"]]["q"] = {t: (yb, ya) for t, yb, ya in c["candles"]}
    wx, missing = {}, []
    for st in sorted({m["station"] for m in ms.values()}):
        if (WX / f"{st}_NBS.csv.gz").exists() and (WX / f"{st}_CLI.json").exists():
            wx[st] = Wx(st)
        else:
            missing.append(st)
    # ---- fit on station history before the first KXRAIN day
    fits, train = {}, {}
    for slot, (off, hr) in SLOTS.items():
        X, y = [], []
        for st, w in wx.items():
            d = FIT_START
            while d <= FIT_END:
                yy = w.y(d)
                ft = w.feats(d, at(d, off, hr)) if yy is not None else None
                if ft:
                    X.append(xrow(ft))
                    y.append(yy)
                d += timedelta(days=1)
        wv = fit_logit(X, y)
        p = 1 / (1 + np.exp(-np.asarray(X) @ wv))
        fits[slot] = wv
        train[slot] = {"rows": len(y), "base_rate": round(float(np.mean(y)), 4), "coef": [round(float(v), 4) for v in wv],
                       "brier": round(float(np.mean((p - np.asarray(y)) ** 2)), 4)}
        log(f"fit {slot}: {train[slot]}")
    # ---- test
    use = [m for m in ms.values() if m["station"] in wx and "q" in m]
    agree, trades = [], {M: [] for M in (0.03, 0.05, 0.10)}
    brier, base_no, base_yes, n_snap = [], [], [], 0
    for m in sorted(use, key=lambda x: x["ticker"]):
        d = date.fromisoformat(m["day"])
        w = wx[m["station"]]
        won_yes = m["result"] == "yes"
        yy = w.y(d)
        if yy is not None:
            agree.append(int(yy == won_yes))
        cluster = m["day"]
        taken = {M: False for M in trades}
        for slot, t in snapshots(m):
            q = m["q"].get(t)
            if not q:
                continue
            yb, ya = q
            if yb is None and ya is None:
                continue
            if yb is not None and ya is not None and yb < 0.01 and ya > 0.99:
                continue
            if slot == "S1" and yb is not None and ya is not None:
                e = entry(ya)
                if e == e:
                    base_yes.append(dict(pnl=(1.0 if won_yes else 0.0) - e - fee_n(e), won=won_yes, cluster=cluster))
                e = entry(round(1 - yb, 4))
                if e == e:
                    base_no.append(dict(pnl=(0.0 if won_yes else 1.0) - e - fee_n(e), won=not won_yes, cluster=cluster))
            ft = w.feats(d, t)
            if not ft:
                continue
            p = prob(fits[slot], ft)
            n_snap += 1
            if yb is not None and ya is not None and ya >= yb:
                brier.append((cluster, (p - won_yes) ** 2, ((yb + ya) / 2 - won_yes) ** 2))
            for M in trades:
                if taken[M]:
                    continue
                tr = None
                if ya is not None:
                    e = entry(ya)
                    if e == e and p - e - fee_n(e) >= M:
                        tr = ("yes", e, (1.0 if won_yes else 0.0) - e - fee_n(e), won_yes)
                if tr is None and yb is not None:
                    e = entry(round(1 - yb, 4))
                    if e == e and (1 - p) - e - fee_n(e) >= M:
                        tr = ("no", e, (0.0 if won_yes else 1.0) - e - fee_n(e), not won_yes)
                if tr:
                    taken[M] = True
                    trades[M].append(dict(ticker=m["ticker"], city=m["ticker"].split("-")[-1], station=m["station"], side=tr[0],
                                          price=tr[1], p=round(p, 4), pnl=tr[2], won=tr[3], cluster=cluster, slot=slot,
                                          month=m["day"][:7]))
    T = trades[M_TEST]
    ag = float(np.mean(agree)) if agree else math.nan
    res = dict(declared="2026-12-08", markets_listed=len(ms), markets_used=len(use), stations_missing=missing,
               snapshots_with_model=n_snap, fit=train, cli_vs_kalshi_agreement=round(ag, 4), agreement_n=len(agree),
               test=block(T))
    res["pass"] = verdict(res["test"])
    res["valid"] = bool(ag >= 0.95)
    res["verdict"] = "INVALID" if not res["valid"] else ("PASS" if res["pass"] else "FAIL")
    res["context_M"] = {str(M): block(v) for M, v in trades.items()}
    for key in ("slot", "side", "city", "month"):
        g = defaultdict(list)
        for t in T:
            g[t[key]].append(t)
        res[f"by_{key}"] = {k: block(v) for k, v in sorted(g.items())}
    g = defaultdict(list)
    for t in T:
        g[min(int(t["p"] * 10), 9) / 10].append(t)
    res["by_model_p"] = {str(k): block(v) for k, v in sorted(g.items())}
    if brier:
        b = np.array([(x[1], x[2]) for x in brier])
        byc = defaultdict(list)
        for c, bm, bk in brier:
            byc[c].append(bk - bm)
        gains = [float(np.mean(v)) for _, v in sorted(byc.items())]
        res["brier"] = {"snapshots": len(b), "model": round(float(b[:, 0].mean()), 4), "kalshi_mid": round(float(b[:, 1].mean()), 4),
                        "cluster_gain_mean": round(float(np.mean(gains)), 5), "cluster_gain_t": round(tstat(gains), 2),
                        "clusters_model_better": int(sum(x > 0 for x in gains)), "clusters": len(gains)}
    res["baseline_always_no_S1"] = block(base_no)
    res["baseline_always_yes_S1"] = block(base_yes)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(res, indent=1, default=str))
    print(json.dumps({k: res[k] for k in ("markets_listed", "markets_used", "stations_missing", "snapshots_with_model", "fit",
                                          "cli_vs_kalshi_agreement", "agreement_n", "test", "verdict", "context_M", "brier",
                                          "baseline_always_no_S1", "baseline_always_yes_S1") if k in res}, indent=1))
    for key in ("by_slot", "by_side", "by_month", "by_model_p", "by_city"):
        print(key, json.dumps(res[key]))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["list", "wx", "fetch", "run"])
    ap.add_argument("--part", default="0/1")
    a = ap.parse_args()
    if a.cmd == "list":
        list_markets()
    elif a.cmd == "wx":
        fetch_wx()
    elif a.cmd == "fetch":
        k, n = (int(v) for v in a.part.split("/"))
        fetch(k, n)
    else:
        run()


if __name__ == "__main__":
    main()
