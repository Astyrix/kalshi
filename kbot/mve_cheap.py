"""Replication: does a simple quoter earn on CHEAP combos (priced 5c or less)?

Declared 2026-12-08 (time: the git commit that adds this file), after kbot.mve_quote's
result and before any data of this new sample was downloaded. In mve_quote (which
FAILED overall), the product-of-legs quoter came out ahead only on combos traded under
5c (+$464 at 0-2c, +$635 at 2-5c, independent legs, m = 25%), a pocket found after its
run. There is a mechanism: Kalshi's 1c price floor. A combo whose fair price is 0.3c
cannot trade below 1c, so sellers at the floor keep most of it; kbot.mve_study measured
sellers' margin at 58.9% in 0-2c (YES came true 0.27% of the time against a 0.61% mean
price) and 40.2% in 2-5c. This tests that pocket on combos never used before.

Sample: kbot.mve_study's listing (settled combos, close Nov 1 - Dec 5 2026), last price
<= 5c, excluding every combo of mve_quote's sample; the 5,000 with the smallest
sha1("mve_cheap:" + ticker). Same fetches as mve_quote (market record, trades, leg
hourly candles), stored in data/mve_cheap.

Rule (mve_quote.replay, imported unchanged): quote q = product of leg mids x 1.25,
rounded up to the cent, at least 1c; win a taker-YES fill when q < its price, half of it
when q = its price; sell YES at q; hold to settlement.

Test: trades priced < 5c, book "independent" (no two legs on the same game).
PASS only if all of: at least 20 dates and 300 won trades; P&L per close date mean > 0,
t >= 2, both halves > 0; and a hit count test, because a YES hit costs about $1 a
contract and is rare: over won trades, the number that settled YES must be low enough
that P(at most that many | each won trade hits with probability equal to its quote q)
< 0.05 (Poisson-binomial, exact). A market where quotes equal true odds would fail it.
Reported: same-game book; trades priced 0-2c and 2-5c separately; capital (NO
collateral, 1 - q per won contract) and P&L per dollar of it.

RESULT (first and only run, 2026-12-08 16:20 UTC; declared 12:38 UTC, 2ffc1c7; combos
fetched by 13:36; leg candles 13:37-16:19, both parts stopped by the 2-hour job limit at
15:37 with 11,000 of 16,699 markets each done and resumed at once from the saved files,
then checked complete: 0 left to fetch): PASS, narrowly.
* Test (independent legs, trades under 5c, m = 25%): 3,498 taker-YES trades, 459 won
  (3.4% of contracts), +$2,843.77 on $3,198.76 of premium sold (margin 89%), 35 dates,
  +$81 a date, t 2.48, halves +$1,298 / +$1,545, 34 of 35 dates up. Hits: 2 of the 459
  won trades settled YES against 6.48 expected at our quotes, P = 0.042 (needed < 0.05).
  5,000 combos, 33,398 leg markets, 1,208 trades skipped for a missing leg price.
* Reported, not tested: 0-2c +$1,295 (t 1.64, no hits); 2-5c +$1,549 (t 1.92); same-game
  book +$5,251 (t 3.51); every price, independent, +$5,096 (t 3.95).
* Collateral (NO side, 1 - q a won contract) summed over trades: $224,363, so +1.27% of
  it; but holds are short (checked after the run: median 1.5 h, 90th percentile 3.3 h),
  so the average collateral tied up was $873 and the peak $79,445 (one large fill).
* Checked after the run (none of this changes the verdict): a 0.0175 q (1 - q) maker fee
  would cost $55-57; the P&L is concentrated: 10 of 301 combos give $1,809 of the $2,844;
  the two hits cost $246 and $98, and one date (Nov 3) lost $329. So the edge rests on a
  few large fills and a hit count that passes at P = 0.042: real, but thin evidence.
* Limits: leg prices are hourly and up to 3 h old; the replay assumes a quote under the
  fill price wins the request. Quoting combos needs the account owner's API access and
  their decision (README).

  python -m kbot.mve_cheap combos
  python -m kbot.mve_cheap legs --part 0/2     # and --part 1/2
  python -m kbot.mve_cheap run                 # writes reports/mve_cheap.json
"""
from __future__ import annotations

import argparse
import hashlib
import heapq
import json
import math
from collections import defaultdict
from pathlib import Path

from . import mve_quote as mq
from .kalshi_nothing import log
from .mve_study import rows

DATA = Path("data/mve_cheap")
REPORT = Path("reports/mve_cheap.json")
N = 5000
M = 0.25
CHEAP = 0.05


def key(t):
    return int(hashlib.sha1(("mve_cheap:" + t).encode()).hexdigest()[:15], 16)


def sample():
    first, cheap = [], []
    for m in rows():
        if m["p"] is None:
            continue
        item = (-mq.key(m["t"]), m["t"])
        if len(first) < mq.N:
            heapq.heappush(first, item)
        elif item > first[0]:
            heapq.heapreplace(first, item)
        if m["p"] <= CHEAP:
            c = (-key(m["t"]), m["t"], m)
            if len(cheap) < 2 * N:
                heapq.heappush(cheap, c)
            elif c[:2] > cheap[0][:2]:
                heapq.heapreplace(cheap, c)
    excl = {t for _, t in first}
    out = sorted((c for c in cheap if c[1] not in excl), key=lambda c: (-c[0], c[1]))[:N]
    log(f"cheap candidates kept {len(cheap)}, excluded {sum(1 for c in cheap if c[1] in excl)}, sample {len(out)}")
    return [c[2] for c in out]


def use_dir():
    mq.DATA = DATA
    mq.sample = sample


def hits_p(won):
    """P(at most k hits) when won trade i hits with probability q_i (exact Poisson-binomial)."""
    k = sum(1 for r in won if r["y"] == 1.0)
    dist = [1.0]
    for r in won:
        q = r["q"]
        nxt = [0.0] * (len(dist) + 1)
        for j, v in enumerate(dist):
            nxt[j] += v * (1 - q)
            nxt[j + 1] += v * q
        dist = nxt[:k + 2] if len(nxt) > k + 2 else nxt
    return k, round(sum(dist[:k + 1]), 4), round(sum(r["q"] for r in won), 2)


def replay_q(C, L, m):
    """mq.replay plus each row's quote and outcome (recomputed the same way) for the hit test."""
    R, sk = mq.replay(C, L, m)
    # replay rows carry pnl = won * (q - y); recover q and y from prem and pnl
    for r in R:
        if r["won"] > 0:
            r["q"] = r["prem"] / r["won"]
            r["y"] = round(r["q"] - r["pnl"] / r["won"], 6)
    return R, sk


def run():
    use_dir()
    C = mq.read("combos_*.jsonl.gz")
    L = {k: x["candles"] for k, x in mq.read("legs_*.jsonl.gz").items()}
    R, sk = replay_q(C, L, M)
    cheap = [r for r in R if r["p"] < CHEAP]
    ind = [r for r in cheap if r["book"] == "independent"]
    T = mq.summ(ind)
    won = [r for r in ind if r["won"] > 0]
    k, p_hits, exp_hits = hits_p(won) if won else (0, 1.0, 0)
    T.update(hits=k, expected_hits_at_quote=exp_hits, p_hits=p_hits)
    ok = T.get("trades", 0) > 0 and T["dates"] >= 20 and T["won_trades"] >= 300 and T["mean_per_date"] > 0 \
        and (T["t_dates"] or 0) >= 2 and T["half1"] > 0 and T["half2"] > 0 and p_hits < 0.05
    cap = sum(r["won"] * (1 - r["q"]) for r in won)
    rep = dict(declared="kbot/mve_cheap.py docstring", combos=len(C), leg_markets=len(L), skipped=sk, test=T,
               verdict="PASS" if ok else "FAIL",
               collateral_usd=round(cap, 2), pnl_per_collateral=round(T.get("pnl", 0) / cap, 4) if cap else None,
               same_game=mq.summ([r for r in cheap if r["book"] == "same_game"]),
               independent_0_2c=mq.summ([r for r in ind if r["p"] < 0.02]),
               independent_2_5c=mq.summ([r for r in ind if 0.02 <= r["p"] < 0.05]),
               all_prices_independent=mq.summ([r for r in R if r["book"] == "independent"]))
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(rep, indent=1, default=str))
    print(json.dumps(rep, indent=1, default=str)[:6000])


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["combos", "legs", "run"])
    ap.add_argument("--part", default="0/1")
    a = ap.parse_args(argv)
    use_dir()
    DATA.mkdir(parents=True, exist_ok=True)
    if a.cmd == "combos":
        mq.combos()
    elif a.cmd == "legs":
        i, n = map(int, a.part.split("/"))
        mq.legs(i, n)
    else:
        run()


if __name__ == "__main__":
    main()
