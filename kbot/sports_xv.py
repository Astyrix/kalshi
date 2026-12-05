"""Kalshi game winners vs Polymarket's price for the same game: is the cheaper venue a buy?

Declared 2026-12-05, before any price of these games was downloaded or looked
at (only event listings were read, to build the matching).

Idea: Polymarket's sports moneylines are deep and quick. When Kalshi offers a
team to win for clearly less than Polymarket's price for the same team, buy it
on Kalshi (taker) and hold to the result. Nothing is traded on Polymarket; its
price is only the signal.

Data (fixed now):
* Kalshi: settled markets of KXNFLGAME, KXNBAGAME, KXNHLGAME, KXMLBGAME,
  KXNCAAFGAME, KXNCAAMBGAME that closed Sep 1 - Dec 4 2026; hourly candles
  (`series/{s}/markets/{t}/candlesticks`, period 60): yes_ask and yes_bid at
  each hour's close.
* Polymarket: closed game events of tags nfl, nba, nhl, mlb, cfb and
  ncaa-basketball with slug "<league>-<a>-<b>-<yyyy>-<mm>-<dd>" (league nfl,
  nba, nhl, mlb, cfb, cbb) and a moneyline market;
  `prices-history` (fidelity 60) of the first outcome's token; the second
  outcome's price is 1 - that.
* Matching: each Kalshi game has two markets whose ticker suffix is a team
  code. A Kalshi code fits a Polymarket slug code if either starts with the
  other (LAR/la, LA/lak, UTA/utah), or their first two letters agree
  (JAC/jax), or by alias (CGY/cal, MTL/mon). A Kalshi game matches a
  Polymarket game whose gameStartTime is within 12 h of Kalshi's expected
  expiration and whose two codes fit the two Kalshi codes one way only; it is
  kept only if exactly one Polymarket game matches. Each Kalshi market maps to
  the outcome of the code it fits (outcomes are in slug order).
  Games where the two venues' winners disagree are dropped as mapping errors
  (their count is reported).

Rule family (fixed now): at every hourly mark h from 24 h before
gameStartTime up to the last mark before it, for each team market:
  pay = Kalshi yes_ask at h + 1c (slippage), fee = Kalshi taker fee at pay;
  edge = Polymarket price at h (latest point at or before h) - pay - fee.
Enter at the first h with edge >= theta, one contract, one entry per team
market, hold to settlement: P&L = (1 if the team won) - pay - fee.
theta in {1c, 2c, 3c, 5c}; primary theta = 2c.
Verdict rule: "Kalshi below Polymarket is a buy" only if, for theta = 2c, the
per-game P&L sums to > 0 with t >= 2 over games, Holm-corrected over the 4
thetas, and positive in both halves (games split at the median start time).
Also reported: by league; and the mirror check "Kalshi above Polymarket"
(edge computed on the NO side: pay = 1 - yes_bid + 1c) under the same rule.
Known limits: hourly marks only; one contract (no depth check); Polymarket's
history price may be a midpoint or last trade.

  python -m kbot.sports_xv fetch
  python -m kbot.sports_xv run
"""
from __future__ import annotations

import argparse
import gzip
import json
import math
import re
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

import requests

from .all_mass import Slow
from .strategy import taker_fee
from .weather_data import f

DATA = Path("data/sports_xv")
OUT = Path("reports/sports_xv.json")
GAMMA = "https://gamma-api.polymarket.com"
CLOB = "https://clob.polymarket.com"
LEAGUES = {"nfl": "KXNFLGAME", "nba": "KXNBAGAME", "nhl": "KXNHLGAME", "mlb": "KXMLBGAME",
           "cfb": "KXNCAAFGAME", "cbb": "KXNCAAMBGAME"}
TAGS = {"cbb": "ncaa-basketball"}                  # Polymarket tag when it differs from the slug prefix
T0, T1 = datetime(2026, 9, 1, tzinfo=timezone.utc).timestamp(), datetime(2026, 12, 5, tzinfo=timezone.utc).timestamp()
THETAS = (0.01, 0.02, 0.03, 0.05)
H = 3600


def log(s):
    print(f"{datetime.now(timezone.utc).isoformat(timespec='seconds')} {s}", flush=True)


def ts(s):
    s = s.replace(" ", "T").replace("Z", "+00:00")
    if s.endswith("+00"):
        s += ":00"
    return datetime.fromisoformat(s).timestamp()


def pget(url, params, tries=4):
    for k in range(tries):
        try:
            r = requests.get(url, params=params, timeout=30)
            if r.status_code == 200:
                return r.json()
            if r.status_code == 429:
                time.sleep(5 * (k + 1))
                continue
            return None
        except requests.RequestException:
            time.sleep(3 * (k + 1))
    return None


def poly_games(league):
    pat = re.compile(rf"^{league}-([a-z0-9]+)-([a-z0-9]+)-\d{{4}}-\d{{2}}-\d{{2}}$")
    out, off = [], 0
    while True:
        js = pget(f"{GAMMA}/events", {"tag_slug": TAGS.get(league, league), "closed": "true", "limit": 100, "offset": off,
                                      "end_date_min": "2026-09-01T00:00:00Z", "end_date_max": "2026-12-06T00:00:00Z"})
        if not js:
            break
        for e in js:
            mm = pat.match(e.get("slug", ""))
            if not mm:
                continue
            ml = [m for m in e.get("markets") or [] if m.get("sportsMarketType") == "moneyline"]
            if len(ml) != 1 or not ml[0].get("gameStartTime"):
                continue
            m = ml[0]
            try:
                toks, prices = json.loads(m["clobTokenIds"]), json.loads(m.get("outcomePrices") or "[]")
            except (ValueError, KeyError):
                continue
            win = None
            if len(prices) == 2 and {str(p) for p in prices} == {"1", "0"}:
                win = 0 if str(prices[0]) == "1" else 1
            out.append(dict(slug=e["slug"], a=mm.group(1), b=mm.group(2), start=ts(m["gameStartTime"]),
                            token=toks[0], outcomes=m.get("outcomes"), win=win))
        if len(js) < 100:
            break
        off += 100
    return out


def kalshi_games(cl, series):
    ev = defaultdict(list)
    cursor = None
    while True:
        p = {"series_ticker": series, "status": "settled", "limit": 1000, "min_close_ts": int(T0), "max_close_ts": int(T1)}
        if cursor:
            p["cursor"] = cursor
        d = cl.get("markets", p) or {}
        for m in d.get("markets") or []:
            if m.get("result") in ("yes", "no"):
                ev[m["event_ticker"]].append(dict(ticker=m["ticker"], code=m["ticker"].rsplit("-", 1)[1],
                                                  result=m["result"], exp=ts(m["expected_expiration_time"])))
        cursor = d.get("cursor")
        if not cursor or not d.get("markets"):
            break
    return {k: v for k, v in ev.items() if len(v) == 2}


ALIAS = {"CGY": "CAL", "MTL": "MON"}


def fits(k, p):
    """Does Kalshi team code k name the same team as Polymarket code p (LA/lak, UTA/utah, JAC/jax, CGY/cal)?"""
    k, p = ALIAS.get(k, k), p.upper()
    return k.startswith(p) or p.startswith(k) or (len(k) >= 2 and k[:2] == p[:2])


def match(kev, ms, polys):
    """The one Polymarket game and {kalshi ticker: outcome index} for a Kalshi event, or None."""
    exp = max(m["exp"] for m in ms)
    found = []
    for g in polys:
        if abs(exp - g["start"]) > 12 * H:
            continue
        a, b = g["a"], g["b"]
        c0, c1 = ms[0]["code"], ms[1]["code"]
        if fits(c0, a) and fits(c1, b) and not (fits(c0, b) and fits(c1, a)):
            found.append((g, {ms[0]["ticker"]: 0, ms[1]["ticker"]: 1}))
        elif fits(c0, b) and fits(c1, a) and not (fits(c0, a) and fits(c1, b)):
            found.append((g, {ms[0]["ticker"]: 1, ms[1]["ticker"]: 0}))
    return found[0] if len(found) == 1 else None


def fetch(gap):
    DATA.mkdir(parents=True, exist_ok=True)
    cl = Slow(gap)
    games = []
    for lg, series in LEAGUES.items():
        polys = poly_games(lg)
        kev = kalshi_games(cl, series)
        n = 0
        for k, ms in kev.items():
            mt = match(k, ms, polys)
            if mt:
                g, idx = mt
                games.append(dict(league=lg, event=k, poly=g, markets=[dict(m, outcome=idx[m["ticker"]]) for m in ms]))
                n += 1
        log(f"{lg}: Kalshi games {len(kev)}, Polymarket games {len(polys)}, matched {n}")
    (DATA / "games.json").write_text(json.dumps(games))
    done = {r["event"] for r in read_prices()}         # one file per run; a killed run loses only its last lines
    with gzip.open(DATA / f"prices_{int(time.time())}.jsonl.gz", "wt") as fh:
        for i, g in enumerate(games):
            if g["event"] in done:
                continue
            st = g["poly"]["start"]
            a, b = int(st - 26 * H), int(st + H)
            ph = pget(f"{CLOB}/prices-history", {"market": g["poly"]["token"], "startTs": a, "endTs": b, "fidelity": 60})
            poly = [[x["t"], x["p"]] for x in (ph or {}).get("history") or []]
            ks = {}
            for m in g["markets"]:
                c = cl.get(f"series/{LEAGUES[g['league']]}/markets/{m['ticker']}/candlesticks",
                           {"start_ts": a, "end_ts": b, "period_interval": 60}) or {}
                ks[m["ticker"]] = [[x["end_period_ts"], f((x.get("yes_ask") or {}).get("close_dollars")),
                                    f((x.get("yes_bid") or {}).get("close_dollars"))] for x in c.get("candlesticks") or []]
            fh.write(json.dumps(dict(event=g["event"], poly=poly, kalshi=ks)) + "\n")
            if (i + 1) % 200 == 0:
                fh.flush()
                log(f"prices {i + 1}/{len(games)}")
    log("fetch done")


def read_prices():
    for fp in sorted(DATA.glob("prices_*.jsonl.gz")):
        try:
            with gzip.open(fp, "rt") as fh:
                for line in fh:
                    try:
                        yield json.loads(line)
                    except ValueError:
                        break
        except (EOFError, OSError):
            continue


def tstat(xs):
    n = len(xs)
    if n < 2:
        return None
    m = sum(xs) / n
    v = sum((x - m) ** 2 for x in xs) / (n - 1)
    return m / math.sqrt(v / n) if v > 0 else None


def pone(t):
    """One-sided p-value of a t statistic (normal approximation; games number in the hundreds)."""
    return 0.5 * math.erfc(t / math.sqrt(2)) if t is not None else 1.0


def run():
    games = {g["event"]: g for g in json.loads((DATA / "games.json").read_text())}
    prices = {r["event"]: r for r in read_prices()}
    bad = 0
    rows = []
    for ev, g in games.items():
        if ev not in prices:
            continue
        won = {m["ticker"]: m["result"] == "yes" for m in g["markets"]}
        pw = g["poly"]["win"]
        if pw is not None and any(won[m["ticker"]] != (m["outcome"] == pw) for m in g["markets"]):
            bad += 1
            continue
        poly = sorted(prices[ev]["poly"])
        st = g["poly"]["start"]
        for m in g["markets"]:
            for t, ask, bid in sorted(prices[ev]["kalshi"].get(m["ticker"]) or []):
                if not (st - 24 * H <= t < st):
                    continue
                pp = [p for tt, p in poly if tt <= t]
                if not pp:
                    continue
                p0 = pp[-1] if m["outcome"] == 0 else 1 - pp[-1]
                rows.append(dict(event=ev, league=g["league"], start=st, ticker=m["ticker"], t=t, p=p0,
                                 ask=ask, bid=bid, won=won[m["ticker"]]))
    out = dict(declared="2026-12-05", games=len({r["event"] for r in rows}), winner_mismatch_dropped=bad, marks=len(rows),
               buy_yes={}, buy_no={})
    starts = sorted({r["event"]: r["start"] for r in rows}.values())
    med = starts[len(starts) // 2] if starts else 0
    for side in ("buy_yes", "buy_no"):
        pv = {}
        for th in THETAS:
            entered = {}
            for r in sorted(rows, key=lambda r: r["t"]):
                if r["ticker"] in entered:
                    continue
                if side == "buy_yes":
                    if r["ask"] is None or not (0 < r["ask"] < 1):
                        continue
                    pay = round(r["ask"] + 0.01, 2)
                    fair, win = r["p"], r["won"]
                else:
                    if r["bid"] is None or not (0 < r["bid"] < 1):
                        continue
                    pay = round(1 - r["bid"] + 0.01, 2)
                    fair, win = 1 - r["p"], not r["won"]
                if pay >= 1:
                    continue
                fee = taker_fee(pay, 1)
                if fair - pay - fee >= th - 1e-9:
                    entered[r["ticker"]] = dict(event=r["event"], league=r["league"], start=r["start"],
                                                pnl=(1.0 if win else 0.0) - pay - fee, edge=fair - pay - fee)
            ev = defaultdict(float)
            st_of = {}
            lg = defaultdict(list)
            for e in entered.values():
                ev[e["event"]] += e["pnl"]
                st_of[e["event"]] = e["start"]
                lg[e["league"]].append(e["pnl"])
            xs = list(ev.values())
            t = tstat(xs)
            h1 = [v for k, v in ev.items() if st_of[k] < med]
            h2 = [v for k, v in ev.items() if st_of[k] >= med]
            pv[th] = pone(t)
            out[side][f"{int(th * 100)}c"] = dict(
                trades=len(entered), games=len(xs), pnl_usd=round(sum(xs), 2),
                per_trade_c=round(100 * sum(xs) / len(entered), 2) if entered else None,
                mean_edge_c=round(100 * sum(e["edge"] for e in entered.values()) / len(entered), 2) if entered else None,
                t=t and round(t, 2), p_one_sided=round(pone(t), 5),
                half1=dict(games=len(h1), pnl=round(sum(h1), 2)), half2=dict(games=len(h2), pnl=round(sum(h2), 2)),
                by_league={k: dict(trades=len(v), pnl=round(sum(v), 2)) for k, v in sorted(lg.items())})
        order = sorted(pv, key=pv.get)                      # Holm over the 4 thetas
        holm, run_max = {}, 0.0
        for i, th in enumerate(order):
            run_max = max(run_max, min(1.0, (len(order) - i) * pv[th]))
            holm[th] = run_max
        for th in THETAS:
            out[side][f"{int(th * 100)}c"]["p_holm"] = round(holm[th], 5)
        v = out[side]["2c"]
        out[side]["verdict"] = ("PASS" if v["pnl_usd"] > 0 and (v["t"] or 0) >= 2 and v["p_holm"] < 0.05
                                and v["half1"]["pnl"] > 0 and v["half2"]["pnl"] > 0 else "FAIL")
    OUT.write_text(json.dumps(out, indent=1))
    print(json.dumps(out, indent=1))


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["fetch", "run"])
    ap.add_argument("--gap", type=float, default=0.3)
    a = ap.parse_args(argv)
    fetch(a.gap) if a.cmd == "fetch" else run()


if __name__ == "__main__":
    main()
