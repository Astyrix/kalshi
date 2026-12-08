"""Earnings-beat bias: are Polymarket's "Will X beat quarterly earnings?" markets underpriced?

Declared 2026-12-08 (time: the git commit that adds this file), before any price or
result of these markets was downloaded or looked at. Seen before: the count of closed
events tagged "earnings" (1,649; 1,631 titled "... beat quarterly earnings?", end dates
Oct 2025 - Dec 2026), and the field names and rules text of one market (Cisco, Feb 2026).

Why: for decades about three quarters of US companies have reported EPS above the
analysts' consensus (companies guide low; analysts drift down into the release). Each
market here resolves YES if the company's non-GAAP EPS is strictly greater than the
Street consensus stated in the rules at market creation, in the next release. If traders
price "beat" near a coin flip, or below the base rate, YES is cheap. Polymarket charges
no fee on these markets (feesEnabled false).

Universe: closed events tagged "earnings" whose title contains "beat quarterly earnings",
with exactly one market, resolved (umaResolutionStatus "resolved", outcome prices [1,0]
or [0,1]), end date Oct 1 2025 - Dec 8 2026.

Entry time T: 20:00 UTC (3 pm New York) on the day before the end date's UTC date; the
end date is the estimated release day (market close 4 pm ET that day), so T precedes a
release before the open or after the close of that day. Price p: the YES token's last
point in CLOB prices-history (fidelity 60) at or before T and within 24 h of it. Skipped:
no such point; p < 0.03 or p > 0.97 (already decided, or released early); closedTime
at or before T.

Rules, one contract per market, held to resolution, cost c = 2c a contract on top of p
(spread and slippage; no fee):
* YES_ALL:  buy YES at p + c.          P&L = y - p - c
* NO_ALL:   buy NO at (1 - p) + c.     P&L = p - y - c
* YES_LE75: YES_ALL only where p <= 0.75 (below the long-run base rate of beats).
Test, per rule: P&L summed per ISO week of the end date; PASS only if at least 20 weeks,
mean per week > 0, t >= 2 over weeks, both halves of the weeks (in time order) > 0, and
Holm over the 3 rules (one-sided normal p of t, family 0.05).
Reported, not tested: calibration (YES rate against mean p) in p bands 3-50, 50-70,
70-80, 80-90, 90-97c; the rules at c = 1c and 3c; entry 24 h earlier (T - 24 h); by
quarter of the end date; markets above vs below the median volume.

RESULT (2026-12-08; declared 20:07 UTC, 65d588c; listed and fetched 20:07-20:23 UTC; run
once 20:24 UTC): FAIL, all three rules. 1,626 markets listed, 1,576 priced at T. The
market already prices the beat bias: mean YES price 71.2% against a YES (beat) rate of
73.4%, about 2c, which the 2c cost takes.
* YES_ALL: +0.18c a contract, 60 weeks, t 0.18, halves -$14.86 / +$17.67.
* NO_ALL: -4.18c, t -3.43.
* YES_LE75 (693 markets): +1.19c, t 0.64, halves -$1.56 / +$9.78.
Calibration (mean price -> beat rate): 3-50c 32.0% -> 35.4%; 50-70c 61.3% -> 65.7%;
70-80c 74.9% -> 73.8%; 80-90c 85.0% -> 85.9%; 90-97c 92.9% -> 96.1%. At 1c cost YES_ALL
+1.18c (t 1.13); at 3c -0.82c. Entry a day earlier: +0.02c. Higher-volume half -1.32c,
lower-volume half +1.68c (t 1.04). By quarter YES_ALL ranges from -4.85c (2026Q1, t -2.79)
to +2.69c (2026Q4). No edge worth trading.

  python -m kbot.poly_earn list      # data/poly_earn/markets.json
  python -m kbot.poly_earn fetch     # data/poly_earn/prices.jsonl.gz (resumable)
  python -m kbot.poly_earn run       # reports/poly_earn.json
"""
from __future__ import annotations

import argparse
import gzip
import json
import math
import re
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .mve_quote import tstat
from .poly_nothing import CLOB, GAMMA, jl, log, pget, ts

DATA = Path("data/poly_earn")
REPORT = Path("reports/poly_earn.json")
END_MIN, END_MAX = "2025-10-01", "2026-12-09"
COST = 0.02


def lst():
    DATA.mkdir(parents=True, exist_ok=True)
    out, off = [], 0
    while True:
        ev = pget(f"{GAMMA}/events", {"tag_slug": "earnings", "closed": "true", "limit": 100, "offset": off})
        if not ev:
            break
        off += len(ev)
        for e in ev:
            if "beat quarterly earnings" not in (e.get("title") or "").lower():
                continue
            ms = e.get("markets") or []
            if len(ms) != 1:
                continue
            m = ms[0]
            end = m.get("endDate") or e.get("endDate") or ""
            if not END_MIN <= end[:10] < END_MAX:
                continue
            pr = jl(m.get("outcomePrices"))
            if m.get("umaResolutionStatus") != "resolved" or pr not in (["1", "0"], ["0", "1"]):
                continue
            tk = re.search(r"\(([A-Z.\-]+)\)", e.get("title") or "")
            out.append(dict(id=m["id"], title=e["title"], ticker=tk.group(1) if tk else None, end=end,
                            closed=m.get("closedTime"), start=m.get("startDate"), yes=jl(m["clobTokenIds"])[0],
                            vol=m.get("volumeNum"), y=1 if pr == ["1", "0"] else 0))
        time.sleep(0.15)
    (DATA / "markets.json").write_text(json.dumps(out))
    log(f"list: {len(out)} markets")


def entry_t(end):
    d = datetime.fromisoformat(end[:10]).replace(tzinfo=timezone.utc) - timedelta(days=1)
    return int(d.timestamp()) + 20 * 3600


def read_prices():
    H = {}
    p = DATA / "prices.jsonl.gz"
    if p.exists():
        try:
            for line in gzip.open(p, "rt"):
                try:
                    x = json.loads(line)
                    H[x["id"]] = x["hist"]
                except ValueError:
                    pass
        except (EOFError, OSError):
            pass
    return H


def fetch():
    M = json.loads((DATA / "markets.json").read_text())
    H = read_prices()
    todo = [m for m in M if m["id"] not in H]
    log(f"fetch: {len(todo)} of {len(M)} to fetch")
    # append mode: a restart keeps earlier lines (gzip members concatenate)
    with gzip.open(DATA / "prices.jsonl.gz", "at") as fh:
        for i, m in enumerate(todo):
            T = entry_t(m["end"])
            h = pget(f"{CLOB}/prices-history", {"market": m["yes"], "startTs": T - 3 * 86400, "endTs": T + 3600, "fidelity": 60})
            fh.write(json.dumps({"id": m["id"], "hist": [[x["t"], x["p"]] for x in (h or {}).get("history") or []]}) + "\n")
            time.sleep(0.12)
            if (i + 1) % 200 == 0:
                fh.flush()
                log(f"fetch {i + 1}/{len(todo)}")
    log("fetch done")


def price_at(hist, T):
    pts = [p for t, p in hist if T - 86400 <= t <= T]
    return float(pts[-1]) if pts else None


def summ(R):
    if not R:
        return dict(n=0)
    by = defaultdict(float)
    for r in R:
        by[r["week"]] += r["pnl"]
    ks = sorted(by)
    v = [by[k] for k in ks]
    h = len(v) // 2
    return dict(n=len(R), pnl=round(sum(v), 2), per_contract_c=round(100 * sum(v) / len(R), 2), weeks=len(v),
                mean_week=round(sum(v) / len(v), 3), t=tstat(v), half1=round(sum(v[:h]), 2), half2=round(sum(v[h:]), 2))


def entries(M, H, shift=0):
    E = []
    for m in M:
        T = entry_t(m["end"]) - shift
        c = ts(m.get("closed"))
        if c is not None and c <= T:
            continue
        p = price_at(H.get(m["id"]) or [], T)
        if p is None or p < 0.03 or p > 0.97:
            continue
        iy, iw, _ = datetime.fromisoformat(m["end"][:10]).isocalendar()
        q = f"{m['end'][:4]}Q{(int(m['end'][5:7]) - 1) // 3 + 1}"
        E.append(dict(id=m["id"], p=p, y=m["y"], week=f"{iy}-W{iw:02d}", q=q, vol=m.get("vol") or 0))
    return E


def rules(E, c):
    return {"YES_ALL": [dict(e, pnl=e["y"] - e["p"] - c) for e in E],
            "NO_ALL": [dict(e, pnl=e["p"] - e["y"] - c) for e in E],
            "YES_LE75": [dict(e, pnl=e["y"] - e["p"] - c) for e in E if e["p"] <= 0.75]}


def run():
    M = json.loads((DATA / "markets.json").read_text())
    H = read_prices()
    E = entries(M, H)
    R = rules(E, COST)
    rep = dict(declared="kbot/poly_earn.py docstring", markets=len(M), priced=len(E), tests={k: summ(v) for k, v in R.items()})
    ps = {k: (0.5 * math.erfc(s["t"] / math.sqrt(2)) if s.get("t") is not None else 1.0) for k, s in rep["tests"].items()}
    alive, verdict = True, {}
    for rank, k in enumerate(sorted(ps, key=ps.get)):
        s = rep["tests"][k]
        holm = alive and ps[k] <= 0.05 / (len(ps) - rank)
        alive = alive and holm
        verdict[k] = "PASS" if (holm and s.get("weeks", 0) >= 20 and s.get("mean_week", 0) > 0 and (s.get("t") or 0) >= 2
                                and s.get("half1", 0) > 0 and s.get("half2", 0) > 0) else "FAIL"
    rep["p_one_sided"] = {k: round(v, 6) for k, v in ps.items()}
    rep["verdict"] = verdict
    cal = {}
    for lo, hi in ((0.03, 0.5), (0.5, 0.7), (0.7, 0.8), (0.8, 0.9), (0.9, 0.971)):
        b = [e for e in E if lo <= e["p"] < hi]
        if b:
            cal[f"{lo:.2f}-{hi:.2f}"] = dict(n=len(b), mean_p=round(sum(e["p"] for e in b) / len(b), 4),
                                            yes_rate=round(sum(e["y"] for e in b) / len(b), 4))
    rep["calibration"] = cal
    rep["all"] = dict(n=len(E), mean_p=round(sum(e["p"] for e in E) / len(E), 4) if E else None,
                      yes_rate=round(sum(e["y"] for e in E) / len(E), 4) if E else None)
    rep["cost_1c"] = {k: summ(v) for k, v in rules(E, 0.01).items()}
    rep["cost_3c"] = {k: summ(v) for k, v in rules(E, 0.03).items()}
    E24 = entries(M, H, shift=86400)
    rep["entry_minus_24h"] = {k: summ(v) for k, v in rules(E24, COST).items()}
    rep["by_quarter"] = {q: {k: summ([r for r in v if r["q"] == q]) for k, v in R.items()} for q in sorted({e["q"] for e in E})}
    vs = sorted(e["vol"] for e in E)
    med = vs[len(vs) // 2] if vs else 0
    rep["volume_high"] = {k: summ([r for r in v if r["vol"] >= med]) for k, v in R.items()}
    rep["volume_low"] = {k: summ([r for r in v if r["vol"] < med]) for k, v in R.items()}
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(rep, indent=1))
    print(json.dumps(rep, indent=1))


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["list", "fetch", "run"])
    a = ap.parse_args(argv)
    {"list": lst, "fetch": fetch, "run": run}[a.cmd]()


if __name__ == "__main__":
    main()
