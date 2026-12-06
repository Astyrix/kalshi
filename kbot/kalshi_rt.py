"""Rotten Tomatoes score markets on Kalshi: is YES on "above N" overpriced early?

Declared 2026-12-06, before any price or outcome of these markets was
downloaded for this test (only the series list and the metadata of one
market, KXRT-DIG-48).

Why: Kalshi's liquidity-program history (reports/lip_hist.json) shows makers
made money on their fills in KXRT (+1.16c a contract, t 1.78), so takers there
lose. A known reason they could: a film's Tomatometer usually starts high (the
first reviews come from festival and fan-leaning critics) and drifts down as
more reviews arrive. A market that anchors on today's score then overprices
"above N" rungs.

Prior exposure: these markets were inside two earlier universes: the
all-category hourly mass search (closing Oct 6 - Dec 4 2026, category only as
a coarse code; no rule about them) and kalshi_longdated (custom and one-off
series sampled on the first of each month; RT markets live about a week, so
few were open on those dates). lip_hist saw makers' P&L per series only.

Universe (blind to prices and outcomes):
* series whose title contains "Rotten Tomatoes" or "Tomatometer", plus KXRT;
  titles mentioning audience, popcorn or "verified hot" are left out (other
  scores);
* every market listed by historical/markets or markets?status=settled,
  result yes or no, close_time before 2026-11-15, with strike_type greater /
  greater_or_equal (or, for old series without a strike type, a subtitle
  "Above N" / "At least N" / "N or higher");
* all of them (no sampling).

Entries, once per market per test, at the ask + Kalshi's taker fee (rounded up
per 100 contracts), held to settlement, 1 contract:
  T1 early: d = 00:00 UTC of the first day starting at least 12 h after the
     market opened; the market must close at least 2 days after d. Buy NO when
     the YES mid at the daily candle ending in the 24 h up to d is 10-90c, with
     bid and ask no more than 10c apart.
  T2 late: d = 00:00 UTC of the close day minus 1 day; same band and checks.
Profit summed per film (event). PASS: mean per event > 0, t over events >= 2,
both halves (by median entry date) positive; Holm at 5% over T1 and T2.

Reported, not part of the verdict: bands 10-40 / 40-60 / 60-90; YES instead
of NO; by year; days from entry to close.

  python -m kbot.kalshi_rt list
  python -m kbot.kalshi_rt fetch
  python -m kbot.kalshi_rt run
"""
from __future__ import annotations

import argparse
import gzip
import json
import math
import re
import time
from collections import defaultdict
from pathlib import Path

from .kalshi_nothing import Quick, f, log, stats, taker_fee, ts

DATA = Path("data/kalshi_rt")
REPORT = Path("reports/kalshi_rt.json")
CLOSE_MAX = "2026-11-15"
DAY = 86400
ABOVE = re.compile(r"(?:above|at least|over|higher than)\s*(\d+)|(\d+)\s*%?\s*or (?:higher|more|above)", re.I)
OTHER_SCORE = re.compile(r"audience|popcorn|verified", re.I)


def series(cl):
    ss = (cl.get("series", {}) or {}).get("series") or []
    out = [s for s in ss if (re.search(r"rotten tomatoes|tomatometer", s.get("title") or "", re.I) or s["ticker"] == "KXRT")
           and not OTHER_SCORE.search(s.get("title") or "")]
    return sorted(out, key=lambda s: s["ticker"])


def lst():
    DATA.mkdir(parents=True, exist_ok=True)
    cl = Quick(0.15)
    ss = series(cl)
    log(f"{len(ss)} series")
    n = 0
    with gzip.open(DATA / f"markets_{int(time.time())}.jsonl.gz", "wt") as fh:
        for i, s in enumerate(ss):
            t, seen = s["ticker"], set()
            for path, extra in (("historical/markets", {}), ("markets", {"status": "settled"})):
                cursor = None
                for _ in range(100):
                    p = {"series_ticker": t, "limit": 1000} | extra
                    if cursor:
                        p["cursor"] = cursor
                    d = cl.get(path, p) or {}
                    ms = d.get("markets") or []
                    for m in ms:
                        if m["ticker"] in seen:
                            continue
                        seen.add(m["ticker"])
                        fh.write(json.dumps(dict(ticker=m["ticker"], event=m["event_ticker"], series=t, open_time=m.get("open_time"),
                                                 close_time=m.get("close_time"), result=m.get("result"), strike_type=m.get("strike_type"),
                                                 sub=m.get("yes_sub_title"))) + "\n")
                        n += 1
                    cursor = d.get("cursor")
                    if not cursor or not ms:
                        break
            if i % 20 == 0:
                fh.flush()
                log(f"series {i + 1}/{len(ss)}: {n} markets")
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


def universe():
    hi = ts(CLOSE_MAX + "T00:00:00Z")
    out, seen, cnt = [], set(), defaultdict(int)
    for m in listed():
        if m["ticker"] in seen:
            continue
        seen.add(m["ticker"])
        c, o = ts(m.get("close_time")), ts(m.get("open_time"))
        if not c or not o or c >= hi:
            continue
        if m.get("result") not in ("yes", "no"):
            cnt["not_settled"] += 1
            continue
        if m.get("strike_type") not in ("greater", "greater_or_equal") and not (not m.get("strike_type") and ABOVE.search(m.get("sub") or "")):
            cnt["not_above_rung"] += 1
            continue
        m["c"], m["o"] = c, o
        out.append(m)
    cnt["markets"], cnt["events"] = len(out), len({m["event"] for m in out})
    return out, dict(cnt)


def d_early(m):
    return ((m["o"] + 12 * 3600) // DAY + 1) * DAY if (m["o"] + 12 * 3600) % DAY else (m["o"] + 12 * 3600)


def d_late(m):
    return (m["c"] // DAY) * DAY - DAY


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
    log(f"{len(U)} markets {cnt}; {len(todo)} to fetch")
    cl = Quick(0.2)
    g = lambda o: f((o or {}).get("close_dollars", (o or {}).get("close")))
    with gzip.open(DATA / f"candles_{int(time.time())}.jsonl.gz", "wt") as fh:
        for i, m in enumerate(todo):
            a, b = int(m["o"]), int(m["c"] + 3600)
            rows = []
            for path in (f"historical/markets/{m['ticker']}/candlesticks", f"series/{m['series']}/markets/{m['ticker']}/candlesticks"):
                d = cl.get(path, {"start_ts": a, "end_ts": b, "period_interval": 1440}) or {}
                rows = [[int(c["end_period_ts"]), g(c.get("yes_bid")), g(c.get("yes_ask"))] for c in d.get("candlesticks") or []]
                if rows:
                    break
            fh.write(json.dumps(dict(ticker=m["ticker"], candles=rows)) + "\n")
            if (i + 1) % 250 == 0:
                fh.flush()
                log(f"candles {i + 1}/{len(todo)}")
    log("fetch done")


def entries(U, C, band, side, when):
    out = []
    for m in U:
        d = d_early(m) if when == "early" else d_late(m)
        if when == "early" and m["c"] < d + 2 * DAY:
            continue
        if m["o"] >= d or m["c"] <= d:
            continue
        q = [(t, b, a) for t, b, a in C.get(m["ticker"]) or [] if d - DAY < t <= d and b is not None and a is not None and 0 < a - b <= 0.10]
        if not q:
            continue
        t, b, a = max(q)
        p = (a + b) / 2
        if not band[0] <= p <= band[1]:
            continue
        buy = 1 - b if side == "no" else a
        out.append(dict(ticker=m["ticker"], event=m["event"], d=d, p=p, buy=buy, fee=taker_fee(buy, 100),
                        no=1.0 if m["result"] == side else 0.0, days=max(1.0, (m["c"] - d) / DAY), category=m["series"]))
    return out


def run():
    U, cnt = universe()
    C = read_candles()
    rule = lambda r: bool(r.get("trades")) and r["mean_per_event"] > 0 and (r["t_events"] or 0) >= 2 and r["half1"] > 0 and r["half2"] > 0
    pv = lambda r: 0.5 * math.erfc((r.get("t_events") or 0) / math.sqrt(2)) if r.get("trades") else 1.0
    T = {"T1_early_no_10_90": stats(entries(U, C, (0.10, 0.90), "no", "early")),
         "T2_late_no_10_90": stats(entries(U, C, (0.10, 0.90), "no", "late"))}
    ps = sorted(((k, pv(r)) for k, r in T.items()), key=lambda x: x[1])
    holm, alive = {}, True
    for k, (name, p) in enumerate(ps):
        alive = alive and p <= 0.05 / (len(ps) - k)
        holm[name] = alive
    rep = dict(declared="kbot/kalshi_rt.py docstring", counts=cnt, with_candles=sum(1 for m in U if C.get(m["ticker"])),
               tests={k: dict(r, PASS=rule(r) and holm[k]) for k, r in T.items()}, one_sided_p=dict(ps), holm=holm,
               reported={f"{w}_{s}_{lo}_{hi}": stats(entries(U, C, (lo / 100, hi / 100), s, w))
                         for w in ("early", "late") for s in ("no", "yes") for lo, hi in ((10, 40), (40.01, 60), (60.01, 90), (10, 90))})
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(rep, indent=1, default=str))
    print(json.dumps({k: v for k, v in rep.items() if k != "reported"}, indent=1, default=str)[:5000])


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["list", "fetch", "run"])
    a = ap.parse_args(argv)
    {"list": lst, "fetch": fetch, "run": run}[a.cmd]()


if __name__ == "__main__":
    main()
