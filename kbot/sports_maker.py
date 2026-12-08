"""Do makers earn in Kalshi game-winner markets before the game starts? (tape study)

Declared 2026-12-08 (time: the git commit that adds this file), before any trade of these
markets was downloaded for this study. Seen before: kbot.sports_fade's 1-minute candles of
the last 5 h before close of 1,719 games (Oct 6 - Dec 7 2026, the same six series), which
show in-game quotes, not trades or who took them.

Why: most of Kalshi's volume is sports. Elsewhere on Kalshi the resting side (makers) did
not earn at settlement: -$10.5M before rewards in liquidity-program markets (lip_hist),
about +0.1c a contract in BTC 15-minute markets (tape_study). Pre-game sports flow is the
retail side of the favorite-longshot bias; if makers as a class keep a margin there,
quoting at the touch before games is a candidate strategy (a forward test would follow).

Universe: series KXNFLGAME, KXNBAGAME, KXNHLGAME, KXNCAAFGAME, KXNCAAMBGAME, KXMLBGAME;
settled markets (result yes/no) closing 2026-10-06 00:00 to 2026-12-07 00:00 UTC; one
market per game (the ticker that sorts first in its event); at most 300 games per series,
events in SHA-1 order of "sports_maker:" + event ticker.

Data: every trade (markets/trades by ticker) with created time before close - 4 h (the
game has not started: every game in these leagues ends within 4 h of starting, and the
market closes when it ends), at most 50 pages of 1,000; plus, for context only, the
newest 20 pages of trades after close - 4 h (in-game; truncated where longer).

Measure: each trade's maker P&L at settlement, per contract: taker bought YES at p ->
maker sold YES: p - y; taker bought NO (yes price p) -> maker bought YES: y - p. Summed
over contracts, per game.
Test (pre-game, before any maker fee): PASS only if at least 300 games, mean maker P&L per
game > 0, t >= 2 over games, and both halves of the games (close-time order) > 0.
Reported: c per contract; the same less a maker fee of ceil(0.0175 n p (1-p)) cents per
trade (in case one applies); by league; by YES price band of the trade (0-20, 20-40,
40-60, 60-80, 80-100c) and taker side; by trade size (< 100, 100-999, 1000+ contracts);
last 24 h before close - 4 h vs earlier; in-game (truncated, context only); games whose
pre-game fetch hit the 50-page cap.

RESULT (2026-12-08; declared 20:26 UTC, 5370c4d; listed 20:26, trades fetched 20:26-21:29
UTC in two parts, all 1,348 games, 7 hit the 50-page pre-game cap; run once 21:29-21:32
UTC): FAIL. Games kept: NFL 123, NBA 300, NHL 300, NCAAF 300, NCAAMB 300, MLB 25.
* Pre-game makers: 359.6M contracts, +$16.66M, +4.63c a contract, but per game t 1.24
  (halves +$4.81M / +$11.85M). Less a 1.75% maker fee: +4.25c, t 1.14.
* The sum rides on a few huge games: NFL 184M contracts (+4.2c, t 0.67, first half
  -$59k), MLB 25 games (the postseason) 49.6M contracts (+11.5c, t 0.94). By league t is
  0.30-0.94; NBA +1.4c, NCAAMB +1.2c.
* By price band no cell reaches t 1.4 (makers selling YES at 40-60c +8.6c, t 1.33; at
  20-40c -4.3c). By trade size: 1000+ contracts +5.8c (t 1.32), under 100 +3.2c (t 0.91).
* Last 24 h before close - 4 h: +4.7c (t 1.19); earlier +4.2c (t 0.78). In-game
  (truncated to the newest 20,000 trades): +0.25c on 1.88B contracts, t 0.63.
Makers may well keep a margin, but game outcomes swamp it in two months of games; this
cannot be told from zero, and quoting at the touch would sit behind them in the queue.

  python -m kbot.sports_maker list
  python -m kbot.sports_maker fetch --part 0/2      # and 1/2
  python -m kbot.sports_maker run                   # reports/sports_maker.json
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import math
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

from .kalshi_nothing import Quick, log
from .mve_quote import tstat

SERIES = ["KXNFLGAME", "KXNBAGAME", "KXNHLGAME", "KXNCAAFGAME", "KXNCAAMBGAME", "KXMLBGAME"]
LO, HI = "2026-10-06T00:00:00+00:00", "2026-12-07T00:00:00+00:00"
CAP = 300
PRE_PAGES, IN_PAGES = 50, 20
GAME_H = 4 * 3600
DATA = Path("data/sports_maker")
REPORT = Path("reports/sports_maker.json")


def ts(s):
    return datetime.fromisoformat(str(s).replace("Z", "+00:00")).timestamp() if s else None


def key(e):
    return hashlib.sha1(("sports_maker:" + e).encode()).hexdigest()


def lst():
    DATA.mkdir(parents=True, exist_ok=True)
    cl = Quick(0.25)
    out = []
    for s in SERIES:
        ms, cur = [], None
        for _ in range(200):
            p = {"series_ticker": s, "status": "settled", "limit": 1000,
                 "min_close_ts": int(ts(LO)), "max_close_ts": int(ts(HI))}
            if cur:
                p["cursor"] = cur
            d = cl.get("markets", p) or {}
            ms += d.get("markets") or []
            cur = d.get("cursor")
            if not cur:
                break
        by = {}
        for m in ms:
            if m.get("result") not in ("yes", "no"):
                continue
            e = m["event_ticker"]
            if e not in by or m["ticker"] < by[e]["ticker"]:
                by[e] = m
        evs = sorted(by, key=key)[:CAP]
        out += [dict(t=by[e]["ticker"], e=e, s=s, c=by[e]["close_time"], r=by[e]["result"]) for e in evs]
        log(f"list {s}: {len(by)} games, kept {len(evs)}")
    (DATA / "games.json").write_text(json.dumps(out))
    log(f"list: {len(out)} games")


def pages(cl, ticker, n, **kw):
    tr, cur = [], None
    for _ in range(n):
        p = dict(ticker=ticker, limit=1000, **kw)
        if cur:
            p["cursor"] = cur
        r = cl.get("markets/trades", p) or {}
        tt = r.get("trades") or []
        tr += [(x.get("created_time"), x.get("count_fp"), x.get("yes_price_dollars"), x.get("taker_side")) for x in tt]
        cur = r.get("cursor")
        if not cur or not tt:
            return tr, False
    return tr, bool(cur)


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
    G = json.loads((DATA / "games.json").read_text())
    done = read_done()
    todo = [g for i, g in enumerate(G) if i % parts == part and g["t"] not in done]
    log(f"part {part}/{parts}: {len(todo)} games to fetch")
    cl = Quick(0.2)
    with gzip.open(DATA / f"trades_{int(time.time())}_{part}.jsonl.gz", "wt") as fh:
        for i, g in enumerate(todo):
            cut = int(ts(g["c"])) - GAME_H
            pre, pre_cap = pages(cl, g["t"], PRE_PAGES, max_ts=cut)
            ing, in_cap = pages(cl, g["t"], IN_PAGES, min_ts=cut)
            fh.write(json.dumps(dict(t=g["t"], pre=pre, pre_cap=pre_cap, ing=ing, in_cap=in_cap)) + "\n")
            if (i + 1) % 50 == 0:
                fh.flush()
                log(f"part {part}: {i + 1}/{len(todo)}")
    log(f"part {part} done")


def f(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def legs(trades, y, cut=None, lo=None):
    """Maker P&L rows for trades (optionally only created at or after lo / before cut)."""
    R = []
    for t, n, p, side in trades:
        n, p, tt = f(n), f(p), ts(t)
        if n is None or p is None or side not in ("yes", "no") or tt is None:
            continue
        if cut is not None and tt >= cut:
            continue
        if lo is not None and tt < lo:
            continue
        pnl = n * (p - y) if side == "yes" else n * (y - p)
        fee = math.ceil(round(0.0175 * n * p * (1 - p) * 100, 6)) / 100
        R.append(dict(n=n, p=p, side=side, pnl=pnl, fee=fee, tt=tt))
    return R


def summ(per_game, contracts):
    v = [x for x in per_game]
    if not v:
        return dict(games=0)
    h = len(v) // 2
    return dict(games=len(v), contracts=round(contracts), pnl=round(sum(v), 2),
                per_contract_c=round(100 * sum(v) / contracts, 3) if contracts else None,
                mean_game=round(sum(v) / len(v), 2), t=tstat(v), half1=round(sum(v[:h]), 2), half2=round(sum(v[h:]), 2))


def agg(G, T, pick, fee=False):
    per, n = [], 0.0
    for g in G:
        x = T.get(g["t"])
        if not x:
            continue
        rows = pick(g, x)
        if not rows:
            continue
        per.append(sum(r["pnl"] - (r["fee"] if fee else 0) for r in rows))
        n += sum(r["n"] for r in rows)
    return summ(per, n)


def run():
    G = sorted(json.loads((DATA / "games.json").read_text()), key=lambda g: g["c"])
    T = read_done()
    Y = {g["t"]: 1.0 if g["r"] == "yes" else 0.0 for g in G}
    cut = {g["t"]: ts(g["c"]) - GAME_H for g in G}
    pre = lambda g, x: legs(x["pre"], Y[g["t"]], cut=cut[g["t"]])
    rep = dict(declared="kbot/sports_maker.py docstring", games=len(G), fetched=sum(1 for g in G if g["t"] in T),
               pre_capped=sum(1 for g in G if (T.get(g["t"]) or {}).get("pre_cap")))
    rep["pregame"] = agg(G, T, pre)
    s = rep["pregame"]
    rep["verdict"] = "PASS" if (s.get("games", 0) >= 300 and s.get("mean_game", 0) > 0 and (s.get("t") or 0) >= 2
                                and s.get("half1", 0) > 0 and s.get("half2", 0) > 0) else "FAIL"
    rep["pregame_less_maker_fee"] = agg(G, T, pre, fee=True)
    rep["by_league"] = {lg: agg([g for g in G if g["s"] == lg], T, pre) for lg in SERIES}
    bands = ((0, 0.2), (0.2, 0.4), (0.4, 0.6), (0.6, 0.8), (0.8, 1.01))
    rep["by_band_side"] = {f"{a:.1f}-{b:.1f} taker {sd}": agg(G, T, lambda g, x, a=a, b=b, sd=sd: [r for r in pre(g, x) if a <= r["p"] < b and r["side"] == sd])
                           for a, b in bands for sd in ("yes", "no")}
    rep["by_size"] = {nm: agg(G, T, lambda g, x, a=a, b=b: [r for r in pre(g, x) if a <= r["n"] < b])
                      for nm, a, b in (("<100", 0, 100), ("100-999", 100, 1000), ("1000+", 1000, 1e18))}
    rep["last_24h_pregame"] = agg(G, T, lambda g, x: [r for r in pre(g, x) if r["tt"] >= cut[g["t"]] - 86400])
    rep["earlier_pregame"] = agg(G, T, lambda g, x: [r for r in pre(g, x) if r["tt"] < cut[g["t"]] - 86400])
    rep["ingame_truncated"] = agg(G, T, lambda g, x: legs(x["ing"], Y[g["t"]], lo=cut[g["t"]]))
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(rep, indent=1))
    print(json.dumps(rep, indent=1))


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["list", "fetch", "run"])
    ap.add_argument("--part", default="0/1")
    a = ap.parse_args(argv)
    if a.cmd == "list":
        lst()
    elif a.cmd == "fetch":
        i, n = map(int, a.part.split("/"))
        fetch(i, n)
    else:
        run()


if __name__ == "__main__":
    main()
