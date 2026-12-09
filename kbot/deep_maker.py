"""Do resting orders a few cents away from the last trade earn when a sweep hits them?

Declared 2026-12-09 10:02 UTC, before any trade of this test's
sample was downloaded. Motivated by `shock_fade` (FAIL): 60 s after a one-order jump of
8c+ the mid keeps a median 61% of the move, and an hour later 62%, so the snap-back
happens inside the minute. A taker cannot catch it; an order already resting deep in the
book when the sweep arrives might. Nothing about maker P&L was computed on shock_fade's
data before this declaration.

Sample (`list`): the same eligibility as shock_fade (Kalshi settled yes/no markets in
`data/allk/markets.jsonl.gz`, closing on or after 2026-10-10, open 2+ days, 1,000+
contracts, no KXMVE combos, series not in category Sports), at most 60 a series (lowest
sha1 of the ticker), EXCLUDING every market whose event is in shock_fade's 6,000; then the
6,000 with the lowest sha1("deep:" + ticker). Trades fetched exactly as in shock_fade
(markets/trades, 30 pages, created on or after 2026-10-07; `fetch --part i --parts 2`).

Model (`run`), per market, oldest trade first:
* Bursts, P0 and the eligibility of a burst as in shock_fade: consecutive same-taker-side
  trades within 2 s; P0 = YES price of the last trade before the burst, at most 6 h older,
  0.05 <= P0 <= 0.95; the burst ends at least 6 h before the close. (No minimum move and no
  24 h spacing here: every eligible burst is checked.)
* We keep one 10-contract order on each side at depth d from the last trade: sell YES at
  P0 + d, buy YES at P0 - d, re-centred after every trade.
* Filled when a burst goes strictly beyond our level: an up burst (taker buys YES) whose
  last price P1 > P0 + d fills our YES sale at P0 + d; a down burst with P1 < P0 - d fills
  our YES purchase at P0 - d. Bursts that stop exactly at our level are not counted (fills
  there depend on queue position), nor are fills from slow drift (we re-centre).
* Held to settlement. Maker fee charged on every fill as if the series had maker fees:
  ceil(0.0175 x 10 x p x (1-p)) to the cent (most series charge makers nothing, so this
  is the worse case).
* Variants d = 5c, 10c, 15c.

Verdict per variant, on this fresh sample only: P&L per event (summed over its markets),
t = mean / standard error over events >= 2.5, positive in both halves (fills before / after
the median fill time), at least 100 events. Reported, not part of the verdict: per
contract, by category, by P0 band, a 1-hour markout (the last trade price at least 1 h
after the fill, YES-side), and the same numbers on shock_fade's own data as a check.

RESULT (fetched 10:03-10:13 UTC, run once 10:13 UTC 2026-12-09): FAIL at every depth.
The exclusion of shock_fade's events left 2,300 eligible markets (all taken).
* d 5c: 15,353 fills, 746 events, -$5,071, -3.30c a contract, t -4.74, halves -$2,464 / -$2,607.
* d 10c: 7,289 fills, 588 events, -$1,333, -1.83c, t -1.22, halves -$240 / -$1,093.
* d 15c: 4,639 fills, 505 events, +$480, +1.04c, t 0.41, halves +$887 / -$407.
1-hour markouts -5.3c, -6.5c, -6.4c: a sweep that goes through a resting order keeps
going. The same model on shock_fade's data (check only): -7.7c, -8.6c, -6.7c. Nothing in
any category or price band holds in both samples. A burst big enough to reach an order
5-15c away is mostly news; the 61%-kept figure of shock_fade means a fill at depth d of a
jump m loses about 0.61 m - d, and most jumps that reach d are well beyond it.

  python -m kbot.deep_maker list
  python -m kbot.deep_maker fetch --part 0 --parts 2   (and --part 1)
  python -m kbot.deep_maker run
"""
from __future__ import annotations

import argparse
import bisect
import gzip
import json
import math
import time
from collections import defaultdict
from pathlib import Path

from . import shock_fade as sf
from .kalshi_nothing import Quick

DATA = Path("data/deep_maker")
PER_SERIES, N, QTY = 60, 6000, 10
DEPTHS = (0.05, 0.10, 0.15)


def maker_fee(p):
    return math.ceil(round(0.0175 * QTY * p * (1 - p) * 100, 6)) / 100 / QTY


def cmd_list():
    DATA.mkdir(parents=True, exist_ok=True)
    used = {m["event"] for m in json.loads((sf.DATA / "markets.json").read_text())}
    cat = json.loads(Path("data/allk/series.json").read_text())
    by = defaultdict(list)
    with gzip.open("data/allk/markets.jsonl.gz", "rt") as fh:
        for line in fh:
            m = json.loads(line)
            s = m["series"]
            if s.startswith("KXMVE") or cat.get(s) == "Sports" or m.get("result") not in ("yes", "no"):
                continue
            if (m["close_ts"] < sf.LO_CLOSE or m["close_ts"] - m["open_ts"] < sf.MIN_LIFE
                    or (m.get("volume") or 0) < sf.MIN_VOL):
                continue
            by[s].append(m)
    pool = []
    for s, ms in by.items():
        pool += [m for m in sorted(ms, key=lambda m: sf.h(m["ticker"]))[:PER_SERIES] if m["event"] not in used]
    pick = sorted(pool, key=lambda m: sf.h("deep:" + m["ticker"]))[:N]
    for m in pick:
        m["category"] = cat.get(m["series"], "?")
    (DATA / "markets.json").write_text(json.dumps(pick))
    sf.log(f"list: {len(pool)} eligible outside shock_fade's {len(used)} events, kept {len(pick)}")


def cmd_fetch(part, parts):
    M = json.loads((DATA / "markets.json").read_text())
    have = set()
    for fp in sorted(DATA.glob("trades_*.jsonl.gz")):
        try:
            with gzip.open(fp, "rt") as fh:
                for line in fh:
                    try:
                        have.add(json.loads(line)["t"])
                    except (ValueError, KeyError):
                        pass
        except (EOFError, OSError):
            continue
    todo = [m for i, m in enumerate(M) if i % parts == part and m["ticker"] not in have]
    sf.log(f"part {part}/{parts}: {len(todo)} markets to fetch")
    cl = Quick(0.2)
    with gzip.open(DATA / f"trades_{int(time.time())}_{part}.jsonl.gz", "wt") as fh:
        for i, m in enumerate(todo):
            tr, cap = sf.pages(cl, "markets/trades", m["ticker"])
            if not tr:
                tr, cap = sf.pages(cl, "historical/trades", m["ticker"])
            fh.write(json.dumps(dict(t=m["ticker"], trades=tr, cap=cap)) + "\n")
            if (i + 1) % 50 == 0:
                fh.flush()
                sf.log(f"part {part}: {i + 1}/{len(todo)}")
    sf.log(f"part {part} done")


def load(d):
    M = {m["ticker"]: m for m in json.loads((d / "markets.json").read_text())}
    old = sf.DATA
    sf.DATA = d
    try:
        T = sf.load_trades()
    finally:
        sf.DATA = old
    return M, T


def fills(m, R, d):
    """Fills of the two depth-d orders in one market (declared model)."""
    out, close, i = [], m["close_ts"], 0
    times = [r[0] for r in R]
    while i < len(R):
        j = i
        while j + 1 < len(R) and R[j + 1][3] == R[i][3] and R[j + 1][0] - R[j][0] <= sf.GAP:
            j += 1
        if i > 0:
            t0, p0 = R[i - 1][0], R[i - 1][2]
            start, end, p1, side = R[i][0], R[j][0], R[j][2], R[i][3]
            if start - t0 <= sf.P0_AGE and 0.05 <= p0 <= 0.95 and end <= close - sf.END_GAP:
                if side == "yes" and p1 > p0 + d + 1e-9:
                    px, sell_yes = round(p0 + d, 4), True
                elif side == "no" and p1 < p0 - d - 1e-9:
                    px, sell_yes = round(p0 - d, 4), False
                else:
                    px = None
                if px is not None and 0 < px < 1:
                    k = bisect.bisect_left(times, end + 3600)
                    later = R[k][2] if k < len(R) else None
                    out.append(dict(t=m["ticker"], ev=m["event"], cat=m.get("category", "?"), end=end, p0=p0,
                                    px=px, sell_yes=sell_yes, later=later))
        i = j + 1
    return out


def tstat(xs):
    return sf.tstat(xs)


def evaluate(M, T, label, verdict):
    res = {}
    for d in DEPTHS:
        X = []
        for tk, R in T.items():
            if tk not in M:
                continue
            m = M[tk]
            yes = m["result"] == "yes"
            for x in fills(m, R, d):
                p = x["px"]
                pnl = (p - (1.0 if yes else 0.0)) if x["sell_yes"] else ((1.0 if yes else 0.0) - p)
                x["pnl"] = pnl - maker_fee(p)
                if x["later"] is not None:
                    x["mk"] = (p - x["later"]) if x["sell_yes"] else (x["later"] - p)
                X.append(x)
        key = f"d{int(round(d * 100))}c"
        if not X:
            res[key] = dict(fills=0)
            continue
        med = sorted(x["end"] for x in X)[len(X) // 2]
        ev = defaultdict(float)
        for x in X:
            ev[x["ev"]] += x["pnl"] * QTY
        halves = [sum(x["pnl"] * QTY for x in X if (x["end"] < med) == first) for first in (True, False)]
        t = tstat(list(ev.values()))
        mk = [x["mk"] for x in X if "mk" in x]
        ok = t >= 2.5 and min(halves) > 0 and len(ev) >= 100
        res[key] = dict(fills=len(X), markets=len({x["t"] for x in X}), events=len(ev),
                        net_usd=round(sum(ev.values()), 2), per_contract_c=round(100 * sum(x["pnl"] for x in X) / len(X), 2),
                        t_events=round(t, 2), halves_usd=[round(v, 2) for v in halves],
                        markout1h_c=round(100 * sum(mk) / len(mk), 2) if mk else None)
        if verdict:
            res[key]["verdict"] = "PASS" if ok else "FAIL"
        sf.log(f"{label} {key}: {json.dumps(res[key])}")
        for name, kf in (("category", lambda x: x["cat"]),
                         ("P0", lambda x: "05-20c" if x["p0"] < 0.20 else "20-50c" if x["p0"] < 0.50
                          else "50-80c" if x["p0"] < 0.80 else "80-95c"),
                         ("side", lambda x: "sell YES" if x["sell_yes"] else "buy YES")):
            G = defaultdict(list)
            for x in X:
                G[kf(x)].append(x)
            for k in sorted(G):
                g = G[k]
                e = defaultdict(float)
                for x in g:
                    e[x["ev"]] += x["pnl"] * QTY
                sf.log(f"  {label} {key} {name} {k}: fills {len(g)}, events {len(e)}, "
                       f"{100 * sum(x['pnl'] for x in g) / len(g):+.2f}c, t {tstat(list(e.values())):.2f}")
    return res


def cmd_run():
    M, T = load(DATA)
    sf.log(f"fresh sample: {len(T)} markets fetched of {len(M)}")
    res = {"fresh": evaluate(M, T, "fresh", True)}
    M2, T2 = load(sf.DATA)
    res["shock_fade_sample"] = evaluate(M2, T2, "check(shock_fade data)", False)
    (DATA / "result.json").write_text(json.dumps(res, indent=1))


def main(argv=None):
    ap = argparse.ArgumentParser(prog="kbot.deep_maker")
    ap.add_argument("cmd", choices=["list", "fetch", "run"])
    ap.add_argument("--part", type=int, default=0)
    ap.add_argument("--parts", type=int, default=1)
    a = ap.parse_args(argv)
    if a.cmd == "list":
        cmd_list()
    elif a.cmd == "fetch":
        cmd_fetch(a.part, a.parts)
    else:
        cmd_run()


if __name__ == "__main__":
    main()
