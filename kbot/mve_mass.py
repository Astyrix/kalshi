"""Mass search: is there any kind of Kalshi combo (parlay) that BUYERS beat?

Declared 2026-12-08 (time: the git commit that adds this file), before this search was
run. Data: kbot.mve_study's listing, already on disk (every settled KXMVE* combo closing
Nov 1 - Dec 5 2026: ticker, close time, volume, last price, result, leg count, leg
series). Looked at before declaring: mve_study's published aggregates (sellers keep
10.7%; by price 59% at 0-2c down to -0.3% above 50c; by legs; Sunday NFL slates are the
sellers' worst days) and the leg-series names of one day file. No cell of this search
was computed before.

Why: selling combos needs Kalshi's quoting API (the owner's decision), but buying one is
open to any account. Sellers keep 10.7% overall, yet the margin varies by price, leg
count and day; a kind of combo where buyers come out ahead after the fee would be a
strategy anyone can trade.

Measure (as mve_study, all volume at the last price): buyer P&L of a combo =
v x (y - p - fee), y = 1 if it settled YES, fee = 0.07 p (1 - p) a contract (Kalshi's
taker fee, unrounded). mve_study found exact trades give the same sign at 55-65% of the
last-price figure, so a pass here needs a second, declared check on exact trades.

Cells: each combo gets
* sport: each leg series mapped to a sport (NFL, NCAAF, NBA, NCAAMB, NCAAWB, WNBA, NHL,
  MLB, tennis, soccer, MMA/boxing, golf, cricket, esports, elections, other); the combo's
  sport key is its one sport, the pair "A+B", or "3+";
* kind: "moneyline" if every leg is a game-winner series (series ending GAME or MATCH),
  "lines" if every leg is a game winner, SPREAD or TOTAL, else "props";
* legs: 2, 3, 4-5, 6+;
* price: 0-5c, 5-15c, 15-30c, 30-50c, 50-75c, 75-100c.
Cells are every combination of 1 to 4 of these dimensions (15 groupings), each value set
seen in the data.

Split by close date (UTC): discovery Nov 1 - Nov 20 (20 dates), holdout Nov 21 - Dec 5
(15 dates). P&L is summed per cell per close date.
Candidates (discovery): at least 10 dates and 200 combos in the cell, mean buyer P&L per
date > 0, t >= 3 over dates, both halves of discovery > 0. The 20 candidates with the
largest discovery t go to the holdout (fewer if fewer qualify).
Holdout PASS: at least 8 dates in the holdout, mean per date > 0, t >= 2, and Holm over
the carried candidates (one-sided normal p of t, family 0.05).
Reported, not tested: buyer ROI (P&L / premium) per cell, and the 15 discovery cells
worst for buyers (most negative t), which are where sellers do best.

RESULT (first run, 2026-12-08 18:20-18:28 UTC; declared 18:20 UTC, bf9be28): 3 cells PASS
the declared holdout, all combos priced 75-100c at their last price: NCAAWB (women's
college basketball) combos, discovery ROI +3.0% (t 4.44, 4,190 combos), holdout +2.1%
(t 3.57, 4,156 combos, +$53k on $2.56M); the same cell restricted to moneyline legs
(identical: every NCAAWB combo leg was a game winner); NBA+NHL 3-leg spread/total/winner
combos, discovery +4.1% (t 3.50), holdout +3.3% (t 3.19, 729 combos). 52,864,927 combos,
14,862 cells, 29 candidates, 20 carried. Every one of the 20 carried candidates is a
75-100c cell; the rest of the 75-100c cells failed the holdout (e.g. all 2-leg props,
NFL moneyline 2-leg, NCAAMB+NFL).
* Not evidence yet, for a reason seen after the run: the cell is chosen by the LAST
  price, which is set late in a combo's life. A combo that is winning trades up near
  $1 before it settles, so "last price 75-100c" leans toward combos that won, and every
  contract is valued at that late price. That lookahead flatters buyers in exactly these
  cells. The declared second stage (exact trades, cells set at trade time) decides it:
  kbot/mve_exact.py.
* Reporting fix after the run: the list meant to show the cells worst for buyers was
  sorted the wrong way (it repeated the best); fixed and re-run for that list only (the
  tests are deterministic and unchanged).
* SECOND STAGE (kbot/mve_exact.py, run 2026-12-08 19:59 UTC): FAIL. Valued at the
  prices buyers actually paid, NCAAWB combos bought at 75-100c lost 5.7% (t -0.60) and
  NBA+NHL 3-leg lines made +15.1% on only 75 trades (t 1.94, short of 2 and of Holm).
  As declared, the three cells above are recorded as an artifact of last-price
  measurement. No combo cell where buyers win.

  python -m kbot.mve_mass run        # writes reports/mve_mass.json
"""
from __future__ import annotations

import argparse
import itertools
import json
import math
from collections import defaultdict
from pathlib import Path

from .mve_quote import tstat
from .mve_study import rows

REPORT = Path("reports/mve_mass.json")
DISC_END = "2026-11-20"
HOLD_START = "2026-11-21"
SPORTS = [  # (token in the series ticker, sport), first match wins; order matters
    ("NCAAF", "NCAAF"), ("NCAAMB", "NCAAMB"), ("NCAAWB", "NCAAWB"), ("WNBA", "WNBA"), ("NFL", "NFL"),
    ("NBA", "NBA"), ("NHL", "NHL"), ("MLB", "MLB"), ("ATP", "tennis"), ("WTA", "tennis"), ("ITF", "tennis"),
    ("TENNIS", "tennis"), ("DAVISCUP", "tennis"), ("UFC", "MMA/boxing"), ("BOXING", "MMA/boxing"), ("MMA", "MMA/boxing"),
    ("PGA", "golf"), ("LPGA", "golf"), ("GOLF", "golf"), ("LIV", "golf"), ("CRICKET", "cricket"), ("IPL", "cricket"),
    ("CS2", "esports"), ("LOL", "esports"), ("VALORANT", "esports"), ("DOTA", "esports"), ("ESPORT", "esports"),
    ("SENATE", "elections"), ("GOV", "elections"), ("HOUSE", "elections"), ("CONTROL", "elections"), ("PRES", "elections"),
    ("MAYOR", "elections"), ("ELECT", "elections"),
    ("UCL", "soccer"), ("UEL", "soccer"), ("UECL", "soccer"), ("EPL", "soccer"), ("LALIGA", "soccer"), ("SERIEA", "soccer"),
    ("BUNDESLIGA", "soccer"), ("LIGUE1", "soccer"), ("MLS", "soccer"), ("EFL", "soccer"), ("FACUP", "soccer"),
    ("EREDIVISIE", "soccer"), ("SOCCER", "soccer"), ("FIFA", "soccer"), ("AFCCL", "soccer"), ("CONCACAF", "soccer"),
    ("LIGAMX", "soccer"), ("SAUDI", "soccer"), ("SUPERLIG", "soccer"), ("PRIMEIRA", "soccer"), ("SPL", "soccer"),
    ("COPA", "soccer"), ("BRASIL", "soccer"), ("ARGENT", "soccer"),
]
DIMS = ("sport", "kind", "legs", "price")


def sport(series):
    s = (series or "").upper()
    for tok, name in SPORTS:
        if tok in s:
            return name
    return "other"


def kind_of(series_list):
    k = "moneyline"
    for s in series_list:
        s = (s or "").upper()
        if s.endswith("GAME") or s.endswith("MATCH"):
            continue
        if s.endswith("SPREAD") or s.endswith("TOTAL"):
            k = "lines" if k == "moneyline" else k
            continue
        return "props"
    return k


def legs_b(n):
    return "2" if n <= 2 else "3" if n == 3 else "4-5" if n <= 5 else "6+"


def price_b(p):
    for hi, name in ((0.05, "0-5c"), (0.15, "5-15c"), (0.30, "15-30c"), (0.50, "30-50c"), (0.75, "50-75c")):
        if p < hi:
            return name
    return "75-100c"


def features(m):
    ls = m.get("ls") or []
    sp = sorted({sport(s) for s in ls}) or ["other"]
    sk = sp[0] if len(sp) == 1 else "+".join(sp) if len(sp) == 2 else "3+"
    return dict(sport=sk, kind=kind_of(ls), legs=legs_b(m.get("n") or len(ls)), price=price_b(m["p"]))


GROUPS = [g for r in range(1, 5) for g in itertools.combinations(DIMS, r)]


def accumulate():
    """cell -> date -> [buyer pnl, premium, combos]."""
    base = defaultdict(lambda: [0.0, 0.0, 0])   # (sport, kind, legs, price, date) -> totals; cells are sums of these
    n = 0
    for m in rows():
        p, r, v = m.get("p"), m.get("r"), m.get("v") or 0
        if p is None or r not in ("yes", "no") or v <= 0:
            continue
        y = 1.0 if r == "yes" else 0.0
        ft = features(m)
        a = base[(ft["sport"], ft["kind"], ft["legs"], ft["price"], (m.get("c") or "")[:10])]
        a[0] += v * (y - p - 0.07 * p * (1 - p))
        a[1] += v * p
        a[2] += 1
        n += 1
        if n % 5_000_000 == 0:
            print(f"{n:,} combos", flush=True)
    acc = defaultdict(lambda: defaultdict(lambda: [0.0, 0.0, 0]))
    for (sk, kd, lg, pr, d), x in base.items():
        ft = dict(sport=sk, kind=kd, legs=lg, price=pr)
        for g in GROUPS:
            a = acc["|".join(f"{k}={ft[k]}" for k in g)][d]
            a[0] += x[0]
            a[1] += x[1]
            a[2] += x[2]
    return acc, n


def stats(by):
    ds = sorted(by)
    v = [by[d][0] for d in ds]
    if not v:
        return None
    h = len(v) // 2
    prem = sum(by[d][1] for d in ds)
    return dict(dates=len(v), combos=sum(by[d][2] for d in ds), pnl=round(sum(v), 2), premium=round(prem, 2),
                roi=round(sum(v) / prem, 4) if prem else None, mean=round(sum(v) / len(v), 2), t=tstat(v),
                half1=round(sum(v[:h]), 2), half2=round(sum(v[h:]), 2))


def run():
    acc, n = accumulate()
    cand, seller = [], []
    for key, by in acc.items():
        disc = {d: x for d, x in by.items() if d <= DISC_END}
        s = stats(disc)
        if not s:
            continue
        if s["dates"] >= 10 and s["combos"] >= 200 and s["mean"] > 0 and (s["t"] or 0) >= 3 and s["half1"] > 0 and s["half2"] > 0:
            cand.append((s["t"], key, s))
        if s["dates"] >= 10 and s["combos"] >= 200 and s["t"] is not None:
            seller.append((-s["t"], key, s))
    cand.sort(key=lambda x: -x[0])
    carried = cand[:20]
    tests = []
    for _, key, s in carried:
        hold = stats({d: x for d, x in acc[key].items() if d >= HOLD_START})
        p1 = 0.5 * math.erfc((hold["t"] or 0) / math.sqrt(2)) if hold and hold["t"] is not None else 1.0
        tests.append(dict(cell=key, discovery=s, holdout=hold, p_one_sided=p1))
    order = sorted(range(len(tests)), key=lambda i: tests[i]["p_one_sided"])
    alive = True
    for rank, i in enumerate(order):
        t = tests[i]
        h = t["holdout"] or {}
        holm_ok = alive and t["p_one_sided"] <= 0.05 / (len(tests) - rank)
        if not holm_ok:
            alive = False
        t["pass"] = bool(holm_ok and h.get("dates", 0) >= 8 and h.get("mean", 0) > 0 and (h.get("t") or 0) >= 2)
    seller.sort(key=lambda x: -x[0])   # -t descending: most negative buyer t first (fixed after the first run)
    rep = dict(declared="kbot/mve_mass.py docstring", combos=n, cells=len(acc), candidates=len(cand),
               carried=len(carried), passed=[t["cell"] for t in tests if t["pass"]], tests=tests,
               worst_for_buyers_discovery=[dict(cell=k, discovery=s) for _, k, s in seller[:15]])
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(rep, indent=1))
    print(json.dumps({k: rep[k] for k in ("combos", "cells", "candidates", "carried", "passed")}, indent=1))
    for t in tests:
        print(t["cell"], "disc", t["discovery"]["t"], t["discovery"]["roi"], "hold", (t["holdout"] or {}).get("t"),
              (t["holdout"] or {}).get("roi"), "PASS" if t["pass"] else "")


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["run"])
    ap.parse_args(argv)
    run()


if __name__ == "__main__":
    main()
