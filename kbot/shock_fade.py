"""Do sharp one-order jumps in slow Kalshi markets snap back? (fade vs follow)

Declared 2026-12-09 08:46 UTC (commit ecc9c24), before any trade or quote of this test was downloaded.
Sports is left out: fading sharp in-game moves already failed (`sports_fade`, -5.8c a
contract, t -24.7). The question here is the slow markets: politics, elections,
economics, entertainment, mentions, weather, crypto/financial markets open for days.

Universe (`list`): Kalshi's settled yes/no markets in `data/allk/markets.jsonl.gz`
(`all_mass`'s listing of markets closing Oct 6 - Dec 4 2026) that
* close on or after 2026-10-10 00:00 UTC (settled after Kalshi's Oct 6 archive cutoff),
* were open at least 2 days (close - open), traded at least 1,000 contracts,
* are not combos (KXMVE*) and whose series is not in category Sports (`data/allk/series.json`).
At most 30 markets a series (lowest sha1 of the ticker), then the 6,000 with the lowest
sha1("shock:" + ticker).

Trades (`fetch --part i --parts 2`): markets/trades by ticker, newest first, at most 30
pages of 1,000, only trades created on or after 2026-10-07 00:00 UTC (historical/trades if
the live endpoint returns none).

Shocks (`run`, per market, oldest trade first):
* A burst is a run of consecutive trades with the same taker side, each within 2 s of
  the previous one (one order walking the book arrives as several trades).
* P0 = YES price of the last trade before the burst, which must be at most 6 h older than
  the burst's first trade, and 0.05 <= P0 <= 0.95. P1 = YES price of the burst's last trade.
* Shock up: taker side yes and P1 - P0 >= 8c. Shock down: taker side no and P0 - P1 >= 8c.
* The burst must end at least 6 h before the market's close (moves at the end are mostly
  the outcome becoming known) and at least 24 h after the previous counted shock in the
  same market (at most one shock a market a day).

Quotes (`candles`): 1-minute candlesticks (series/{s}/markets/{t}/candlesticks) from the
burst's end - 6 h to + 2 h. The book at time T is the close of the last candle ending at
or before T (Kalshi returns a candle only for minutes where something changed).

Trades of the test, 10 contracts, held to settlement, taker fee ceil(0.07 n p (1-p)):
* fade: at T = burst end + 60 s, buy the side the burst sold: after a shock up buy NO at
  1 - yes_bid, after a shock down buy YES at yes_ask.
* follow: at the same T buy the burst's side: YES at yes_ask after a shock up, NO at
  1 - yes_bid after a shock down.
Skipped (and counted): no quote at T, spread above 15c, entry price outside 3c-97c.

Verdict, for fade and for follow separately: P&L per event (summed over its markets'
shocks), t = mean / standard error over events >= 2.5 (two looks), positive in both
halves (shocks before / after the median burst time), at least 150 events. Reported
too, not part of the verdict: per-contract mean, by category, shock size (8-15c, 15-30c,
30c+), P0 band, and the 60-minute markout (mid at T + 60 min minus entry).

RESULT (fetched 08:47-09:57 UTC, run once 10:00 UTC 2026-12-09): FAIL, both ways.
6,000 markets, 6,148 shocks in 2,921 of them; 2,577 skipped for a spread above 15c.
* fade: 3,524 trades, 1,177 events, -$1,935 on 10-lots, -5.49c a contract, t -7.55,
  halves -$1,000 / -$935; 60-minute markout -4.07c. Negative in every category but
  Crypto (+0.1c), every move size and every P0 band.
* follow: 3,298 trades, 1,117 events, -$1,694, -5.13c, t -6.66, halves -$798 / -$896;
  markout -3.69c.
Checked afterwards (descriptive, not part of the rule): at T (60 s after the burst) the
mid keeps a median 61% of the move (mean 68%), and an hour later 62% (71%): what snaps
back does so within the minute, as the book refills behind one order that walked it,
and after that the price neither reverts nor continues. The median spread at T is 8c,
so a taker at T pays the half-spread and the fee in either direction and nothing else
moves. Only a resting order already in the book when the burst hits could catch the
snap-back, which is the maker side (and its adverse selection) tested elsewhere.

  python -m kbot.shock_fade list
  python -m kbot.shock_fade fetch --part 0 --parts 2   (and --part 1)
  python -m kbot.shock_fade candles
  python -m kbot.shock_fade run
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

from .kalshi_nothing import Quick
from .strategy import taker_fee

DATA = Path("data/shock_fade")
LO_CLOSE = int(datetime(2026, 10, 10, tzinfo=timezone.utc).timestamp())
MIN_TS = int(datetime(2026, 10, 7, tzinfo=timezone.utc).timestamp())
MIN_LIFE, MIN_VOL, PER_SERIES, N = 2 * 86400, 1000, 30, 6000
PAGES = 30
GAP, SHOCK, P0_AGE, END_GAP, SPACING = 2.0, 0.08, 6 * 3600, 6 * 3600, 24 * 3600
LAG, MAX_SPREAD, QTY = 60, 0.15, 10


def log(s):
    print(f"{datetime.now(timezone.utc).isoformat(timespec='seconds')} {s}", flush=True)


def h(s):
    return hashlib.sha1(s.encode()).hexdigest()


def ts(iso):
    try:
        return datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()
    except (AttributeError, ValueError):
        return None


def f(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------- list
def cmd_list():
    DATA.mkdir(parents=True, exist_ok=True)
    cat = json.loads(Path("data/allk/series.json").read_text())
    by = defaultdict(list)
    with gzip.open("data/allk/markets.jsonl.gz", "rt") as fh:
        for line in fh:
            m = json.loads(line)
            s = m["series"]
            if s.startswith("KXMVE") or cat.get(s) == "Sports" or m.get("result") not in ("yes", "no"):
                continue
            if m["close_ts"] < LO_CLOSE or m["close_ts"] - m["open_ts"] < MIN_LIFE or (m.get("volume") or 0) < MIN_VOL:
                continue
            by[s].append(m)
    pool = []
    for s, ms in by.items():
        pool += sorted(ms, key=lambda m: h(m["ticker"]))[:PER_SERIES]
    pick = sorted(pool, key=lambda m: h("shock:" + m["ticker"]))[:N]
    for m in pick:
        m["category"] = cat.get(m["series"], "?")
    (DATA / "markets.json").write_text(json.dumps(pick))
    log(f"list: {len(pool)} eligible in {len(by)} series, kept {len(pick)}")


# ---------------------------------------------------------------- fetch
def done_tickers(pattern):
    have = set()
    for fp in sorted(DATA.glob(pattern)):
        try:
            with gzip.open(fp, "rt") as fh:
                for line in fh:
                    try:
                        have.add(json.loads(line)["t"])
                    except (ValueError, KeyError):
                        pass
        except (EOFError, OSError):
            continue
    return have


def pages(cl, path, ticker):
    tr, cur = [], None
    for _ in range(PAGES):
        p = dict(ticker=ticker, limit=1000, min_ts=MIN_TS)
        if cur:
            p["cursor"] = cur
        r = cl.get(path, p) or {}
        tt = r.get("trades") or []
        tr += [(x.get("created_time"), x.get("count_fp"), x.get("yes_price_dollars"), x.get("taker_side")) for x in tt]
        cur = r.get("cursor")
        if not cur or not tt:
            return tr, False
    return tr, True


def cmd_fetch(part, parts):
    M = json.loads((DATA / "markets.json").read_text())
    have = done_tickers("trades_*.jsonl.gz")
    todo = [m for i, m in enumerate(M) if i % parts == part and m["ticker"] not in have]
    log(f"part {part}/{parts}: {len(todo)} markets to fetch")
    cl = Quick(0.2)
    with gzip.open(DATA / f"trades_{int(time.time())}_{part}.jsonl.gz", "wt") as fh:
        for i, m in enumerate(todo):
            tr, cap = pages(cl, "markets/trades", m["ticker"])
            if not tr:
                tr, cap = pages(cl, "historical/trades", m["ticker"])
            fh.write(json.dumps(dict(t=m["ticker"], trades=tr, cap=cap)) + "\n")
            if (i + 1) % 50 == 0:
                fh.flush()
                log(f"part {part}: {i + 1}/{len(todo)}")
    log(f"part {part} done")


def load_trades():
    out = {}
    for fp in sorted(DATA.glob("trades_*.jsonl.gz")):
        try:
            with gzip.open(fp, "rt") as fh:
                for line in fh:
                    try:
                        x = json.loads(line)
                    except ValueError:
                        continue
                    R = []
                    for t, n, p, side in x["trades"]:
                        t, n, p = ts(t), f(n), f(p)
                        if t is None or n is None or p is None or n <= 0 or side not in ("yes", "no"):
                            continue
                        R.append((t, n, p, side))
                    R.sort(key=lambda r: r[0])
                    out[x["t"]] = R
        except (EOFError, OSError):
            continue
    return out


# ---------------------------------------------------------------- shocks
def shocks(m, R):
    """Shocks of one market by the declared rule: dicts with burst end time, side, P0, P1."""
    out, last_end, i = [], None, 0
    close = m["close_ts"]
    while i < len(R):
        j = i
        while j + 1 < len(R) and R[j + 1][3] == R[i][3] and R[j + 1][0] - R[j][0] <= GAP:
            j += 1
        if i > 0:
            t0, p0 = R[i - 1][0], R[i - 1][2]
            start, end, p1, side = R[i][0], R[j][0], R[j][2], R[i][3]
            move = p1 - p0 if side == "yes" else p0 - p1
            if (start - t0 <= P0_AGE and 0.05 <= p0 <= 0.95 and move >= SHOCK - 1e-9
                    and end <= close - END_GAP and (last_end is None or start - last_end >= SPACING)):
                out.append(dict(t=m["ticker"], end=end, side=side, p0=p0, p1=p1,
                                size=sum(r[1] for r in R[i:j + 1])))
                last_end = end
        i = j + 1
    return out


def all_shocks():
    M = {m["ticker"]: m for m in json.loads((DATA / "markets.json").read_text())}
    T = load_trades()
    S = []
    for tk, R in T.items():
        if tk in M:
            S += shocks(M[tk], R)
    return M, T, S


# ---------------------------------------------------------------- candles
def cmd_candles():
    M, T, S = all_shocks()
    have = done_tickers("candles_*.jsonl.gz")
    key = lambda s: f"{s['t']}@{int(s['end'])}"
    todo = [s for s in S if key(s) not in have]
    log(f"{len(S)} shocks in {len({s['t'] for s in S})} markets of {len(T)} fetched; {len(todo)} to fetch")
    cl = Quick(0.2)
    with gzip.open(DATA / f"candles_{int(time.time())}.jsonl.gz", "wt") as fh:
        for i, s in enumerate(todo):
            m = M[s["t"]]
            p = dict(start_ts=int(s["end"]) - 6 * 3600, end_ts=int(s["end"]) + 2 * 3600, period_interval=1)
            r = cl.get(f"series/{m['series']}/markets/{m['ticker']}/candlesticks", p) or {}
            cs = []
            for c in r.get("candlesticks") or []:
                yb, ya = c.get("yes_bid") or {}, c.get("yes_ask") or {}
                cs.append([int(c["end_period_ts"]), f(yb.get("close_dollars")), f(ya.get("close_dollars"))])
            fh.write(json.dumps(dict(t=key(s), c=cs)) + "\n")
            if (i + 1) % 100 == 0:
                fh.flush()
                log(f"candles {i + 1}/{len(todo)}")
    log("candles done")


def load_candles():
    out = {}
    for fp in sorted(DATA.glob("candles_*.jsonl.gz")):
        try:
            with gzip.open(fp, "rt") as fh:
                for line in fh:
                    try:
                        x = json.loads(line)
                        out[x["t"]] = sorted(x["c"])
                    except (ValueError, KeyError):
                        pass
        except (EOFError, OSError):
            continue
    return out


def book(cs, T):
    q = None
    for e, b, a in cs:
        if e > T:
            break
        q = (b or 0.0, a if a is not None else 1.0)
    return q


# ---------------------------------------------------------------- run
def tstat(xs):
    n = len(xs)
    if n < 2:
        return float("nan")
    mu = sum(xs) / n
    sd = math.sqrt(sum((x - mu) ** 2 for x in xs) / (n - 1))
    return mu / (sd / math.sqrt(n)) if sd > 0 else float("nan")


def cmd_run():
    M, T, S = all_shocks()
    C = load_candles()
    trades, skip = [], defaultdict(int)
    for s in S:
        cs = C.get(f"{s['t']}@{int(s['end'])}")
        if cs is None:
            skip["no candles fetched"] += 1
            continue
        Tm = s["end"] + LAG
        q = book(cs, Tm)
        if q is None:
            skip["no quote at T"] += 1
            continue
        b, a = q
        if a - b > MAX_SPREAD + 1e-9:
            skip["spread > 15c"] += 1
            continue
        q2 = book(cs, Tm + 3600)
        mid2 = (q2[0] + q2[1]) / 2 if q2 else None
        m = M[s["t"]]
        won_yes = m["result"] == "yes"
        up = s["side"] == "yes"
        for kind in ("fade", "follow"):
            buy_yes = (kind == "follow") == up
            px = a if buy_yes else 1 - b
            if not (0.03 <= px <= 0.97):
                skip[f"{kind}: price outside 3-97c"] += 1
                continue
            fee = taker_fee(px, QTY)
            pnl = (1.0 if buy_yes == won_yes else 0.0) - px - fee
            mk = None if mid2 is None else ((mid2 if buy_yes else 1 - mid2) - px)
            trades.append(dict(kind=kind, t=s["t"], ev=m["event"], cat=m["category"], end=s["end"],
                               move=abs(s["p1"] - s["p0"]), p0=s["p0"], px=px, pnl=pnl, mk=mk, size=s["size"]))
    log(f"shocks {len(S)} in {len({s['t'] for s in S})} markets; skipped {dict(skip)}")
    res = {}
    for kind in ("fade", "follow"):
        X = [x for x in trades if x["kind"] == kind]
        if not X:
            continue
        med = sorted(x["end"] for x in X)[len(X) // 2]
        ev = defaultdict(float)
        for x in X:
            ev[x["ev"]] += x["pnl"] * QTY
        halves = [sum(x["pnl"] * QTY for x in X if (x["end"] < med) == first) for first in (True, False)]
        t = tstat(list(ev.values()))
        mk = [x["mk"] for x in X if x["mk"] is not None]
        ok = t >= 2.5 and min(halves) > 0 and len(ev) >= 150
        res[kind] = dict(trades=len(X), events=len(ev), net_usd=round(sum(ev.values()), 2),
                         per_contract_c=round(100 * sum(x["pnl"] for x in X) / len(X), 2), t_events=round(t, 2),
                         halves_usd=[round(v, 2) for v in halves],
                         markout60_c=round(100 * sum(mk) / len(mk), 2) if mk else None,
                         verdict="PASS" if ok else "FAIL")
        log(f"{kind}: {json.dumps(res[kind])}")

        def group(name, keyf):
            G = defaultdict(list)
            for x in X:
                G[keyf(x)].append(x)
            for k in sorted(G):
                g = G[k]
                e = defaultdict(float)
                for x in g:
                    e[x["ev"]] += x["pnl"] * QTY
                log(f"  {kind} {name} {k}: n {len(g)}, events {len(e)}, {100 * sum(x['pnl'] for x in g) / len(g):+.2f}c, "
                    f"t {tstat(list(e.values())):.2f}")
        group("category", lambda x: x["cat"])
        group("move", lambda x: "8-15c" if x["move"] < 0.15 else "15-30c" if x["move"] < 0.30 else "30c+")
        group("P0", lambda x: "05-20c" if x["p0"] < 0.20 else "20-50c" if x["p0"] < 0.50 else "50-80c" if x["p0"] < 0.80 else "80-95c")
    (DATA / "result.json").write_text(json.dumps(dict(result=res, skipped=skip), indent=1))


def main(argv=None):
    ap = argparse.ArgumentParser(prog="kbot.shock_fade")
    ap.add_argument("cmd", choices=["list", "fetch", "candles", "run"])
    ap.add_argument("--part", type=int, default=0)
    ap.add_argument("--parts", type=int, default=1)
    a = ap.parse_args(argv)
    if a.cmd == "list":
        cmd_list()
    elif a.cmd == "fetch":
        cmd_fetch(a.part, a.parts)
    elif a.cmd == "candles":
        cmd_candles()
    else:
        cmd_run()


if __name__ == "__main__":
    main()
