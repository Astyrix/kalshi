"""Economic-release markets on Kalshi: are the favorites priced too low?

Declared 2026-12-05 ~23:20 UTC, before any of this listing, price or outcome
data was downloaded (only Kalshi's series list, its categories and
frequencies, was read).

Why: in kbot/poly_whales.py Polymarket's most profitable economics traders
put 55-73% of their buying into the near-certain side (Fed decisions, CPI,
jobs), and they trade out of it less than they buy. Kalshi lists the same
releases as strike ladders (CPI above 0.2%, payrolls above 150k, ...) that
close at the release. A strike far from the consensus is a long shot, and
the long-shot side may be overpriced as on Kalshi's deadline questions
(kbot/kalshi_nothing.py). Monthly and weekly release series are in neither
kalshi_nothing nor kalshi_longdated (those took one-off, custom, annual and
quarterly series; Fed decisions are custom and so belong to kalshi_longdated).

Prior exposure: the all-category mass search saw hourly prices of every
Kalshi market closing Oct 6 - Dec 4 2026, release markets included (about
two months of this universe's 27); none of its passing rules was about them.
Daily index/FX/commodity brackets (a different, daily family) failed a
tail-NO search.

Universe (blind to prices and outcomes):
* series in Kalshi's series list with category Economics and frequency
  monthly or weekly (any country, any release);
* every market listed by historical/markets or markets?status=settled,
  deduplicated by ticker, result yes or no, no KXMVE combos;
* close_time from 2024-08-01 to 2026-11-15;
* sample: whole events in order of SHA-1 of the event ticker until 15,000
  markets.

Entry, once per market: d = 00:00 UTC of the day 3 days before the day of
close_time (the release; a release moved by a shutdown moves d with it,
which says when, not what). The market must have opened at least 1 day
before d, and have a daily candle ending in the 48 hours before d with a YES
bid and ask no more than 10c apart; p = their midpoint. The favorite is YES
if p > 50c, else NO; its price q = max(p, 1 - p). Buy the favorite at its ask
(YES: the YES ask; NO: 1 - YES bid) plus Kalshi's taker fee (rounded up per
100 contracts), hold to settlement, 1 contract a trade.

Primary test, once: 90c <= q <= 98c (the long shot at 2-10c). Profit summed
per event (one release, all its strikes). PASS if the mean per event is above
0, t over events >= 2, and both halves (trades before and from the median
entry date) are positive in total.

Second test: 60c <= q < 90c, same rule. The two are judged with Holm at 5%
(one-sided p from t over events, normal).

Reported, not part of the verdict: favorite YES vs favorite NO; weekly vs
monthly; by series; entry 1 day before instead of 3 (same bands); by year;
t over months; largest losing events.

  python -m kbot.kalshi_econ list --part 0/2     # and 1/2
  python -m kbot.kalshi_econ fetch
  python -m kbot.kalshi_econ run
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import math
import time
from collections import defaultdict
from pathlib import Path

from .kalshi_nothing import Quick, f, log, stats, taker_fee, ts

DATA = Path("data/kalshi_econ")
REPORT = Path("reports/kalshi_econ.json")
CLOSE_MIN, CLOSE_MAX = "2024-08-01", "2026-11-15"
N_SAMPLE = 15000
DAY = 86400


def series(cl):
    ss = (cl.get("series", {}) or {}).get("series") or []
    return sorted((s for s in ss if s.get("category") == "Economics" and s.get("frequency") in ("monthly", "weekly")), key=lambda s: s["ticker"])


def lst(part=0, parts=1):
    DATA.mkdir(parents=True, exist_ok=True)
    cl = Quick(0.15)
    ss = series(cl)[part::parts]
    sf = DATA / f"series_done_{part}.json"
    done = set(json.loads(sf.read_text())) if sf.exists() else set()
    log(f"{len(ss)} series, {len(done)} done")
    n = 0
    with gzip.open(DATA / f"markets_{part}_{int(time.time())}.jsonl.gz", "wt") as fh:
        for i, s in enumerate(ss):
            t = s["ticker"]
            if t in done:
                continue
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
                        if m["ticker"] in seen or m["event_ticker"].startswith("KXMVE"):
                            continue
                        seen.add(m["ticker"])
                        fh.write(json.dumps(dict(ticker=m["ticker"], event=m["event_ticker"], series=t, freq=s.get("frequency"),
                                                 open_time=m.get("open_time"), close_time=m.get("close_time"),
                                                 result=m.get("result"))) + "\n")
                        n += 1
                    cursor = d.get("cursor")
                    if not cursor or not ms:
                        break
            done.add(t)
            if i % 20 == 0:
                fh.flush()
                sf.write_text(json.dumps(sorted(done)))
                log(f"series {i + 1}/{len(ss)}: {n} markets")
    sf.write_text(json.dumps(sorted(done)))
    log(f"list done: {n} markets")


def listed():
    for fp in sorted(DATA.glob("markets_*.jsonl.gz")):
        try:
            for line in gzip.open(fp, "rt"):
                try:
                    yield json.loads(line)
                except ValueError:
                    continue
        except (EOFError, OSError):
            pass


def snap(m, days_before):
    c = ts(m["close_time"])
    return (c // DAY) * DAY - days_before * DAY


def universe():
    lo, hi = ts(CLOSE_MIN + "T00:00:00Z"), ts(CLOSE_MAX + "T00:00:00Z")
    ev, seen, cnt = defaultdict(list), set(), defaultdict(int)
    for m in listed():
        if m["ticker"] in seen:
            continue
        seen.add(m["ticker"])
        c, o = ts(m.get("close_time")), ts(m.get("open_time"))
        if not c or not o or not lo <= c < hi:
            continue
        if m.get("result") not in ("yes", "no"):
            cnt["in_window_not_settled"] += 1
            continue
        if o > snap(m, 1) - DAY:                 # not open a day before even the reported 1-day snapshot
            cnt["opened_too_late"] += 1
            continue
        ev[m["event"]].append(m)
    cnt["events"], cnt["markets"] = len(ev), sum(len(v) for v in ev.values())
    out = []
    for e in sorted(ev, key=lambda e: hashlib.sha1(e.encode()).hexdigest()):
        if len(out) >= N_SAMPLE:
            break
        out += ev[e]
    return out, dict(cnt)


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
    U, cnt = universe()
    done = set(read_candles())
    todo = [m for m in U if m["ticker"] not in done]
    log(f"{len(U)} markets sampled {cnt}; {len(todo)} to fetch")
    cl = Quick(0.2)
    g = lambda o: f((o or {}).get("close_dollars", (o or {}).get("close")))
    with gzip.open(DATA / f"candles_{int(time.time())}.jsonl.gz", "wt") as fh:
        for i, m in enumerate(todo):
            a, b = int(snap(m, 3) - 3 * DAY), int(snap(m, 1) + 3600)
            rows = []
            for path in (f"historical/markets/{m['ticker']}/candlesticks", f"series/{m['series']}/markets/{m['ticker']}/candlesticks"):
                d = cl.get(path, {"start_ts": a, "end_ts": b, "period_interval": 1440}) or {}
                rows = [[int(c["end_period_ts"]), g(c.get("yes_bid")), g(c.get("yes_ask"))] for c in d.get("candlesticks") or []]
                if rows:
                    break
            fh.write(json.dumps(dict(ticker=m["ticker"], candles=rows)) + "\n")
            if (i + 1) % 500 == 0:
                fh.flush()
                log(f"candles {i + 1}/{len(todo)}")
    log("fetch done")


def entries(U, C, band, days_before=3):
    out = []
    for m in U:
        d = snap(m, days_before)
        if ts(m["open_time"]) > d - DAY:
            continue
        q = [(t, b, a) for t, b, a in C.get(m["ticker"]) or [] if d - 48 * 3600 < t <= d and b is not None and a is not None and 0 < a - b <= 0.10]
        if not q:
            continue
        t, b, a = max(q)
        p = (a + b) / 2
        fav_yes = p > 0.5
        fq = p if fav_yes else 1 - p
        if not band[0] <= fq <= band[1]:
            continue
        buy = a if fav_yes else 1 - b
        won = (m["result"] == "yes") == fav_yes
        out.append(dict(ticker=m["ticker"], event=m["event"], d=d, p=fq, buy=buy, fee=taker_fee(buy, 100), no=1.0 if won else 0.0,
                        days=max(1.0, (ts(m["close_time"]) - d) / DAY), category=m["series"], fav="yes" if fav_yes else "no",
                        freq=m.get("freq")))
    return out


def run():
    U, cnt = universe()
    C = read_candles()
    rule = lambda r: bool(r.get("trades")) and r["mean_per_event"] > 0 and (r["t_events"] or 0) >= 2 and r["half1"] > 0 and r["half2"] > 0
    pv = lambda r: 0.5 * math.erfc((r.get("t_events") or 0) / math.sqrt(2)) if r.get("trades") else 1.0
    E1, E2 = entries(U, C, (0.90, 0.98)), entries(U, C, (0.60, 0.8999))
    main, second = stats(E1), stats(E2)
    ps = sorted([("primary", pv(main)), ("second_60_90c", pv(second))], key=lambda x: x[1])
    holm, alive = {}, True
    for k, (name, p) in enumerate(ps):
        alive = alive and p <= 0.05 / (len(ps) - k)
        holm[name] = alive
    evp = defaultdict(float)
    for e in E1:
        evp[e["event"]] += e["no"] - e["buy"] - e["fee"]
    rep = dict(declared="kbot/kalshi_econ.py docstring", counts=cnt, sampled=len(U), with_candles=sum(1 for m in U if C.get(m["ticker"])),
               primary=main, PASS=rule(main) and holm["primary"], second_60_90c=second, PASS2=rule(second) and holm["second_60_90c"],
               one_sided_p=dict(ps), holm=holm,
               reported=dict(primary_fav_yes=stats([e for e in E1 if e["fav"] == "yes"]), primary_fav_no=stats([e for e in E1 if e["fav"] == "no"]),
                             primary_weekly=stats([e for e in E1 if e["freq"] == "weekly"]), primary_monthly=stats([e for e in E1 if e["freq"] == "monthly"]),
                             one_day_before_90_98c=stats(entries(U, C, (0.90, 0.98), 1)), one_day_before_60_90c=stats(entries(U, C, (0.60, 0.8999), 1))),
               worst_events=sorted(((k, round(v, 2)) for k, v in evp.items()), key=lambda kv: kv[1])[:15])
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(rep, indent=1, default=str))
    print(json.dumps({k: v for k, v in rep.items() if k != "reported"}, indent=1, default=str))


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["list", "fetch", "run"])
    ap.add_argument("--part", default="0/1")
    a = ap.parse_args(argv)
    k, n = map(int, a.part.split("/"))
    {"list": lambda: lst(k, n), "fetch": fetch, "run": run}[a.cmd]()


if __name__ == "__main__":
    main()
