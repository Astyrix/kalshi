"""Are NEW Kalshi temperature series mispriced in their first 90 days?

Declared 2026-12-08 (committed 06:59 UTC, 5061d56), before any price of these series was downloaded or looked
at (except as noted). Seen before declaring: kbot.rain_day (KXRAIN, launched Jul 2026: +9.8c
and +7.8c a contract in its first two months at real asks, negative from October), the
Polymarket weather tests (their early profits came from untradeable prices), each series'
first market date and median volume, and the strike/rules format of a few markets.

Universe
* Kalshi daily temperature series launched inside the data window and never priced by an
  earlier test here: every KXLOWT* series about one US station ("(CLIxxx)" in the rules;
  KXLOWTPERIOD and foreign stations left out), plus KXHIGHT* series whose first market
  opened on or after 2026-08-01. The 11 KXHIGH* cities of kbot.weather_data and the 9 of
  kbot.weather_xtest are left out (their prices were studied). KXHIGHTEWR and KXHIGHTSAN
  were downloaded by weather_xtest but never analysed; they are fetched again here.
* first_D(series) = the date of its first market (live + historical listing).
  Markets of days D with D - first_D < 180 only; phase "first90" (< 90 days) or "later"
  (90-179 days). Settled yes/no markets, strike_type greater / less / between.
* Station: CLIxxx -> Kxxx. Outcome mapping: greater X -> y > X; less X -> y < X;
  between lo-hi -> lo <= y <= hi (integers, degrees F).

Snapshots: S1 = D-1 16:00 UTC, S2 = D 03:00 UTC (before day D starts locally in every US
zone); quote = hourly candle ending at the snapshot (YES bid, YES ask at its close), no
fill-forward; needs open_time + 1 h <= t < close_time; skipped if bid < 1c and ask > 99c.

Model (past only, no price used): y(D) = the NWS daily climate report's maximum (KXHIGHT)
or minimum (KXLOWT) at the station (IEM cli.py). Forecast x = NBS TXN of the latest run with
runtime <= t - 3 h: ftime 00Z D+1 for a maximum, 12Z D for a minimum. Errors e = y(D') -
x(D') over D' = D-121 .. D-2 at the same slot (at least 60); y ~ Normal(x + mean(e), sd(e))
(sd at least 0.5); P(bracket) with +-0.5 continuity.

Rule (one trade per market, first trigger S1 then S2, held to settlement): buy YES when
p - entry(ask) - fee >= M, else NO when (1 - p) - entry(1 - bid) - fee >= M; entry() and
fee_n() from kbot.weather_mass (ask + 1c, at most 99c; taker fee at 10 contracts). M = 5c.

Verdict (the test): trades in phase first90. PASS only if at least 100 trades in at least 30
day clusters, mean > 0, t >= 2 over day sums, and both halves (days in date order) > 0.
Context: phase later; M = 3c / 10c; by series kind (high/low), launch wave, side, slot;
Brier of model vs Kalshi mid per phase.
Validity: share of markets whose result matches the CLI y through the strike mapping; under
97% -> INVALID.

Download note: fetch part 0 was stopped by the 2-hour background limit at 09:01 UTC with a
truncated gzip tail. Its 12,447 readable markets were rewritten to a clean file and the
fetch resumed for the 842 left (09:04-09:11 UTC). Checked before the run: 26,578 unique
tickers in the candle files, no duplicates. No price was looked at before the run.

RESULT (first and only run, 2026-12-08 09:14 UTC): FAIL. Valid (CLI agreement 99.97% of
26,562 markets); 28 series, 24 stations, 48,134 snapshots with a model.
* Test, first90 at M = 5c: 6,172 trades, 261 day clusters, -5.90c a contract, t = -10.47,
  halves -118 / -246 (sum of per-contract nets). Win rate 34%.
* Later (days 90-179): 5,544 trades, -6.45c, t = -11.78.
* M = 3c / 10c in first90: -5.79c / -5.43c. Every kind, wave, side and slot loses in both
  phases (lows -5.6c, highs -7.5c; Dec 2025 wave -3.4c, Apr 2026 -5.7c, Aug 2026 -8.6c;
  YES -4.7c, NO -7.1c). By series, 24 of 28 lose in first90; four are >= 0 (LAX +0.1c,
  PHX +4.4c, DEN +6.4c, AUS +7.5c), as expected by chance across 28.
* Brier, Kalshi mid vs model: first90 0.122 vs 0.132 (the mid's lead, t = 1.34 over day
  clusters); later 0.109 vs 0.129 (t = 18.2). The market is a bit less sharp in a
  series' first 90 days, but still better than the NWS NBS forecast with a past-error
  correction. Newly listed Kalshi temperature series are not mispriced against this
  forecast; KXRAIN's early edge (kbot.rain_day) did not carry over to temperature.

  python -m kbot.kalshi_newwx list
  python -m kbot.kalshi_newwx wx
  python -m kbot.kalshi_newwx fetch --part 0/2   # and --part 1/2
  python -m kbot.kalshi_newwx run                # writes reports/kalshi_newwx.json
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
from .crypto_touch import ARCHIVE_TS, _page, block, get_once, ts, tstat, verdict
from .poly_temp import p_bracket
from .weather_data import CITIES as ORIG
from .weather_data import f
from .weather_mass import entry, fee_n
from .weather_xtest import NEW_CITIES as XTEST

DATA = Path("data/kalshi_newwx")
WX = DATA / "wx"
OUT = Path("reports/kalshi_newwx.json")
H, D = 3600, 86400
SLOTS = {"S1": (-1, 16), "S2": (0, 3)}
RUN_LAG = 3 * H
LOOK, MIN_ERR = 121, 60
M_TEST = 0.05
HIGH_SINCE = date(2026, 8, 1)
IEM = "https://mesonet.agron.iastate.edu"
MON = {m: i + 1 for i, m in enumerate("JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split())}


def log(s):
    print(f"{datetime.now(timezone.utc).isoformat(timespec='seconds')} {s}", flush=True)


def at(d, off, hour):
    return int(datetime(d.year, d.month, d.day, tzinfo=timezone.utc).timestamp()) + off * D + hour * H


def day_of(event):
    m = re.search(r"-(\d\d)([A-Z]{3})(\d\d)$", event)
    if not m or m.group(2) not in MON:
        return None
    return date(2000 + int(m.group(1)), MON[m.group(2)], int(m.group(3)))


def station_of(rules):
    m = re.search(r"\(CLI([A-Z]{3})\)", rules or "")
    return "K" + m.group(1) if m else None


# ---------------------------------------------------------------- listing
def list_markets():
    DATA.mkdir(parents=True, exist_ok=True)
    cl = Slow(0.15)
    allser = cl.get("series", {}).get("series") or []
    skip = set(ORIG) | (set(XTEST) - {"KXHIGHTEWR", "KXHIGHTSAN"})   # the 9 analysed xtest cities; EWR, SAN never were
    cands = [s["ticker"] for s in allser if re.match(r"^KX(LOWT|HIGHT)[A-Z]+$", s["ticker"])
             and s["ticker"] != "KXLOWTPERIOD" and s["ticker"] not in skip]
    rows, info = [], {}
    for s in sorted(cands):
        got = {}
        for path, prm in (("historical/markets", {"series_ticker": s}), ("markets", {"series_ticker": s, "status": "settled"})):
            for m in _page(cl, path, prm):
                got.setdefault(m["ticker"], m)
        if not got:
            continue
        ms = list(got.values())
        first = min(day_of(m["event_ticker"]) or date(2100, 1, 1) for m in ms)
        kind = "low" if s.startswith("KXLOWT") else "high"
        st = station_of(ms[0].get("rules_primary"))
        if kind == "high" and first < HIGH_SINCE:
            info[s] = dict(skipped="high series launched before 2026-08-01", first=str(first))
            continue
        if not st:
            info[s] = dict(skipped="no US CLI station", first=str(first))
            continue
        keep = 0
        for m in ms:
            d = day_of(m["event_ticker"])
            if not d or m.get("result") not in ("yes", "no") or (d - first).days >= 180:
                continue
            stt = m.get("strike_type")
            if stt == "greater":
                lo, hi = int(round(f(m.get("floor_strike")))) + 1, 999
            elif stt == "less":
                lo, hi = -999, int(round(f(m.get("cap_strike")))) - 1
            elif stt == "between":
                lo, hi = int(round(f(m.get("floor_strike")))), int(round(f(m.get("cap_strike"))))
            else:
                continue
            st_m = station_of(m.get("rules_primary")) or st
            rows.append(dict(ticker=m["ticker"], series=s, kind=kind, station=st_m, day=d.isoformat(), first=first.isoformat(),
                             age=(d - first).days, lo=lo, hi=hi, open_ts=ts(m["open_time"]), close_ts=ts(m["close_time"]),
                             result=m["result"]))
            keep += 1
        info[s] = dict(kind=kind, station=st, first=str(first), listed=len(ms), kept=keep)
        log(f"  {s}: {info[s]}")
    with gzip.open(DATA / "markets.jsonl.gz", "wt") as fh:
        for r in rows:
            fh.write(json.dumps(r) + "\n")
    (DATA / "series.json").write_text(json.dumps(info, indent=1))
    log(f"{len(rows)} markets in {sum(1 for v in info.values() if 'kept' in v)} series")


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
def iem(s, url, params):
    for k in range(12):
        try:
            r = s.get(url, params=params, timeout=300)
            if r.status_code == 200 and "Too many requests" not in r.text[:200]:
                time.sleep(3.0)
                return r.text
        except requests.RequestException:
            pass
        time.sleep(10 * (k + 1))
    raise RuntimeError(f"IEM failed {url} {params}")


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
    span = defaultdict(list)
    for m in markets():
        span[m["station"]].append(date.fromisoformat(m["day"]))
    for st, days in sorted(span.items()):
        a, b = min(days) - timedelta(days=LOOK + 4), max(days) + timedelta(days=2)
        p = WX / f"{st}_NBS.csv.gz"
        if not p.exists():
            rows = []
            for m0, m1 in months(a, b):
                txt = iem(s, f"{IEM}/cgi-bin/request/mos.py", {"station": st, "model": "NBS", "sts": f"{m0}T00:00Z",
                                                               "ets": f"{m1}T00:00Z", "format": "csv"})
                rows += [{k: x.get(k, "") for k in ("runtime", "ftime", "txn")} for x in csv.DictReader(io.StringIO(txt)) if x.get("txn")]
            with gzip.open(p, "wt", newline="") as fh:
                w = csv.DictWriter(fh, fieldnames=["runtime", "ftime", "txn"])
                w.writeheader()
                w.writerows(rows)
            log(f"  {st} NBS {len(rows)} ({a} - {b})")
        p = WX / f"{st}_CLI.json"
        if not p.exists():
            out = {}
            for y in range(a.year, b.year + 1):
                for r in json.loads(iem(s, f"{IEM}/json/cli.py", {"station": st, "year": y})).get("results") or []:
                    out[r["valid"]] = [r.get("high"), r.get("low")]
            p.write_text(json.dumps(out))
            log(f"  {st} CLI {len(out)} days")


class Station:
    def __init__(self, st):
        self.txn = defaultdict(dict)
        with gzip.open(WX / f"{st}_NBS.csv.gz", "rt") as fh:
            for r in csv.DictReader(fh):
                v = f(r["txn"])
                if v is not None:
                    self.txn[ts(r["runtime"].replace(" ", "T") + "Z")][ts(r["ftime"].replace(" ", "T") + "Z")] = v
        self.rts = np.array(sorted(self.txn))
        cli = json.loads((WX / f"{st}_CLI.json").read_text())
        self.y = {"high": {}, "low": {}}
        for k, (hi, lo) in cli.items():
            d = date.fromisoformat(k)
            for kind, v in (("high", hi), ("low", lo)):
                v = f(v)
                if v is not None:
                    self.y[kind][d] = int(round(v))

    def fc(self, kind, d, t):
        i = int(np.searchsorted(self.rts, t - RUN_LAG, side="right")) - 1
        if i < 0 or t - int(self.rts[i]) > 2 * D:
            return None
        return self.txn[int(self.rts[i])].get(at(d, 1, 0) if kind == "high" else at(d, 0, 12))

    def model(self, kind, d, slot):
        off, hr = SLOTS[slot]
        x = self.fc(kind, d, at(d, off, hr))
        if x is None:
            return None
        es = []
        for k in range(2, LOOK + 1):
            dd = d - timedelta(days=k)
            y = self.y[kind].get(dd)
            xx = self.fc(kind, dd, at(dd, off, hr)) if y is not None else None
            if xx is not None:
                es.append(y - xx)
        if len(es) < MIN_ERR:
            return None
        return x + float(np.mean(es)), max(float(np.std(es, ddof=1)), 0.5)


# ---------------------------------------------------------------- candles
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
    log(f"part {part}/{parts}: {len(ms)} markets with snapshots, {len(todo)} to fetch")
    cl = Slow(0.25)
    t0 = time.time()
    with gzip.open(DATA / f"candles_{part}.jsonl.gz", "at") as fh:
        for i, m in enumerate(todo):
            sn = [t for _, t in snapshots(m)]
            a, b = sn[0] - 2 * H, sn[-1] + H
            rows = []
            paths = [f"series/{m['series']}/markets/{m['ticker']}/candlesticks", f"historical/markets/{m['ticker']}/candlesticks"]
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
            if i % 1000 == 0:
                fh.flush()
                log(f"  part {part}: {i}/{len(todo)} ({time.time() - t0:.0f}s)")
    log(f"part {part} done ({time.time() - t0:.0f}s)")


# ---------------------------------------------------------------- run
def run():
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
    sts = {st: Station(st) for st in sorted({m["station"] for m in ms.values()})
           if (WX / f"{st}_NBS.csv.gz").exists() and (WX / f"{st}_CLI.json").exists()}
    trades = {M: [] for M in (0.03, 0.05, 0.10)}
    brier, agree, n_snap, cache = [], [], 0, {}
    for m in sorted(ms.values(), key=lambda x: x["ticker"]):
        if m["station"] not in sts or "q" not in m:
            continue
        S, d, kind = sts[m["station"]], date.fromisoformat(m["day"]), m["kind"]
        won = m["result"] == "yes"
        y = S.y[kind].get(d)
        if y is not None:
            agree.append(int((m["lo"] <= y <= m["hi"]) == won))
        phase = "first90" if m["age"] < 90 else "later"
        wave = m["first"][:7]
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
            key = (m["station"], kind, m["day"], slot)
            if key not in cache:
                cache[key] = S.model(kind, d, slot)
            mod = cache[key]
            if mod is None:
                continue
            p = p_bracket(mod[0], mod[1], m["lo"], m["hi"])
            n_snap += 1
            if yb is not None and ya is not None and ya >= yb:
                brier.append((phase, m["day"], (p - won) ** 2, ((yb + ya) / 2 - won) ** 2))
            for M in trades:
                if taken[M]:
                    continue
                tr = None
                if ya is not None:
                    e = entry(ya)
                    if e == e and p - e - fee_n(e) >= M:
                        tr = ("yes", (1.0 if won else 0.0) - e - fee_n(e), won)
                if tr is None and yb is not None:
                    e = entry(round(1 - yb, 4))
                    if e == e and (1 - p) - e - fee_n(e) >= M:
                        tr = ("no", (0.0 if won else 1.0) - e - fee_n(e), not won)
                if tr:
                    taken[M] = True
                    trades[M].append(dict(series=m["series"], kind=kind, wave=wave, phase=phase, side=tr[0], pnl=tr[1],
                                          won=tr[2], cluster=m["day"], slot=slot, p=round(p, 4)))
    T = [t for t in trades[M_TEST] if t["phase"] == "first90"]
    ag = float(np.mean(agree)) if agree else math.nan
    res = dict(declared="2026-12-08", markets=len(ms), stations=sorted(sts), snapshots_with_model=n_snap,
               agreement=round(ag, 4), agreement_n=len(agree), test_first90=block(T))
    res["pass"] = verdict(res["test_first90"])
    res["valid"] = bool(ag >= 0.97)
    res["verdict"] = "INVALID" if not res["valid"] else ("PASS" if res["pass"] else "FAIL")
    res["later"] = block([t for t in trades[M_TEST] if t["phase"] == "later"])
    res["context_M_first90"] = {str(M): block([t for t in v if t["phase"] == "first90"]) for M, v in trades.items()}
    for key in ("kind", "wave", "side", "slot", "series"):
        for ph in ("first90", "later"):
            g = defaultdict(list)
            for t in trades[M_TEST]:
                if t["phase"] == ph:
                    g[t[key]].append(t)
            res[f"{ph}_by_{key}"] = {k: block(v) for k, v in sorted(g.items())}
    for ph in ("first90", "later"):
        b = [x for x in brier if x[0] == ph]
        if b:
            byc = defaultdict(list)
            for _, c, bm, bk in b:
                byc[c].append(bk - bm)
            gains = [float(np.mean(v)) for _, v in sorted(byc.items())]
            res[f"brier_{ph}"] = {"snapshots": len(b), "model": round(float(np.mean([x[2] for x in b])), 4),
                                  "kalshi_mid": round(float(np.mean([x[3] for x in b])), 4),
                                  "cluster_gain_t": round(tstat(gains), 2), "clusters": len(gains)}
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(res, indent=1, default=str))
    for k, v in res.items():
        if "series" in k:
            continue
        print(k, json.dumps(v, default=str))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["list", "wx", "fetch", "run"])
    ap.add_argument("--part", default="0/1")
    a = ap.parse_args()
    {"list": list_markets, "wx": fetch_wx, "run": run}.get(a.cmd, lambda: None)()
    if a.cmd == "fetch":
        k, n = (int(v) for v in a.part.split("/"))
        fetch(k, n)


if __name__ == "__main__":
    main()
