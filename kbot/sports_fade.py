"""Fading sharp in-game moves in Kalshi game-winner markets.

Declared 2026-12-08 (~00:55 UTC), before any candle, price or outcome of these markets
was downloaded or looked at. Earlier work used game markets only at hourly resolution
(kbot.sports_xv, kbot.all_mass); nothing here has been seen at minute resolution.

Question: live sports markets jump when something happens in the game. If the crowd
overreacts, a sharp one-minute move gives back part of itself in the next minutes. Does
fading it pay after the spread, 1c of slippage on each leg and the taker fee twice?

Universe
* Series KXNFLGAME, KXNBAGAME, KXNHLGAME, KXNCAAFGAME, KXNCAAMBGAME, KXMLBGAME; settled
  markets (result yes/no) closing 2026-10-06 00:00 to 2026-12-07 00:00 UTC, listed by
  markets?series_ticker=..&status=settled&min_close_ts=..&max_close_ts=...
* One market per game (event): the one whose ticker sorts first (the other is its mirror).
* At most 400 games per series, events in SHA-1 order of the event ticker.

Data: 1-minute candles (period_interval 1) from close - 5 h to close: YES bid and YES ask
at each minute's close. A minute is quoted when both exist and ask - bid <= 5c; mid =
(bid + ask) / 2.

Rule (per market, one position at a time; scanning minute by minute)
* Signal at minute t (t and t-1 both quoted, 0.10 <= mid(t) <= 0.90):
  drop: mid(t) - mid(t-1) <= -D  ->  buy YES at ask(t) + 1c;
  jump: mid(t) - mid(t-1) >= +D  ->  buy NO at 1 - bid(t) + 1c.
* Exit at the first quoted minute at or after t + N: sell YES at bid - 1c (NO: at
  1 - ask - 1c), never below 1c; if the market closes first, it settles at its result.
* Kalshi taker fee on entry and exit (kbot.weather_mass.fee_n, 10-contract order).
  After an exit, the next signal can come from the following minute.
* Test: D = 10c, N = 5 minutes. Context only: D in {5, 15}c and N in {2, 10, 30}.

Verdict (D = 10c, N = 5): PASS only if at least 300 trades in at least 100 games, mean
profit per contract > 0, t >= 2 over per-game sums, and both halves (games in close-time
order) > 0. Also printed: by league, by side, the same trades without costs (to show what
the spread and fees take), and the mean mid move from t to t + N after a signal.

Correction: the header says ~00:55 UTC; the declaration was committed at 00:36 UTC (6fd8d24),
before any download. The container restarted during the fetch; the partial candle file was
cut back to its 1,052 readable games and the fetch resumed (no game fetched twice).

Result (2026-12-08 01:20 UTC, first and only run): FAIL. 1,742 games listed, 1,719 with quoted
minutes. D = 10c, N = 5: 4,207 trades in 1,214 games, -5.8c a contract, t -24.7, both halves
negative (-123, -122). Without slippage and fees still -1.0c (crossing the spread twice). After
a signal the mid moves only +0.4c in the fade's favour over 5 minutes: a 10c+ one-minute move
is news, not overreaction. Every league (NFL -5.7c, NBA -4.6c, NHL -6.8c, NCAAF -5.7c, NCAAMB
-6.3c, MLB -3.6c), both sides and every D/N pair (5-15c, 2-30 min) lose 5-7c a contract.

  python -m kbot.sports_fade list
  python -m kbot.sports_fade fetch
  python -m kbot.sports_fade run           # writes reports/sports_fade.json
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

import numpy as np

from .all_mass import Slow
from .crypto_touch import get_once
from .weather_data import f
from .weather_mass import fee_n

DATA = Path("data/sports_fade")
OUT = Path("reports/sports_fade.json")
SERIES = ["KXNFLGAME", "KXNBAGAME", "KXNHLGAME", "KXNCAAFGAME", "KXNCAAMBGAME", "KXMLBGAME"]
T0 = int(datetime(2026, 10, 6, tzinfo=timezone.utc).timestamp())
T1 = int(datetime(2026, 12, 7, tzinfo=timezone.utc).timestamp())
MAX_GAMES = 400
WIN = 5 * 3600
D_TEST, N_TEST = 0.10, 5


def ts(s):
    return int(datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp())


def log(s):
    print(f"{datetime.now(timezone.utc).isoformat(timespec='seconds')} {s}", flush=True)


def list_games():
    DATA.mkdir(parents=True, exist_ok=True)
    cl = Slow(0.2)
    rows = []
    for s in SERIES:
        got, cursor = {}, None
        while True:
            p = {"series_ticker": s, "status": "settled", "min_close_ts": T0, "max_close_ts": T1, "limit": 1000}
            if cursor:
                p["cursor"] = cursor
            d = cl.get("markets", p) or {}
            for m in d.get("markets") or []:
                if m.get("result") in ("yes", "no"):
                    got[m["ticker"]] = m
            cursor = d.get("cursor")
            if not cursor or not d.get("markets"):
                break
        by_e = defaultdict(list)
        for m in got.values():
            by_e[m["event_ticker"]].append(m)
        evs = sorted(by_e, key=lambda e: hashlib.sha1(e.encode()).hexdigest())[:MAX_GAMES]
        for e in evs:
            m = sorted(by_e[e], key=lambda x: x["ticker"])[0]
            rows.append(dict(ticker=m["ticker"], event=e, series=s, close_ts=ts(m["close_time"]), result=m["result"]))
        log(f"  {s}: {len(got)} settled markets, {len(by_e)} games, {len(evs)} taken")
    with gzip.open(DATA / "games.jsonl.gz", "wt") as fh:
        for r in rows:
            fh.write(json.dumps(r) + "\n")
    log(f"{len(rows)} games listed")


def games():
    with gzip.open(DATA / "games.jsonl.gz", "rt") as fh:
        return [json.loads(l) for l in fh if l.strip()]


def fetch():
    gs = games()
    fp = DATA / "candles.jsonl.gz"
    done = set()
    if fp.exists():
        try:
            with gzip.open(fp, "rt") as fh:
                for l in fh:
                    done.add(json.loads(l)["ticker"])
        except (EOFError, OSError, ValueError):
            pass
    todo = [g for g in gs if g["ticker"] not in done]
    log(f"{len(gs)} games, {len(done)} saved, {len(todo)} to fetch")
    cl = Slow(0.25)
    t0 = time.time()
    with gzip.open(fp, "at") as fh:
        for i, g in enumerate(todo):
            d = get_once(cl, f"series/{g['series']}/markets/{g['ticker']}/candlesticks",
                         {"start_ts": g["close_ts"] - WIN, "end_ts": g["close_ts"], "period_interval": 1}) or {}
            rows = []
            for c in d.get("candlesticks") or []:
                yb, ya = c.get("yes_bid") or {}, c.get("yes_ask") or {}
                rows.append([int(c["end_period_ts"]), f(yb.get("close_dollars", yb.get("close"))),
                             f(ya.get("close_dollars", ya.get("close")))])
            fh.write(json.dumps(dict(ticker=g["ticker"], candles=rows)) + "\n")
            if i % 200 == 0:
                fh.flush()
                log(f"  {i}/{len(todo)} ({time.time() - t0:.0f}s)")
    log(f"done ({time.time() - t0:.0f}s)")


def quoted(c):
    t, yb, ya = c
    return yb is not None and ya is not None and 0 < yb <= ya and ya - yb <= 0.05 + 1e-9


def simulate(g, cs, D, N, costs=True):
    """Trades for one market. cs = [(t, bid, ask)] sorted, quoted minutes only."""
    won = 1.0 if g["result"] == "yes" else 0.0
    out, i, n = [], 1, len(cs)
    while i < n:
        t, yb, ya = cs[i]
        tp, ybp, yap = cs[i - 1]
        if t - tp != 60:
            i += 1
            continue
        mid, midp = (yb + ya) / 2, (ybp + yap) / 2
        dm = mid - midp
        side = "yes" if dm <= -D + 1e-9 else ("no" if dm >= D - 1e-9 else None)
        if side is None or not (0.10 <= mid <= 0.90):
            i += 1
            continue
        slip = 0.01 if costs else 0.0
        e = min((ya if side == "yes" else 1 - yb) + slip, 0.99)
        fe = fee_n(e) if costs else 0.0
        j = i + 1
        while j < n and cs[j][0] < t + 60 * N:
            j += 1
        if j < n:
            _, xb, xa = cs[j]
            x = max((xb if side == "yes" else 1 - xa) - slip, 0.01)
            fx = fee_n(x) if costs else 0.0
            pnl = x - e - fe - fx
            move = ((xb + xa) / 2 - mid) * (1 if side == "yes" else -1)
            nxt = j + 1
        else:
            pay = won if side == "yes" else 1 - won
            pnl = pay - e - fe
            move = (pay - mid) if side == "yes" else (pay - (1 - mid))
            nxt = n
        out.append(dict(side=side, pnl=pnl, move=move, t=t))
        i = nxt
    return out


def tstat(x):
    x = np.asarray(x, float)
    if len(x) < 2 or x.std(ddof=1) == 0:
        return math.nan
    return float(x.mean() / (x.std(ddof=1) / math.sqrt(len(x))))


def block(trades):
    if not trades:
        return {"trades": 0}
    by = defaultdict(float)
    for t in trades:
        by[(t["close"], t["game"])] += t["pnl"]
    ks = sorted(by)
    half = len(ks) // 2
    pnl = [t["pnl"] for t in trades]
    return {"trades": len(trades), "games": len(ks), "per_contract_c": round(100 * float(np.mean(pnl)), 3),
            "t_games": round(tstat([by[k] for k in ks]), 2),
            "half1": round(sum(by[k] for k in ks[:half]), 2), "half2": round(sum(by[k] for k in ks[half:]), 2),
            "mean_mid_move_c": round(100 * float(np.mean([t["move"] for t in trades])), 3)}


def run():
    gs = {g["ticker"]: g for g in games()}
    with gzip.open(DATA / "candles.jsonl.gz", "rt") as fh:
        for l in fh:
            try:
                c = json.loads(l)
            except ValueError:
                continue
            if c["ticker"] in gs:
                gs[c["ticker"]]["cs"] = sorted((tuple(x) for x in c["candles"] if quoted(x)), key=lambda x: x[0])
    use = [g for g in gs.values() if g.get("cs")]
    log(f"{len(gs)} games listed, {len(use)} with quoted minutes")

    def collect(D, N, costs=True):
        tr = []
        for g in use:
            for t in simulate(g, g["cs"], D, N, costs):
                tr.append(dict(t, game=g["event"], close=g["close_ts"], series=g["series"]))
        return tr

    T = collect(D_TEST, N_TEST)
    res = dict(declared="2026-12-08", games_listed=len(gs), games_used=len(use), test=block(T))
    b = res["test"]
    res["pass"] = bool(b.get("trades", 0) >= 300 and b["games"] >= 100 and b["per_contract_c"] > 0 and b["t_games"] >= 2
                       and b["half1"] > 0 and b["half2"] > 0)
    res["test_without_costs"] = block(collect(D_TEST, N_TEST, costs=False))
    res["context"] = {f"D{int(D * 100)}_N{N}": block(collect(D, N)) for D in (0.05, 0.10, 0.15) for N in (2, 5, 10, 30)}
    for key in ("series", "side"):
        g = defaultdict(list)
        for t in T:
            g[t[key]].append(t)
        res[f"by_{key}"] = {k: block(v) for k, v in sorted(g.items())}
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(res, indent=1))
    print(json.dumps(res, indent=1))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["list", "fetch", "run"])
    a = ap.parse_args()
    {"list": list_games, "fetch": fetch, "run": run}[a.cmd]()


if __name__ == "__main__":
    main()
