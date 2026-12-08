"""Does the gas favorite rule (gas_momentum T3) transfer to other slow daily indexes?

Declared 2026-12-08 (time: see the git commit that adds this file), before any price or
candle of these series was downloaded or looked at here. Seen before declaring: the
Kalshi series list (keywords and frequency), each series' market count, event dates and
volume, and the listing fields of KXDIESELD and KXSOFRD (strike type and spacing: diesel
strikes 0.5c apart, 21-42 per event; settled values per event). Disclosure: the
all-category mass search (kbot.all_mass, markets closing Oct 6 - Dec 4 2026) may have
scored these series' hourly quotes among 1.18 million markets; no result specific to
diesel or SOFR was looked at. Prices before Oct 6 were never downloaded for any study.

Why: kbot.gas_momentum T3 passed on unseen data: in Kalshi's daily AAA gas ladders, the
side priced 95-99c at 22:00 UTC the day before made +0.57c a contract at the ask (t 2.34
by event, 2.03 by date). The proposed mechanism is persistence: a slow index rarely
jumps overnight, and the market leaves a little on near-certain sides. If so, it should
hold in other slow daily indexes. The gas rule is frozen; it is applied unchanged.

Series
* D (primary): KXDIESELD, "Will Diesel Price on <date> be above $X?", AAA's national
  diesel average (same source, units and schedule as the gas ladders: open 15:00 UTC the
  day before, close 04:59 UTC). Events Aug 3 - Dec 7 2026.
* S: KXSOFRD, daily SOFR ("exactly 3.90%", ">= x", "<= x"; event dated the publication
  day, for the previous business day's rate; open 15:00 UTC the day before, close 12:59
  UTC). Events Aug 6 - Dec 7 2026.

Rule (gas_momentum.fav_entries, imported, not copied): event date E = 00:00 UTC of the
date in the event ticker; quote = the latest hourly candle with a YES bid and a YES ask
(ask > bid) in the 6 hours up to E - 2 h (22:00 UTC the day before), market opened
before E - 2 h. Favorite side = YES if mid >= 50c else NO; trade only when the
favorite's mid is in [0.95, 0.99] and that side is offered; buy it at its ask, no
slippage, Kalshi taker fee on 100 contracts; hold to settlement (market result).
Candidates: D, as in gas T1/T3, strikes within 2 cents of x[E - 1 day] and both x[E - 1
day] and x[E - 2 days] known (x = the event's settled AAA value); S, every market of the
event (no strike filter: SOFR has no ladder near today's value in the same sense).

Verdict, per test: PASS only if at least 30 events with a trade, mean profit per event
> 0, t >= 2 by event (one event per date, so this is also by date), both halves (by
date) > 0, and Holm over D and S on the one-sided p of t (0.05 family). The headline is
D; S is a second, smaller test of the same mechanism.
Reported, not tested: D on events before Oct 6 2026 only (never in any search); by side;
number of losing trades; S by strike type; KXDIESELD without the 2-cent filter.

RESULT (first and only run, 2026-12-08 09:51 UTC; declared 09:21 UTC, d699997; listing
09:21, candles 09:21-09:50): D FAIL, S PASS by the declared rule, but neither is evidence
of an edge (see the check below).
* D, diesel: 181 trades on 89 days (966 of 1,002 candidates quoted), +0.87c a contract,
  t 1.54, halves +1.26 / +0.31, 1 loss. Before Oct 6: 95 trades, +1.38c, no loss; from
  Oct 6: 86 trades, +0.30c, 1 loss. NO side +1.54c (115, no loss), YES side -0.30c (66,
  1 loss). Without the 2-cent strike filter: 371 trades, +0.33c, 4 losses, t 0.49.
* S, SOFR: 93 trades on 37 days, +1.17c a contract, t 11.26, halves +0.60 / +0.48, no
  loss; all NO on far brackets (YES mid 2.8c). Holm passes.
* Check added after the run (it does not change the declared verdicts): with almost no
  losses, t over events only measures how evenly sized the small wins are; the risk in a
  97c bet is the rare loss. The break-even loss rate (mean of 1 - price - fee) is 1.42%
  for D and 1.17% for S. If losses happened at exactly that rate, the observed count or
  fewer (1 of 181; 0 of 93) would occur 27% (D) and 34% (S) of the time, and trades in
  one day share their fate, so the true evidence is weaker still. Neither shows an edge;
  the declared t-test was the wrong test for this payoff, and later tests of near-certain
  sides should use a loss-count test. (For comparison, gas T3 had 18 losses in 2,234
  trades against about 31 expected at break-even.)
* Size: SOFR traded 624k contracts in four months, diesel 8.5M; at ~1c a contract, even
  a real edge here would be worth a few dollars a day.

  python -m kbot.slow_index list
  python -m kbot.slow_index fetch
  python -m kbot.slow_index run        # writes reports/slow_index.json
"""
from __future__ import annotations

import argparse
import gzip
import json
import math
import time
from datetime import datetime, timezone
from pathlib import Path

from .gas_momentum import NEAR, by_date, edate, fav_entries, quote
from .kalshi_nothing import Quick, log, stats
from .weather_data import f

DATA = Path("data/slow_index")
REPORT = Path("reports/slow_index.json")
DAY = 86400
SERIES = {"D": "KXDIESELD", "S": "KXSOFRD"}
SPLIT = datetime(2026, 10, 6, tzinfo=timezone.utc).timestamp()


def lst():
    DATA.mkdir(parents=True, exist_ok=True)
    cl = Quick(0.15)
    n = 0
    with gzip.open(DATA / "markets.jsonl.gz", "wt") as fh:
        for book, t in SERIES.items():
            seen = set()
            for path, extra in (("historical/markets", {}), ("markets", {"status": "settled"})):
                cursor = None
                for _ in range(200):
                    p = {"series_ticker": t, "limit": 1000} | extra
                    if cursor:
                        p["cursor"] = cursor
                    d = cl.get(path, p) or {}
                    ms = d.get("markets") or []
                    for m in ms:
                        if m["ticker"] in seen:
                            continue
                        seen.add(m["ticker"])
                        fh.write(json.dumps(dict(ticker=m["ticker"], event=m["event_ticker"], series=t, book=book,
                                                 open_time=m.get("open_time"), close_time=m.get("close_time"),
                                                 result=m.get("result"), strike_type=m.get("strike_type"),
                                                 floor=m.get("floor_strike"), cap=m.get("cap_strike"),
                                                 value=m.get("expiration_value"), sub=m.get("yes_sub_title"))) + "\n")
                        n += 1
                    cursor = d.get("cursor")
                    if not cursor or not ms:
                        break
            log(f"{t}: {len(seen)} markets")
    log(f"list done: {n} markets")


def markets():
    out = []
    for line in gzip.open(DATA / "markets.jsonl.gz", "rt"):
        m = json.loads(line)
        m["E"] = edate(m["event"])
        if m["E"] and m.get("result") in ("yes", "no"):
            out.append(m)
    return out


def candidates(M, near=True):
    X = {}
    for m in M:
        if m["book"] == "D" and f(m.get("value")) is not None:
            X[m["E"]] = f(m["value"])
    out = []
    for m in M:
        if m["book"] == "S":
            out.append(m)
            continue
        x1, x2 = X.get(m["E"] - DAY), X.get(m["E"] - 2 * DAY)
        if x1 is None or x2 is None:
            continue
        k = m.get("floor") if m.get("floor") is not None else m.get("cap")
        if k is None:
            continue
        if near and abs(float(k) - x1) > NEAR + 1e-9:
            continue
        out.append(dict(m, x1=x1))
    return out


def read_candles():
    C = {}
    for fp in sorted(DATA.glob("candles*.jsonl.gz")):
        try:
            for line in gzip.open(fp, "rt"):
                try:
                    x = json.loads(line)
                except ValueError:
                    continue
                C[x["ticker"]] = x["candles"]
        except (EOFError, OSError):
            pass
    return C


def fetch():
    M = markets()
    allm = sorted({m["ticker"]: m for m in candidates(M, near=False)}.values(), key=lambda m: m["ticker"])
    done = set(read_candles())
    todo = [m for m in allm if m["ticker"] not in done]
    log(f"{len(allm)} markets; {len(todo)} to fetch")
    cl = Quick(0.2)
    g = lambda o: f((o or {}).get("close_dollars", (o or {}).get("close")))
    with gzip.open(DATA / f"candles_{int(time.time())}.jsonl.gz", "wt") as fh:
        for i, m in enumerate(todo):
            a, b = int(m["E"] - 10 * 3600), int(m["E"] - 1 * 3600)
            rows = []
            for path in (f"historical/markets/{m['ticker']}/candlesticks", f"series/{m['series']}/markets/{m['ticker']}/candlesticks"):
                d = cl.get(path, {"start_ts": a, "end_ts": b, "period_interval": 60}) or {}
                rows = [[int(c["end_period_ts"]), g(c.get("yes_bid")), g(c.get("yes_ask"))] for c in d.get("candlesticks") or []]
                if rows:
                    break
            fh.write(json.dumps(dict(ticker=m["ticker"], candles=rows)) + "\n")
            if (i + 1) % 200 == 0:
                fh.flush()
                log(f"candles {i + 1}/{len(todo)}")
    log("fetch done")


def summary(E):
    r = dict(stats(E), **by_date(E)) if E else {"trades": 0}
    if E:
        r["losses"] = sum(e["no"] == 0 for e in E)
        r["yes_side"] = sum(e["side"] == "yes" for e in E)
    return r


def run():
    M = markets()
    C = read_candles()
    U = candidates(M)
    T = {}
    for book in ("D", "S"):
        u = [m for m in U if m["book"] == book]
        E = fav_entries(u, C)
        T[book] = dict(summary(E), candidates=len(u), with_quote=sum(1 for m in u if quote(C, m, m["E"] - 2 * 3600)))
    ok = lambda r: bool(r.get("trades")) and r["events"] >= 30 and r["mean_per_event"] > 0 and (r["t_events"] or 0) >= 2 \
        and r["half1"] > 0 and r["half2"] > 0
    pv = lambda r: 0.5 * math.erfc((r.get("t_events") or 0) / math.sqrt(2)) if r.get("trades") else 1.0
    ps = sorted(((k, pv(r)) for k, r in T.items()), key=lambda x: x[1])
    holm, alive = {}, True
    for k, (name, p) in enumerate(ps):
        alive = alive and p <= 0.05 / (len(ps) - k)
        holm[name] = alive
    tests = {k: dict(r, PASS=ok(r) and holm[k]) for k, r in T.items()}
    ED = fav_entries([m for m in U if m["book"] == "D"], C)
    ES = fav_entries([m for m in U if m["book"] == "S"], C)
    st = {}
    for m in U:
        st[m["ticker"]] = m.get("strike_type")
    rep = dict(declared="kbot/slow_index.py docstring", tests=tests, one_sided_p=dict(ps), holm=holm,
               verdict={k: "PASS" if v["PASS"] else "FAIL" for k, v in tests.items()},
               reported=dict(
                   D_before_oct6=summary([e for e in ED if e["d"] < SPLIT]),
                   D_from_oct6=summary([e for e in ED if e["d"] >= SPLIT]),
                   D_yes=summary([e for e in ED if e["side"] == "yes"]),
                   D_no=summary([e for e in ED if e["side"] == "no"]),
                   D_no_strike_filter=summary(fav_entries([m for m in candidates(M, near=False) if m["book"] == "D"], C)),
                   S_by_strike_type={t: summary([e for e in ES if st.get(e["ticker"]) == t])
                                     for t in sorted({st.get(e["ticker"]) for e in ES}, key=str)}))
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(rep, indent=1, default=str))
    print(json.dumps(rep, indent=1, default=str)[:8000])


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["list", "fetch", "run"])
    a = ap.parse_args(argv)
    {"list": lst, "fetch": fetch, "run": run}[a.cmd]()


if __name__ == "__main__":
    main()
