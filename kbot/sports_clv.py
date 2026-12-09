"""Do pre-game takers lose to the closing price in Kalshi game-winner markets? (markout test)

Declared 2026-12-09 (time: the git commit that adds this file), before any trade of the
primary sample was downloaded.

Why: kbot.sports_maker found makers +4.63c a contract before games (Oct 6 - Dec 7 2026,
1,348 games) at settlement, but t 1.24: a handful of game results swamp the margin. Marking
every pre-game fill to the last pre-game price instead of the result removes that noise.
If the closing price is calibrated (checked here), the markout estimates the same margin
far more precisely. A pass would justify a forward paper quoter with a queue model (a
separate declaration); a fail closes pre-game sports making.

Universe A (primary, never downloaded for any study): series KXNFLGAME, KXNBAGAME,
KXNHLGAME, KXNCAAFGAME, KXNCAAMBGAME, KXMLBGAME; settled markets (result yes/no) closing
2026-07-01 00:00 to 2026-10-06 00:00 UTC (Kalshi's archive, listed from historical/markets);
one market per game (the ticker that sorts first in its event); at most 300 games per
series, events in SHA-1 order of "sports_clv:" + event ticker.
Universe B (secondary, already seen at settlement): sports_maker's 1,348 games, read from
data/sports_maker (its settlement P&L is known; its markout has never been computed).

Data (A): every trade (markets/trades by ticker) created before cut = close - 4 h, newest
first, at most 50 pages of 1,000 (as sports_maker; every game in these leagues ends within
4 h of its start and the market closes when it ends, so these are pre-game trades).

Closing mark C (fixed now): walking back from cut, take whole trades, newest first, until at
least 500 contracts, using no trade created before cut - 6 h; C = their volume-weighted YES
price. A game with under 500 contracts in those 6 h is dropped (no reliable close).
Measured trades: every pre-game trade created before the oldest trade used for C (no overlap).

Measure, per contract: taker bought YES at p -> maker sold YES: p - C; taker bought NO (YES
price p) -> maker bought YES: C - p; less the maker fee ceil(0.0175 n p (1 - p)) cents per
trade (these series' fee type is quadratic_with_maker_fees). Summed per game.

Test (A only): PASS if at least 300 games are kept, the mean net markout per game is > 0
with t >= 2 over games, both halves of the games (close-time order) are > 0, and the net
markout is at least 0.5c a contract overall.
Reported, not part of the verdict: the same before the fee; calibration of C (sum over
games of result - C, t over games; by C band); settlement P&L of the same trades (as
sports_maker); by league; by YES price band and taker side; by trade size; by time before
the mark (< 1 h, 1-24 h, > 24 h); universe B with the same measures; games dropped; games
whose fetch hit the 50-page cap.

DEVIATION (2026-12-09 03:04 UTC, commit facc612, before the corrected run): the first fetch (02:52-03:03
UTC) read only markets/trades, which returns nothing for games settled before Kalshi's
archive cutoff (Oct 6 2026); 726 of 811 games came back empty, so the first run
(03:03-03:04 UTC) kept only 81 games: FAIL by the 300-game floor, not by the markout. It
also showed universe B (net -0.53c a contract, t -4.75; gross -0.15c, t -1.43). Fix:
`refetch` reads historical/trades for every game whose trade list is empty (games with
some trades are left as they are). Rules, window and verdict unchanged.

RESULT (2026-12-09; declared 02:52 UTC, 61742c6; listed 02:52; fetched 02:52-03:03,
refetched from historical/trades 03:05-03:11; corrected run once 03:11-03:12 UTC): FAIL.
* A (Jul 1 - Oct 5 2026): 811 games listed (NFL 110, NBA 3, NHL 98, NCAAF 300, MLB 300,
  NCAAMB 0), 28 dropped for a thin close, 2 hit the page cap, 783 kept, 186.7M contracts.
  Makers' markout to the closing price, net of the maker fee: -$596k, -0.32c a contract,
  t -1.72 (halves -$475k / -$121k). Before the fee: +$68k, +0.04c, t 0.20. At settlement
  the same trades: -0.81c (t -0.24).
* The closing price is calibrated: result minus close +0.013 (t 0.84); 0-20c closes at 8.1%
  win 11.0%, 40-60c 50.0% vs 49.9%, 80-100c 92.3% vs 93.0%.
* By league (net): MLB -0.68c (t -5.09), NFL -0.45c (t -3.12), NHL -0.16c, NCAAF +0.46c
  (t 0.69). Taker side YES costs makers in every band from 0 to 80c (-0.09c to -0.48c);
  no cell reaches t 2. Trades in the last hour before the mark: -0.38c (t -4.68).
* B (sports_maker's 1,348 games, Oct 6 - Dec 7, secondary): 1,235 kept, 357.6M contracts;
  net -0.53c (t -4.75), before the fee -0.15c (t -1.43); its +4.67c at settlement was the
  game results (close calibration t -1.26). NCAAMB is the only league above zero (+1.2c,
  t 0.89).
Before the game, takers on Kalshi's game winners trade at about the closing price: the
spread makers collect is eaten by price moves after their fills, and the 0.0175 maker fee
turns it negative. Pre-game sports making is closed; the forward quoter is not built.

  python -m kbot.sports_clv list
  python -m kbot.sports_clv fetch --part 0/2      # and 1/2
  python -m kbot.sports_clv refetch --part 0/2    # and 1/2 (archived games, see DEVIATION)
  python -m kbot.sports_clv run                   # reports/sports_clv.json
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import math
import time
from pathlib import Path

from .kalshi_nothing import Quick, log
from .mve_quote import tstat
from .sports_maker import DATA as B_DATA, GAME_H, PRE_PAGES, SERIES, f, pages, ts

LO, HI = "2026-07-01T00:00:00+00:00", "2026-10-06T00:00:00+00:00"
CAP = 300
MARK_N, MARK_WIN = 500, 6 * 3600
DATA = Path("data/sports_clv")
REPORT = Path("reports/sports_clv.json")


def key(e):
    return hashlib.sha1(("sports_clv:" + e).encode()).hexdigest()


def lst():
    DATA.mkdir(parents=True, exist_ok=True)
    cl = Quick(0.25)
    out = []
    for s in SERIES:
        ms, cur = [], None
        for _ in range(200):
            p = {"series_ticker": s, "limit": 1000, "min_close_ts": int(ts(LO)), "max_close_ts": int(ts(HI))}
            if cur:
                p["cursor"] = cur
            d = cl.get("historical/markets", p) or {}
            ms += d.get("markets") or []
            cur = d.get("cursor")
            if not cur or not d.get("markets"):
                break
        by = {}
        for m in ms:
            if m.get("result") not in ("yes", "no"):
                continue
            c = ts(m.get("close_time"))
            if c is None or not (ts(LO) <= c < ts(HI)):
                continue
            e = m["event_ticker"]
            if e not in by or m["ticker"] < by[e]["ticker"]:
                by[e] = m
        evs = sorted(by, key=key)[:CAP]
        out += [dict(t=by[e]["ticker"], e=e, s=s, c=by[e]["close_time"], r=by[e]["result"]) for e in evs]
        log(f"list {s}: {len(ms)} markets, {len(by)} games, kept {len(evs)}")
    (DATA / "games.json").write_text(json.dumps(out))
    log(f"list: {len(out)} games")


def read_done(d):
    done = {}
    for fp in sorted(d.glob("trades_*.jsonl.gz")):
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


def hpages(cl, ticker, n, **kw):
    """pages() on historical/trades: Kalshi serves trades of markets settled before its
    archive cutoff (Oct 6 2026) only there."""
    tr, cur = [], None
    for _ in range(n):
        p = dict(ticker=ticker, limit=1000, **kw)
        if cur:
            p["cursor"] = cur
        r = cl.get("historical/trades", p) or {}
        tt = r.get("trades") or []
        tr += [(x.get("created_time"), x.get("count_fp"), x.get("yes_price_dollars"), x.get("taker_side")) for x in tt]
        cur = r.get("cursor")
        if not cur or not tt:
            return tr, False
    return tr, bool(cur)


def fetch(part, parts, refetch=False):
    G = json.loads((DATA / "games.json").read_text())
    done = read_done(DATA)
    if refetch:      # games whose first fetch came back empty (archived: see RESULT)
        todo = [g for i, g in enumerate(G) if i % parts == part and g["t"] in done and not done[g["t"]]["pre"]]
    else:
        todo = [g for i, g in enumerate(G) if i % parts == part and g["t"] not in done]
    log(f"part {part}/{parts}: {len(todo)} games to fetch")
    cl = Quick(0.2)
    with gzip.open(DATA / f"trades_{int(time.time())}_{part}.jsonl.gz", "wt") as fh:
        for i, g in enumerate(todo):
            cut = int(ts(g["c"])) - GAME_H
            pre, pre_cap = pages(cl, g["t"], PRE_PAGES, max_ts=cut)
            if not pre:
                pre, pre_cap = hpages(cl, g["t"], PRE_PAGES, max_ts=cut)
            fh.write(json.dumps(dict(t=g["t"], pre=pre, pre_cap=pre_cap)) + "\n")
            if (i + 1) % 50 == 0:
                fh.flush()
                log(f"part {part}: {i + 1}/{len(todo)}")
    log(f"part {part} done")


def clean(trades, cut):
    R = []
    for t, n, p, side in trades:
        n, p, tt = f(n), f(p), ts(t)
        if n is None or p is None or n <= 0 or side not in ("yes", "no") or tt is None or tt >= cut:
            continue
        R.append((tt, n, p, side))
    R.sort(key=lambda r: -r[0])          # newest first
    return R


def mark(R, cut):
    """(C, oldest time used) from the newest trades, or None."""
    n = v = 0.0
    for tt, k, p, _ in R:
        if tt < cut - MARK_WIN:
            return None
        n += k
        v += k * p
        if n >= MARK_N:
            return v / n, tt
    return None


def game_rows(x, g):
    cut = ts(g["c"]) - GAME_H
    R = clean(x["pre"], cut)
    m = mark(R, cut)
    if m is None:
        return None, None
    C, t0 = m
    y = 1.0 if g["r"] == "yes" else 0.0
    rows = []
    for tt, n, p, side in R:
        if tt >= t0:
            continue
        mk = n * (p - C) if side == "yes" else n * (C - p)
        st = n * (p - y) if side == "yes" else n * (y - p)
        fee = math.ceil(round(0.0175 * n * p * (1 - p) * 100, 6)) / 100
        rows.append(dict(n=n, p=p, side=side, mk=mk, st=st, fee=fee, age=t0 - tt))
    return C, rows


def summ(v, contracts):
    if not v:
        return dict(games=0)
    h = len(v) // 2
    return dict(games=len(v), contracts=round(contracts), usd=round(sum(v), 2),
                per_contract_c=round(100 * sum(v) / contracts, 3) if contracts else None,
                mean_game=round(sum(v) / len(v), 3), t=tstat(v), half1=round(sum(v[:h]), 2), half2=round(sum(v[h:]), 2))


def agg(GR, val, pick=lambda r: True):
    per, n = [], 0.0
    for g, C, rows in GR:
        rr = [r for r in rows if pick(r)]
        if not rr:
            continue
        per.append(sum(val(r) for r in rr))
        n += sum(r["n"] for r in rr)
    return summ(per, n)


def universe(G, T):
    GR, dropped, capped = [], 0, 0
    for g in sorted(G, key=lambda g: g["c"]):
        x = T.get(g["t"])
        if not x:
            continue
        capped += bool(x.get("pre_cap"))
        C, rows = game_rows(x, g)
        if C is None:
            dropped += 1
            continue
        GR.append((g, C, rows))
    return GR, dropped, capped


def block(G, T):
    GR, dropped, capped = universe(G, T)
    net = lambda r: r["mk"] - r["fee"]
    out = dict(games_listed=len(G), fetched=sum(1 for g in G if g["t"] in T), dropped_no_close=dropped,
               pre_capped=capped, kept=len(GR))
    out["markout_net"] = agg(GR, net)
    out["markout_gross"] = agg(GR, lambda r: r["mk"])
    out["settlement_gross"] = agg(GR, lambda r: r["st"])
    cal = [(1.0 if g["r"] == "yes" else 0.0) - C for g, C, _ in GR]
    out["calibration"] = dict(games=len(cal), mean_result_minus_close=round(sum(cal) / len(cal), 4) if cal else None,
                              t=tstat(cal), by_close_band={})
    for a, b in ((0, 0.2), (0.2, 0.4), (0.4, 0.6), (0.6, 0.8), (0.8, 1.01)):
        z = [(1.0 if g["r"] == "yes" else 0.0, C) for g, C, _ in GR if a <= C < b]
        if z:
            out["calibration"]["by_close_band"][f"{a:.1f}-{b:.1f}"] = dict(
                games=len(z), mean_close=round(sum(c for _, c in z) / len(z), 4), yes_rate=round(sum(y for y, _ in z) / len(z), 4))
    out["by_league"] = {s: agg([x for x in GR if x[0]["s"] == s], net) for s in SERIES}
    bands = ((0, 0.2), (0.2, 0.4), (0.4, 0.6), (0.6, 0.8), (0.8, 1.01))
    out["by_band_side"] = {f"{a:.1f}-{b:.1f} taker {sd}": agg(GR, net, lambda r, a=a, b=b, sd=sd: a <= r["p"] < b and r["side"] == sd)
                           for a, b in bands for sd in ("yes", "no")}
    out["by_size"] = {nm: agg(GR, net, lambda r, a=a, b=b: a <= r["n"] < b)
                      for nm, a, b in (("<100", 0, 100), ("100-999", 100, 1000), ("1000+", 1000, 1e18))}
    out["by_age"] = {nm: agg(GR, net, lambda r, a=a, b=b: a <= r["age"] < b)
                     for nm, a, b in (("<1h", 0, 3600), ("1-24h", 3600, 86400), (">24h", 86400, 1e18))}
    return out


def run():
    GA = json.loads((DATA / "games.json").read_text())
    rep = dict(declared="kbot/sports_clv.py docstring")
    rep["A"] = block(GA, read_done(DATA))
    s, n = rep["A"]["markout_net"], rep["A"]["kept"]
    rep["verdict"] = "PASS" if (n >= 300 and s.get("mean_game", 0) > 0 and (s.get("t") or 0) >= 2 and s.get("half1", 0) > 0
                                and s.get("half2", 0) > 0 and (s.get("per_contract_c") or 0) >= 0.5) else "FAIL"
    GB = json.loads((B_DATA / "games.json").read_text())
    rep["B_secondary"] = block(GB, read_done(B_DATA))
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(rep, indent=1))
    print(json.dumps(rep, indent=1))


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["list", "fetch", "refetch", "run"])
    ap.add_argument("--part", default="0/1")
    a = ap.parse_args(argv)
    if a.cmd == "list":
        lst()
    elif a.cmd in ("fetch", "refetch"):
        i, n = map(int, a.part.split("/"))
        fetch(i, n, refetch=a.cmd == "refetch")
    else:
        run()


if __name__ == "__main__":
    main()
