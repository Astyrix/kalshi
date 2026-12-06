"""Out-of-sample replication of the Kalshi deadline-NO rule on deadline
questions that kalshi_nothing's parser did not read.

Declared 2026-12-06 ~04:30 UTC, before any price of these markets was
downloaded or any of their outcomes looked at (only the shapes of their
subtitles were counted).

kbot/kalshi_nothing.py passed on markets whose yes_sub_title reads "Before
<Mon> <day>, <year>" (or "Before <year>"). Kalshi words some deadline
questions differently: "Before July" (no year), "Before Nov 5, 9:00 PM EST"
(a time of day), "By Dec 31, 2026". Those were left out of that test, so
they are an independent sample for the frozen rule. Whole events that
contain any market of kalshi_nothing's universe are dropped, so no event is
in both tests.

Universe (blind to prices and outcomes):
* kalshi_nothing's listing (subtitles starting "Before") whose subtitle
  kalshi_nothing.deadline() does NOT parse, plus kalshi_longdated's listing
  whose subtitle starts "By" (same series: one-off, custom, annual,
  quarterly), settled yes or no, no KXMVE;
* deadline read by DEADLINE2 below: "<Before|By> <Month> [<day>][, <year>]"
  with anything after (a time of day) ignored; the deadline is 00:00 UTC of
  that day for "Before" and of the next day for "By" (by the end of the
  day); with no day, the 1st of the month; with no year, the first such date
  after the market's open_time; other wordings ("Before the 2025-26 season",
  "Before 9:00 PM ET") are counted and left out;
* deadline from 2024-01-01 to 2026-11-15; events with any market in
  kalshi_nothing's universe dropped.

Entry, trade, costs and rule: exactly kalshi_nothing's (1st of each month
00:00 UTC, 2024-01-01 .. 2026-11-01; open 2+ days, deadline 7+ days ahead;
daily candle in the 48 h before with YES bid/ask <= 10c apart, p = mid; first
snapshot in band; NO at 1 - YES bid plus the taker fee; held to settlement).

Test, once: band 5-40c, profit summed per event; PASS if the mean per event
is above 0, t over events >= 2 and both halves positive. Reported only: band
2-5c, band 40-60c, by wording ("Before" vs "By"), by category.

  python -m kbot.deadline_oos fetch
  python -m kbot.deadline_oos run
"""
from __future__ import annotations

import argparse
import gzip
import json
import re
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

from . import kalshi_longdated as LD
from . import kalshi_nothing as KN
from .kalshi_nothing import Quick, f, log, stats, taker_fee, ts

DATA = Path("data/deadline_oos")
REPORT = Path("reports/deadline_oos.json")
DL_MIN, DL_MAX = "2024-01-01", "2026-11-15"
MONTHS = {m: i + 1 for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"])}
DEADLINE2 = re.compile(r"^\s*(?P<w>before|by)\s+(?P<mon>jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|"
                       r"sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\b\.?"
                       r"(?:\s+(?P<day>\d{1,2})(?:st|nd|rd|th)?\b)?(?:,?\s+(?P<year>20\d\d)\b)?", re.I)


def deadline2(sub, open_time):
    m = DEADLINE2.match(sub or "")
    if not m:
        return None, None
    mon, day = MONTHS[m.group("mon").lower()[:3]], int(m.group("day") or 1)
    o = datetime.fromtimestamp(ts(open_time), timezone.utc)
    try:
        if m.group("year"):
            d = datetime(int(m.group("year")), mon, day, tzinfo=timezone.utc)
        else:
            d = datetime(o.year, mon, day, tzinfo=timezone.utc)
            if d <= o:
                d = datetime(o.year + 1, mon, day, tzinfo=timezone.utc)
    except ValueError:
        return None, None
    w = m.group("w").lower()
    return d.timestamp() + (86400 if w == "by" else 0), w


def snaps():
    out, y, mo = [], 2024, 1
    while (y, mo) <= (2026, 11):
        out.append(datetime(y, mo, 1, tzinfo=timezone.utc).timestamp())
        y, mo = (y + 1, 1) if mo == 12 else (y, mo + 1)
    return out


def want(m, S):
    o, c = ts(m["open_time"]), ts(m["close_time"])
    return [d for d in S if o + 2 * 86400 <= d < c and m["deadline"] - d >= 7 * 86400]


def universe():
    orig, _ = KN.universe()
    orig_events = {m["event"] for m in orig}
    lo, hi = ts(DL_MIN + "T00:00:00Z"), ts(DL_MAX + "T00:00:00Z")
    S = snaps()
    out, seen, cnt = [], set(), defaultdict(int)

    def rows():
        for fp in sorted(KN.DATA.glob("markets_*.jsonl.gz")):
            try:
                for line in gzip.open(fp, "rt"):
                    yield json.loads(line)
            except (EOFError, OSError, ValueError):
                pass
        for m in LD.listed():
            if (m.get("sub") or "").lower().startswith("by"):
                yield m

    for m in rows():
        if m["ticker"] in seen or m["event"].startswith("KXMVE"):
            continue
        seen.add(m["ticker"])
        sub = m.get("sub") or ""
        if sub.lower().startswith("before") and KN.deadline(sub) is not None:
            continue                                    # kalshi_nothing's own universe
        if not m.get("open_time") or not m.get("close_time"):
            continue
        dl, w = deadline2(sub, m["open_time"])
        if dl is None:
            cnt["unparsed"] += 1
            continue
        if not lo <= dl < hi:
            cnt["deadline_out_of_window"] += 1
            continue
        if m.get("result") not in ("yes", "no"):
            cnt["not_settled"] += 1
            continue
        if m["event"] in orig_events:
            cnt["event_in_original_test"] += 1
            continue
        m["deadline"], m["wording"] = dl, w
        if not want(m, S):
            cnt["never_open_on_an_entry_date"] += 1
            continue
        out.append(m)
    cnt["markets"], cnt["events"] = len(out), len({m["event"] for m in out})
    return out, dict(cnt)


def read_candles():
    C = {}
    for fp in sorted(DATA.glob("candles*.jsonl.gz")):
        try:
            for line in gzip.open(fp, "rt"):
                x = json.loads(line)
                C[x["ticker"]] = x["candles"]
        except (EOFError, OSError, ValueError):
            pass
    return C


def fetch():
    DATA.mkdir(parents=True, exist_ok=True)
    U, cnt = universe()
    S = snaps()
    done = set(read_candles())
    todo = [m for m in U if m["ticker"] not in done]
    log(f"{len(U)} markets {cnt}; {len(todo)} to fetch")
    cl = Quick(0.2)
    g = lambda o: f((o or {}).get("close_dollars", (o or {}).get("close")))
    with gzip.open(DATA / f"candles_{int(time.time())}.jsonl.gz", "wt") as fh:
        for i, m in enumerate(todo):
            w = want(m, S)
            a, b = int(w[0] - 3 * 86400), int(w[-1] + 3600)
            rows = []
            for path in (f"historical/markets/{m['ticker']}/candlesticks", f"series/{m['series']}/markets/{m['ticker']}/candlesticks"):
                d = cl.get(path, {"start_ts": a, "end_ts": b, "period_interval": 1440}) or {}
                rows = [[int(c["end_period_ts"]), g(c.get("yes_bid")), g(c.get("yes_ask"))] for c in d.get("candlesticks") or []]
                if rows:
                    break
            fh.write(json.dumps(dict(ticker=m["ticker"], candles=rows)) + "\n")
            if (i + 1) % 100 == 0:
                fh.flush()
                log(f"candles {i + 1}/{len(todo)}")
    log("fetch done")


def entries(U, C, band):
    S = snaps()
    out = []
    for m in U:
        cs = C.get(m["ticker"]) or []
        for d in want(m, S):
            q = [(t, b, a) for t, b, a in cs if d - 48 * 3600 < t <= d and b is not None and a is not None and 0 < a - b <= 0.10]
            if not q:
                continue
            t, b, a = max(q)
            p = (a + b) / 2
            if band[0] <= p <= band[1]:
                buy = 1 - b
                out.append(dict(ticker=m["ticker"], event=m["event"], d=d, p=p, buy=buy, fee=taker_fee(buy, 100),
                                no=1.0 if m["result"] == "no" else 0.0, days=max(1.0, (ts(m["close_time"]) - d) / 86400),
                                category=m.get("category"), wording=m["wording"]))
                break
    return out


def run():
    U, cnt = universe()
    C = read_candles()
    E = entries(U, C, (0.05, 0.40))
    main = stats(E)
    ok = bool(main.get("trades")) and main["mean_per_event"] > 0 and (main["t_events"] or 0) >= 2 and main["half1"] > 0 and main["half2"] > 0
    rep = dict(declared="kbot/deadline_oos.py docstring", counts=cnt, with_candles=sum(1 for m in U if C.get(m["ticker"])),
               primary=main, PASS=ok,
               reported=dict(band_2_5c=stats(entries(U, C, (0.02, 0.0499))), band_40_60c=stats(entries(U, C, (0.4001, 0.60))),
                             before=stats([e for e in E if e["wording"] == "before"]), by=stats([e for e in E if e["wording"] == "by"])))
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(rep, indent=1, default=str))
    print(json.dumps(rep, indent=1, default=str))


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["fetch", "run"])
    a = ap.parse_args(argv)
    {"fetch": fetch, "run": run}[a.cmd]()


if __name__ == "__main__":
    main()
