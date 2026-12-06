"""Are Kalshi "mention" markets (what will X say during Y?) priced right?

Declared 2026-12-06, before any price or outcome of these markets was
downloaded for this test (only Kalshi's series list, and the metadata of 4
markets of KXEARNINGSMENTIONMETA-26JUL29 to see how the markets are built).

Prior exposure: the all-category mass search saw hourly prices of every
Kalshi market closing Oct 6 - Dec 4 2026, mention markets included (category
only as a coarse numeric code); none of its passing rules was about them.
Polymarket's mention-category winners buy NO slightly more than ordinary
wallets (52-54% vs 40%), and YES is overpriced on Kalshi's deadline questions:
both point at long-shot YES being overpriced, which is the hypothesis here.

Universe (blind to prices and outcomes):
* series in Kalshi's series list with category Mentions, KXMVE series left
  out. "earnings": ticker contains EARN (earnings calls); "other": the rest
  (speeches, press conferences, shows, broadcasts...).
* every market listed by historical/markets or markets?status=settled,
  deduplicated, result yes or no, close_time 2024-08-01 .. 2026-11-15.
* event date D: the first YYMONDD group (e.g. 26JUL29) in the part of the
  event ticker after the series ticker; events without one are dropped.
* structural filter, per series: a series where any listed market closed
  more than one day before 00:00 UTC of its event date is a rolling ("this
  week") type whose markets close early once the word is said, so an entry
  tied to the date would see outcomes; such series are dropped whole.
* sample, separately for earnings and other: whole events in order of SHA-1
  of the event ticker until 15,000 markets.

Entry, once per market: d = 00:00 UTC of D (7-8 pm New York the evening
before the event day). The market must have opened before d and close after
d + 1 h, and have a daily candle ending in the 24 hours up to d with a YES
bid and ask no more than 10c apart; p = their midpoint. Buy at the ask plus
Kalshi's taker fee (rounded up per 100 contracts): NO costs 1 - YES bid.
Hold to settlement, 1 contract a trade.

Tests (Holm at 5%, one-sided p from t over events, normal):
  T1 earnings calls, NO when 5c <= p <= 40c
  T2 other mention markets, NO when 5c <= p <= 40c
  T3 earnings calls, YES when 60c <= p <= 95c (the same long-shot bias seen
     from the favorite's side)
Profit summed per event (one call/appearance, all its words). PASS if the
mean per event > 0, t over events >= 2, both halves (trades before and from
the median entry date) positive, and Holm.

Reported, not part of the verdict: NO at 2-5c; 40-60c each side; entry a day
earlier (d - 1 day, same bands); by series; by year; t over months.

Deviation, 2026-12-06, after the listing and before any price or outcome
was read (only open and close times): for earnings calls the ticker date is
often an outer deadline, not the call ("KXEARNINGSMENTIONAAPL-26JUN30"
closed on Jan 30), which is why the series filter flagged 100 of 188
earnings series. Mention markets close together when the call ends (96.7% of
earnings events have all closes within an hour), so for earnings calls only:
D = 00:00 UTC of the day of (the event's median close time - 8 h), which is
the evening before the call for calls that end between 08:00 and 08:00 UTC
the next day; events whose closes spread over 6 h or more are dropped; the
series filter is not applied to them. "Other" keeps the declared ticker date
and series filter. A first candle download was stopped and deleted unread.

  python -m kbot.kalshi_mentions list --part 0/2     # and 1/2
  python -m kbot.kalshi_mentions fetch --part 0/2    # and 1/2
  python -m kbot.kalshi_mentions run
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import math
import re
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

from .kalshi_nothing import Quick, f, log, stats, taker_fee, ts

DATA = Path("data/kalshi_mentions")
REPORT = Path("reports/kalshi_mentions.json")
CLOSE_MIN, CLOSE_MAX = "2024-08-01", "2026-11-15"
N_SAMPLE = 15000
DAY = 86400
MON = {m: i + 1 for i, m in enumerate("JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split())}
DRX = re.compile(r"(\d{2})(JAN|FEB|MAR|APR|MAY|JUN|JUL|AUG|SEP|OCT|NOV|DEC)(\d{2})")


def group(t):
    return "earnings" if "EARN" in t else "other"


def series(cl):
    ss = (cl.get("series", {}) or {}).get("series") or []
    return sorted((s for s in ss if s.get("category") == "Mentions" and not s["ticker"].startswith("KXMVE")), key=lambda s: s["ticker"])


def lst(part=0, parts=1):
    DATA.mkdir(parents=True, exist_ok=True)
    cl = Quick(0.15)
    ss = series(cl)[part::parts]
    sf = DATA / f"series_done_{part}_of_{parts}.json"
    done = set()
    for fp in DATA.glob("series_done_*.json"):
        done |= set(json.loads(fp.read_text()))
    mine = set(json.loads(sf.read_text())) if sf.exists() else set()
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
                        if m["ticker"] in seen:
                            continue
                        seen.add(m["ticker"])
                        fh.write(json.dumps(dict(ticker=m["ticker"], event=m["event_ticker"], series=t,
                                                 open_time=m.get("open_time"), close_time=m.get("close_time"),
                                                 result=m.get("result"), sub=m.get("yes_sub_title"))) + "\n")
                        n += 1
                    cursor = d.get("cursor")
                    if not cursor or not ms:
                        break
            mine.add(t)
            if i % 20 == 0:
                fh.flush()
                sf.write_text(json.dumps(sorted(mine)))
                log(f"series {i + 1}/{len(ss)}: {n} markets")
    sf.write_text(json.dumps(sorted(mine)))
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


def event_date(m):
    rest = m["event"][len(m["series"]):]
    g = DRX.search(rest)
    if not g:
        return None
    try:
        return int(datetime(2000 + int(g.group(1)), MON[g.group(2)], int(g.group(3)), tzinfo=timezone.utc).timestamp())
    except ValueError:
        return None


def universe():
    lo, hi = ts(CLOSE_MIN + "T00:00:00Z"), ts(CLOSE_MAX + "T00:00:00Z")
    ms, seen, cnt, rolling = [], set(), defaultdict(int), set()
    for m in listed():
        if m["ticker"] in seen:
            continue
        seen.add(m["ticker"])
        c = ts(m.get("close_time"))
        if not c:
            cnt["no_close_time"] += 1
            continue
        m["c"] = c
        if group(m["series"]) == "other":
            D = event_date(m)
            if D is None:
                cnt["no_event_date"] += 1
                continue
            if c < D - DAY:
                rolling.add(m["series"])
            m["D"] = D
        ms.append(m)
    closes = defaultdict(list)
    for m in ms:
        if group(m["series"]) == "earnings":
            closes[m["event"]].append(m["c"])
    eD = {}
    for e, cs in closes.items():
        cs = sorted(cs)
        if cs[-1] - cs[0] >= 6 * 3600:
            cnt["earnings_events_close_spread_6h"] += 1
            continue
        eD[e] = ((cs[len(cs) // 2] - 8 * 3600) // DAY) * DAY
    kept = []
    for m in ms:
        if group(m["series"]) == "earnings":
            if m["event"] not in eD:
                continue
            m["D"] = eD[m["event"]]
        kept.append(m)
    ms = kept
    cnt["rolling_series_dropped"] = len(rolling)
    ev = {"earnings": defaultdict(list), "other": defaultdict(list)}
    for m in ms:
        c, o = m["c"], ts(m.get("open_time"))
        if m["series"] in rolling:
            cnt["in_rolling_series"] += 1
            continue
        if not lo <= c < hi:
            continue
        if m.get("result") not in ("yes", "no"):
            cnt["in_window_not_settled"] += 1
            continue
        if not o or o >= m["D"] or c <= m["D"] + 3600:
            cnt["not_open_across_d"] += 1
            continue
        ev[group(m["series"])][m["event"]].append(m)
    out = {}
    for g, E in ev.items():
        cnt[f"{g}_events"], cnt[f"{g}_markets"] = len(E), sum(len(v) for v in E.values())
        U = []
        for e in sorted(E, key=lambda e: hashlib.sha1(e.encode()).hexdigest()):
            if len(U) >= N_SAMPLE:
                break
            U += E[e]
        out[g] = U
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


def fetch(part=0, parts=1):
    U, cnt = universe()
    allm = sorted(U["earnings"] + U["other"], key=lambda m: m["ticker"])
    done = set(read_candles())
    todo = [m for m in allm[part::parts] if m["ticker"] not in done]
    log(f"{len(allm)} markets sampled {cnt}; part {part}/{parts}: {len(todo)} to fetch")
    cl = Quick(0.2)
    g = lambda o: f((o or {}).get("close_dollars", (o or {}).get("close")))
    with gzip.open(DATA / f"candles_{int(time.time())}_{part}.jsonl.gz", "wt") as fh:
        for i, m in enumerate(todo):
            a, b = int(m["D"] - 3 * DAY), int(m["D"] + 3600)
            rows = []
            for path in (f"historical/markets/{m['ticker']}/candlesticks", f"series/{m['series']}/markets/{m['ticker']}/candlesticks"):
                d = cl.get(path, {"start_ts": a, "end_ts": b, "period_interval": 1440}) or {}
                rows = [[int(c["end_period_ts"]), g(c.get("yes_bid")), g(c.get("yes_ask"))] for c in d.get("candlesticks") or []]
                if rows:
                    break
            fh.write(json.dumps(dict(ticker=m["ticker"], candles=rows)) + "\n")
            if (i + 1) % 500 == 0:
                fh.flush()
                log(f"part {part}: candles {i + 1}/{len(todo)}")
    log(f"fetch part {part} done")


def entries(U, C, band, side, shift=0):
    out = []
    for m in U:
        d = m["D"] - shift * DAY
        if ts(m["open_time"]) >= d:
            continue
        q = [(t, b, a) for t, b, a in C.get(m["ticker"]) or [] if d - DAY < t <= d and b is not None and a is not None and 0 < a - b <= 0.10]
        if not q:
            continue
        t, b, a = max(q)
        p = (a + b) / 2
        if not band[0] <= p <= band[1]:
            continue
        buy = 1 - b if side == "no" else a
        won = m["result"] == side
        out.append(dict(ticker=m["ticker"], event=m["event"], d=d, p=p, buy=buy, fee=taker_fee(buy, 100), no=1.0 if won else 0.0,
                        days=max(1.0, (ts(m["close_time"]) - d) / DAY), category=m["series"]))
    return out


def run():
    U, cnt = universe()
    C = read_candles()
    rule = lambda r: bool(r.get("trades")) and r["mean_per_event"] > 0 and (r["t_events"] or 0) >= 2 and r["half1"] > 0 and r["half2"] > 0
    pv = lambda r: 0.5 * math.erfc((r.get("t_events") or 0) / math.sqrt(2)) if r.get("trades") else 1.0
    T = {"T1_earnings_no_5_40": stats(entries(U["earnings"], C, (0.05, 0.40), "no")),
         "T2_other_no_5_40": stats(entries(U["other"], C, (0.05, 0.40), "no")),
         "T3_earnings_yes_60_95": stats(entries(U["earnings"], C, (0.60, 0.95), "yes"))}
    ps = sorted(((k, pv(r)) for k, r in T.items()), key=lambda x: x[1])
    holm, alive = {}, True
    for k, (name, p) in enumerate(ps):
        alive = alive and p <= 0.05 / (len(ps) - k)
        holm[name] = alive
    rep = dict(declared="kbot/kalshi_mentions.py docstring", counts=cnt,
               sampled={g: len(v) for g, v in U.items()}, with_candles={g: sum(1 for m in v if C.get(m["ticker"])) for g, v in U.items()},
               tests={k: dict(r, PASS=rule(r) and holm[k]) for k, r in T.items()}, one_sided_p=dict(ps), holm=holm,
               reported={f"{g}_{s}_{lo}_{hi}": stats(entries(U[g], C, (lo / 100, hi / 100), s))
                         for g in ("earnings", "other") for s, lo, hi in (("no", 2, 4.99), ("no", 40.01, 60), ("yes", 40.01, 60), ("yes", 60, 95))}
               | {f"{g}_no_5_40_day_earlier": stats(entries(U[g], C, (0.05, 0.40), "no", 1)) for g in ("earnings", "other")})
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(rep, indent=1, default=str))
    print(json.dumps({k: v for k, v in rep.items() if k != "reported"}, indent=1, default=str)[:6000])


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["list", "fetch", "run"])
    ap.add_argument("--part", default="0/1")
    a = ap.parse_args(argv)
    k, n = map(int, a.part.split("/"))
    {"list": lambda: lst(k, n), "fetch": lambda: fetch(k, n), "run": run}[a.cmd]()


if __name__ == "__main__":
    main()
