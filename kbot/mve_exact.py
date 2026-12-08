"""Second stage of kbot.mve_mass: do buyers of 75-100c combos win at the prices they paid?

Declared 2026-12-08 (time: the git commit that adds this file), after mve_mass's first
run (3 cells passed its holdout) and before any trade of this check was downloaded.

Why: mve_mass valued every combo's volume at its LAST price and chose cells by that last
price. A combo that is winning trades up near $1 late in its life, so "last price
75-100c" leans toward winners: lookahead that flatters buyers. Here cells are set by what
a buyer knows at the time of the trade (the combo's sports, kind and leg count, and the
trade's own price), and each trade is valued at the price actually paid.

Sample (from kbot.mve_study's listing, combos closing Nov 1 - Dec 5 2026; selected by
features only, never by price or result; smallest sha1("mve_exact:" + ticker) first):
* A: sport NCAAWB (women's college basketball; mve_mass's features), up to 5,000 combos;
* C: sport NBA+NHL, kind "lines", 3 legs, up to 4,000 combos;
* Z (control): any combo, up to 3,000.
For each, every trade (markets/trades, paginated).

Rule: buy YES as a taker at the trade's price, for the trade's size, on every taker-YES
trade priced 0.75 <= p < 1.00; hold to settlement. P&L = n (y - p) - fee, fee = Kalshi's
taker fee rounded up to the cent per trade: ceil(0.07 n p (1 - p) x 100) / 100.

Verdict, for A and for C: P&L summed by close date (UTC); PASS only if at least 20 dates
with a trade, mean per date > 0, t >= 2 over dates, both halves (by date) > 0, and Holm
over A and C (one-sided normal p of t, family 0.05). If neither passes, mve_mass's three
cells are recorded as an artifact of last-price measurement.
Reported: ROI (P&L / cost); trades and combos used; the control Z with the same rule;
for A and C, trades in the last hour before the combo's close vs earlier; 75-90c vs
90-100c.

  python -m kbot.mve_exact sample
  python -m kbot.mve_exact fetch --part 0/2      # and --part 1/2
  python -m kbot.mve_exact run                   # writes reports/mve_exact.json

RESULT (2026-12-08; sample drawn 18:38 UTC, trades fetched 18:45-19:59 UTC in two parts,
all 11,993 sampled combos; run once at 19:59 UTC): FAIL for both cells, so mve_mass's
three cells are an artifact of last-price measurement.
* A, NCAAWB: only 237 of the 5,000 combos had a taker-YES trade at 75-100c (506 trades,
  118,786 contracts, $103.7k paid). Buyers lost $5,941, ROI -5.7%; 33 dates, mean
  -$180 a date, t -0.60; halves +$3,818 / -$9,759. Last hour before close -32.4%
  ($31.2k paid), earlier +5.8%; 75-90c -11.6%, 90-100c +3.4% (t 1.68).
* C, NBA+NHL 3-leg lines: 68 of 4,000 combos, 75 trades, 17,810 contracts, $15.2k paid.
  Buyers +$2,284, ROI +15.1%; 25 dates, mean +$91, t 1.94 (one-sided p 0.026, Holm
  needed 0.025); halves +$364 / +$1,921. FAIL by t < 2 and by Holm. Last hour +9.8%,
  earlier +18.8%; 75-90c +17.2%, 90-100c +9.1%. Too few trades to act on, and chosen
  as the best of 14,862 cells, so not carried forward.
* Z, control (any combo): 26 of 3,000 combos, 63 trades, $4.6k paid, +$180, ROI +4.0%,
  t 0.23.
Under mve_mass's last-price measurement these cells looked like +2-3% on millions of
dollars; at the prices actually paid, trades at 75c or more are rare (under 5% of the
combos in each cell) and show no edge that survives the declared test.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import heapq
import json
import math
import time
from collections import defaultdict
from datetime import datetime
from pathlib import Path

from .kalshi_nothing import Quick, log
from .mve_mass import features
from .mve_quote import tstat
from .mve_study import rows

DATA = Path("data/mve_exact")
REPORT = Path("reports/mve_exact.json")
CAPS = {"A": 5000, "C": 4000, "Z": 3000}


def key(t):
    return int(hashlib.sha1(("mve_exact:" + t).encode()).hexdigest()[:15], 16)


def cell(m):
    ft = features(m)
    out = ["Z"]
    if ft["sport"] == "NCAAWB":
        out.append("A")
    if ft["sport"] == "NBA+NHL" and ft["kind"] == "lines" and ft["legs"] == "3":
        out.append("C")
    return out


def sample():
    DATA.mkdir(parents=True, exist_ok=True)
    heaps = {c: [] for c in CAPS}
    for m in rows():
        if m.get("r") not in ("yes", "no"):
            continue
        k = key(m["t"])
        for c in cell(m):
            item = (-k, m["t"], m["c"], m["r"])
            h = heaps[c]
            if len(h) < CAPS[c]:
                heapq.heappush(h, item)
            elif item > h[0]:
                heapq.heapreplace(h, item)
    S = {c: sorted([dict(t=t, c=cl, r=r) for _, t, cl, r in h], key=lambda x: key(x["t"])) for c, h in heaps.items()}
    (DATA / "sample.json").write_text(json.dumps(S))
    log("sample " + json.dumps({c: len(v) for c, v in S.items()}))


def ts(s):
    return datetime.fromisoformat(str(s).replace("Z", "+00:00")).timestamp() if s else None


def read_done():
    done = {}
    for fp in sorted(DATA.glob("trades_*.jsonl.gz")):
        try:
            for line in gzip.open(fp, "rt"):
                try:
                    x = json.loads(line)
                    done[x["t"]] = x
                except ValueError:
                    pass
        except (EOFError, OSError):
            continue
    return done


def fetch(part, parts):
    S = json.loads((DATA / "sample.json").read_text())
    allm = {}
    for v in S.values():
        for m in v:
            allm[m["t"]] = m
    done = read_done()
    todo = [m for i, (t, m) in enumerate(sorted(allm.items())) if i % parts == part and t not in done]
    log(f"part {part}/{parts}: {len(todo)} combos to fetch")
    cl = Quick(0.2)
    with gzip.open(DATA / f"trades_{int(time.time())}_{part}.jsonl.gz", "wt") as fh:
        for i, m in enumerate(todo):
            tr, cursor = [], None
            for _ in range(100):
                p = {"ticker": m["t"], "limit": 1000}
                if cursor:
                    p["cursor"] = cursor
                r = cl.get("markets/trades", p) or {}
                tt = r.get("trades") or []
                tr += [(x.get("created_time"), x.get("count_fp"), x.get("yes_price_dollars"), x.get("taker_side")) for x in tt]
                cursor = r.get("cursor")
                if not cursor or not tt:
                    break
            fh.write(json.dumps(dict(t=m["t"], trades=tr)) + "\n")
            if (i + 1) % 250 == 0:
                fh.flush()
                log(f"part {part}: {i + 1}/{len(todo)}")
    log(f"part {part} done")


def f(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def summ(R):
    by = defaultdict(float)
    for r in R:
        by[r["date"]] += r["pnl"]
    ds = sorted(by)
    v = [by[d] for d in ds]
    if not v:
        return dict(trades=0)
    h = len(v) // 2
    cost = sum(r["cost"] for r in R)
    return dict(trades=len(R), combos=len({r["t"] for r in R}), contracts=round(sum(r["n"] for r in R)), cost=round(cost, 2),
                pnl=round(sum(v), 2), roi=round(sum(v) / cost, 4) if cost else None, dates=len(v), mean=round(sum(v) / len(v), 2),
                t=tstat(v), half1=round(sum(v[:h]), 2), half2=round(sum(v[h:]), 2))


def run():
    S = json.loads((DATA / "sample.json").read_text())
    T = read_done()
    rep = dict(declared="kbot/mve_exact.py docstring", sample={c: len(v) for c, v in S.items()},
               fetched={c: sum(1 for m in v if m["t"] in T) for c, v in S.items()})
    tests = {}
    for c, v in S.items():
        R = []
        for m in v:
            x = T.get(m["t"])
            if not x:
                continue
            y = 1.0 if m["r"] == "yes" else 0.0
            close = ts(m["c"])
            for t, n, p, side in x["trades"]:
                n, p = f(n), f(p)
                if side != "yes" or n is None or p is None or not 0.75 <= p < 1.0:
                    continue
                fee = math.ceil(round(0.07 * n * p * (1 - p) * 100, 6)) / 100
                late = close is not None and ts(t) is not None and close - ts(t) <= 3600
                R.append(dict(t=m["t"], date=m["c"][:10], n=n, p=p, cost=n * p + fee, pnl=n * (y - p) - fee, late=late))
        rep[c] = dict(all=summ(R), last_hour=summ([r for r in R if r["late"]]), earlier=summ([r for r in R if not r["late"]]),
                      p75_90=summ([r for r in R if r["p"] < 0.90]), p90_100=summ([r for r in R if r["p"] >= 0.90]))
        if c in ("A", "C"):
            tests[c] = rep[c]["all"]
    ps = {c: (0.5 * math.erfc((s.get("t") or 0) / math.sqrt(2)) if s.get("t") is not None else 1.0) for c, s in tests.items()}
    order = sorted(ps, key=lambda c: ps[c])
    alive, verdict = True, {}
    for rank, c in enumerate(order):
        s = tests[c]
        holm = alive and ps[c] <= 0.05 / (len(order) - rank)
        alive = alive and holm
        verdict[c] = "PASS" if (holm and s.get("dates", 0) >= 20 and s.get("mean", 0) > 0 and (s.get("t") or 0) >= 2
                                and s.get("half1", 0) > 0 and s.get("half2", 0) > 0) else "FAIL"
    rep["p_one_sided"] = {c: round(p, 6) for c, p in ps.items()}
    rep["verdict"] = verdict
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(rep, indent=1))
    print(json.dumps(rep, indent=1))


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["sample", "fetch", "run"])
    ap.add_argument("--part", default="0/1")
    a = ap.parse_args(argv)
    if a.cmd == "sample":
        sample()
    elif a.cmd == "fetch":
        i, n = map(int, a.part.split("/"))
        fetch(i, n)
    else:
        run()


if __name__ == "__main__":
    main()
