"""Would a simple combo quoter have made money? Paper replay of Kalshi combo (parlay) fills.

Declared 2026-12-08 (time: the git commit that adds this file), before any combo trade,
leg price or result below was downloaded. Seen before declaring: kbot.mve_study's result
(sellers of combos kept 10.7% of $4.19B, Nov 1 - Dec 5 2026; its 2,000-combo trade sample
in aggregate) and the fields of one combo market (mve_selected_legs: each leg's event,
market and side). This sample is drawn with a different hash salt, so it is new.

Question: kbot.mve_study measured what combo sellers as a group earned. It does not say
whether a newcomer could earn it: a quoter wins only the requests it prices lowest, and
those are the ones it underprices (winner's curse). This replays real fills against a
plain pricer to see what it would have won and earned. Paper only: quoting combos needs
Kalshi API access and is the account owner's decision.

Data (Kalshi API): the listing of kbot.mve_study (data/mve_study, settled combos with
volume, close Nov 1 - Dec 5 2026, series KXMVECROSSCATEGORY and KXMVECROSSCATEGORY0...).
Sample: the 5,000 combos with a last price whose sha1("mve_quote:" + ticker) is smallest.
Per combo: its market record (legs, sides, result) and all its trades (time, contracts,
YES price, taker side). Per leg market: hourly candles (YES bid/ask at the close) from 3 h
before the combo's first trade to its last trade.

Pricer, per trade at time t (taker bought YES only; taker_side "no" fills, where a maker
bought YES, are skipped): each leg's probability = mid of the latest hourly candle with
end <= t and > t - 3 h with a YES bid and ask (ask > bid); a NO leg uses 1 - mid. If any
leg has no such candle the trade is skipped. fair = product over legs (legs treated as
independent). Quote q = fair x (1 + m), rounded up to the cent, clipped to [1c, 99c].
Won: q < trade price (we would have been the cheapest offer; we sell YES at q), or half
the contracts when q = trade price (tie). P&L per won contract = q - payoff (1 if the
combo settled YES); no maker fee (context below adds one).

Books: "independent", no two legs on the same game (game = the event ticker after its
series prefix, e.g. 26DEC02STANTXAM); "same_game", the rest (context: a product price
ignores the correlation of same-game legs, so it is expected to lose there).

Test: book "independent", m = 25%. P&L summed per combo close date (UTC). PASS only if at
least 20 dates, at least 500 won trades, mean per date > 0, t >= 2 over dates, and both
halves of the dates (in order) > 0.
Reported: m = 10%, 50%, 100% for both books; share of taker-YES contracts won; margin
(P&L / premium collected); by YES price band and by number of legs; skipped trades; the
test with a maker fee of 0.0175 x q x (1 - q) a contract (Kalshi's maker rate on series
that charge one; whether combos do is not known here).

Fetch note: the leg-candle step was split into two parts (dbb0a57, 10:39 UTC, before any
leg was fetched; fetch only, rules unchanged). Combos 10:00-10:37 UTC, legs 10:39-12:24.
Coverage: 5,000 combos (all with legs and trades; 9,240 trades), 29,316 leg markets, all
fetched, 29,259 with candles.

RESULT (first and only run, 2026-12-08 12:25 UTC): FAIL. A plain quoter loses, at every
markup, although combo sellers as a group earned 10.7% (kbot.mve_study): it wins only the
requests it prices below everyone else, and those are the ones it underprices.
* Test (independent legs, m = 25%): 3,898 taker-YES trades priced (733 skipped for a
  missing leg quote, all books), 961 won (7.1% of contracts), premium $18,497, P&L -$9,520
  (margin -51%); by date -$272 a day, t -1.40, halves -$1,749 / -$7,771, 18 of 35 dates up.
  With a maker fee: -$9,747.
* Other markups, independent: 10% -$2,243 (-7% of premium, t -0.23), 50% -$5,196 (-39%),
  100% -$4,396 (-49%). Same-game combos lose more: -34% to -103% of premium.
* Independent, m = 25%, by YES price: 0-2c +$464 (all won at the 1c floor, none hit),
  2-5c +$635, 5-10c +$223, 10-25c -$4,527, 25-50c -$4,350, 50c+ -$1,965. Positive only on
  the cheapest combos, the band where sellers' margin is largest; a few hundred dollars
  on a few hundred trades, found after the run, so not a result.
* Caveat: leg prices are hourly candle mids up to 3 h old; a live quoter would use fresher
  prices, and in-game legs move fast. That penalizes this replay, but the pattern (losses
  concentrated where the quoter wins, worst on correlated same-game combos) is the
  winner's curse, which fresher prices alone do not remove.

  python -m kbot.mve_quote combos      # sample + market records + trades
  python -m kbot.mve_quote legs --part 0/2   # leg candles (and --part 1/2)
  python -m kbot.mve_quote run         # writes reports/mve_quote.json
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
from datetime import datetime, timezone
from pathlib import Path

from .kalshi_nothing import Quick, log
from .mve_study import rows
from .weather_data import f

DATA = Path("data/mve_quote")
REPORT = Path("reports/mve_quote.json")
N = 5000
M_TEST = 0.25
MS = (0.10, 0.25, 0.50, 1.00)
H = 3600
BANDS = [(0, 0.02), (0.02, 0.05), (0.05, 0.10), (0.10, 0.25), (0.25, 0.50), (0.50, 1.01)]


def ts(s):
    if not s:
        return None
    s = s.replace("Z", "+00:00")
    if "." in s:
        a, b = s.split(".", 1)
        tz = b[b.find("+"):] if "+" in b else ""
        s = a + tz
    return datetime.fromisoformat(s).timestamp()


def key(t):
    return int(hashlib.sha1(("mve_quote:" + t).encode()).hexdigest()[:15], 16)


def sample():
    return [m for _, _, m in heapq.nsmallest(N, ((key(m["t"]), m["t"], m) for m in rows() if m["p"] is not None),
                                             key=lambda x: (x[0], x[1]))]


def read(pattern):
    out = {}
    for fp in sorted(DATA.glob(pattern)):
        try:
            with gzip.open(fp, "rt") as fh:
                for line in fh:
                    try:
                        x = json.loads(line)
                    except ValueError:
                        continue
                    out[x["t"]] = x
        except (EOFError, OSError):
            pass
    return out


def combos():
    DATA.mkdir(parents=True, exist_ok=True)
    S = sample()
    done = read("combos_*.jsonl.gz")
    todo = [m for m in S if m["t"] not in done]
    log(f"sample {len(S)}; {len(todo)} to fetch")
    cl = Quick(0.2)
    with gzip.open(DATA / f"combos_{int(time.time())}.jsonl.gz", "wt") as fh:
        for i, m in enumerate(todo):
            rec = {}
            for path in (f"markets/{m['t']}", f"historical/markets/{m['t']}"):
                rec = (cl.get(path, {}) or {}).get("market") or {}
                if rec:
                    break
            tr = []
            for path in ("markets/trades", "historical/trades"):
                cursor = None
                for _ in range(100):
                    p = {"ticker": m["t"], "limit": 1000}
                    if cursor:
                        p["cursor"] = cursor
                    r = cl.get(path, p) or {}
                    tt = r.get("trades") or []
                    tr += [(ts(x.get("created_time")), f(x.get("count_fp")), f(x.get("yes_price_dollars")), x.get("taker_side"))
                           for x in tt]
                    cursor = r.get("cursor")
                    if not cursor or not tt:
                        break
                if tr:
                    break
            fh.write(json.dumps(dict(t=m["t"], s=m["s"], c=m["c"], result=rec.get("result") or m.get("r"),
                                     legs=rec.get("mve_selected_legs") or [], trades=tr)) + "\n")
            if (i + 1) % 200 == 0:
                fh.flush()
                log(f"combos {i + 1}/{len(todo)}")
    log("combos done")


def leg_windows(C):
    W = {}
    for x in C.values():
        tt = [t for t, *_ in x["trades"] if t]
        if not tt:
            continue
        a, b = min(tt) - H, max(tt)
        for lg in x["legs"]:
            k = lg.get("market_ticker")
            if not k:
                continue
            s = (lg.get("event_ticker") or k).split("-")[0]
            w = W.get(k)
            W[k] = (s, min(a, w[1]) if w else a, max(b, w[2]) if w else b)
    return W


def legs(part=0, parts=1):
    C = read("combos_*.jsonl.gz")
    W = leg_windows(C)
    done = read("legs_*.jsonl.gz")
    todo = [k for i, k in enumerate(sorted(W)) if i % parts == part and k not in done]
    log(f"{len(W)} leg markets; part {part}/{parts}: {len(todo)} to fetch")
    cl = Quick(0.2)
    g = lambda o: f((o or {}).get("close_dollars", (o or {}).get("close")))
    with gzip.open(DATA / f"legs_{int(time.time())}_{part}.jsonl.gz", "wt") as fh:
        for i, k in enumerate(todo):
            s, a, b = W[k]
            a, b = int(a - 3 * H), int(b + H)
            rows_ = []
            for path in (f"series/{s}/markets/{k}/candlesticks", f"historical/markets/{k}/candlesticks"):
                # the API caps a request's span; walk it in 4-day pieces
                rows_ = []
                lo = a
                while lo < b:
                    hi = min(b, lo + 4 * 86400)
                    d = cl.get(path, {"start_ts": lo, "end_ts": hi, "period_interval": 60}) or {}
                    rows_ += [[int(c["end_period_ts"]), g(c.get("yes_bid")), g(c.get("yes_ask"))] for c in d.get("candlesticks") or []]
                    lo = hi
                if rows_:
                    break
            fh.write(json.dumps(dict(t=k, candles=rows_)) + "\n")
            if (i + 1) % 500 == 0:
                fh.flush()
                log(f"legs part {part}: {i + 1}/{len(todo)}")
    log(f"legs part {part} done")


def game(ev):
    return ev.split("-", 1)[1] if ev and "-" in ev else ev


def leg_p(L, k, side, t):
    best = None
    for e, b, a in L.get(k) or []:
        if t - 3 * H < e <= t and b is not None and a is not None and a > b:
            if best is None or e > best[0]:
                best = (e, b, a)
    if not best:
        return None
    mid = (best[1] + best[2]) / 2
    return mid if side == "yes" else 1 - mid


def replay(C, L, m, fee=False):
    out = []   # one row per taker-YES trade: book, date, legs, price, contracts, won contracts, pnl, premium
    skipped = 0
    for x in C.values():
        if x.get("result") not in ("yes", "no") or not x["legs"]:
            continue
        gs = [game(lg.get("event_ticker")) for lg in x["legs"]]
        book = "independent" if len(set(gs)) == len(gs) else "same_game"
        y = 1.0 if x["result"] == "yes" else 0.0
        date = (x.get("c") or "")[:10]
        for t, n, p, side in x["trades"]:
            if side != "yes" or t is None or n is None or p is None:
                continue
            ps = [leg_p(L, lg.get("market_ticker"), lg.get("side"), t) for lg in x["legs"]]
            if any(v is None for v in ps):
                skipped += 1
                continue
            fair = math.prod(ps)
            q = min(0.99, max(0.01, math.ceil(round(fair * (1 + m) * 100, 6)) / 100))
            w = n if q < p - 1e-9 else (n / 2 if abs(q - p) < 1e-9 else 0.0)
            fe = 0.0175 * q * (1 - q) if fee else 0.0
            out.append(dict(book=book, date=date, legs=len(x["legs"]), p=p, n=n, won=w, pnl=w * (q - y - fe), prem=w * q,
                            fair=fair))
    return out, skipped


def tstat(v):
    if len(v) < 2:
        return None
    mu = sum(v) / len(v)
    sd = math.sqrt(sum((a - mu) ** 2 for a in v) / (len(v) - 1))
    return round(mu / sd * math.sqrt(len(v)), 2) if sd else None


def summ(R):
    if not R:
        return {"trades": 0}
    by = defaultdict(float)
    for r in R:
        by[r["date"]] += r["pnl"]
    ds = sorted(by)
    v = [by[d] for d in ds]
    h = len(v) // 2
    won = [r for r in R if r["won"] > 0]
    prem = sum(r["prem"] for r in R)
    return dict(trades=len(R), won_trades=len(won), contracts=round(sum(r["n"] for r in R)),
                won_contracts=round(sum(r["won"] for r in R)), share_won=round(sum(r["won"] for r in R) / max(1e-9, sum(r["n"] for r in R)), 4),
                pnl=round(sum(v), 2), premium=round(prem, 2), margin=round(sum(v) / prem, 4) if prem else None,
                dates=len(v), mean_per_date=round(sum(v) / len(v), 2), t_dates=tstat(v),
                half1=round(sum(v[:h]), 2), half2=round(sum(v[h:]), 2), dates_up=sum(a > 0 for a in v))


def run():
    C = read("combos_*.jsonl.gz")
    Lr = read("legs_*.jsonl.gz")
    L = {k: x["candles"] for k, x in Lr.items()}
    res, skips = {}, {}
    for m in MS:
        R, sk = replay(C, L, m)
        skips[m] = sk
        for b in ("independent", "same_game"):
            res[f"{b}_m{int(m * 100)}"] = summ([r for r in R if r["book"] == b])
    R, _ = replay(C, L, M_TEST)
    T = res[f"independent_m{int(M_TEST * 100)}"]
    ok = T.get("trades", 0) > 0 and T["dates"] >= 20 and T["won_trades"] >= 500 and T["mean_per_date"] > 0 \
        and (T["t_dates"] or 0) >= 2 and T["half1"] > 0 and T["half2"] > 0
    ind = [r for r in R if r["book"] == "independent"]
    band = {f"{lo:.2f}-{hi:.2f}": summ([r for r in ind if lo <= r["p"] < hi]) for lo, hi in BANDS}
    nlegs = {k: summ([r for r in ind if (r["legs"] if r["legs"] < 6 else 6) == k]) for k in range(2, 7)}
    Rf, _ = replay(C, L, M_TEST, fee=True)
    rep = dict(declared="kbot/mve_quote.py docstring", combos=len(C), leg_markets=len(L),
               combos_with_legs=sum(1 for x in C.values() if x["legs"]), test=T, verdict="PASS" if ok else "FAIL",
               all_books=res, skipped_trades=skips, independent_by_price=band, independent_by_legs_6plus=nlegs,
               test_with_maker_fee=summ([r for r in Rf if r["book"] == "independent"]))
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(rep, indent=1, default=str))
    print(json.dumps(rep, indent=1, default=str)[:9000])


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["combos", "legs", "run"])
    ap.add_argument("--part", default="0/1")
    a = ap.parse_args(argv)
    if a.cmd == "legs":
        i, n = map(int, a.part.split("/"))
        legs(i, n)
    else:
        {"combos": combos, "run": run}[a.cmd]()


if __name__ == "__main__":
    main()
