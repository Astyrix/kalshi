"""Long-dated Kalshi markets that are NOT deadline questions: is YES priced too high?

Declared 2026-12-05 ~22:40 UTC, before any of this listing, price or outcome
data was downloaded (only the field names of one settled market were read).

Why: kbot/kalshi_nothing.py passed both of its declared tests: on Kalshi's
"Before <date>" markets YES was priced too high at every band from 5c to 60c.
Its Polymarket twin (kbot/poly_nothing.py) failed, and so did the Polymarket
far tail outside deadline questions (kbot/poly_tail.py). This asks whether the
Kalshi bias belongs to deadline questions or to long-dated Kalshi markets in
general (who wins an award, how many of X this year, will Y be confirmed...).
A pass would widen the forward-tested strategy; a fail would say the edge is
specific to "Before <date>" questions.

Prior exposure, stated plainly: the all-category mass search (kbot/mass_search
--source all) saw hourly prices of every Kalshi market closing Oct 6 - Dec 4
2026 (part of this universe's end); it found two tail-NO rules, and the
politics one (YES under 5c) then failed on Jul - Oct 2026. The calibration
study saw late prices of 32k mostly short-dated markets. Neither looked at
monthly snapshots of long-dated markets, and nothing below was chosen from
them.

Universe (blind to prices and outcomes):
* the same series as kalshi_nothing: frequency one_off, custom, annual or
  quarterly in Kalshi's series list (all categories);
* every market listed by historical/markets or markets?status=settled,
  deduplicated by ticker, result yes or no, no multivariate (KXMVE) combos;
* yes_sub_title does NOT start with "Before" (those are kalshi_nothing's);
* close_time from 2024-08-01 to 2026-11-15;
* has latest_expiration_time (set when the market is created; markets without
  it are counted and left out);
* open on at least one entry date (as below);
* sample: whole events in order of SHA-1 of the event ticker until 12,000
  markets (so the download stays near an hour).

Entry (calendar-based, so it cannot depend on when a market resolves): on the
1st of each month 00:00 UTC from 2024-08-01 to 2026-11-01, a market of the
sample that is open (open_time at least 2 days before, close_time after) with
latest_expiration_time at least 7 days after, and a daily candle ending in
the 48 hours before with a YES bid and ask no more than 10c apart: p = their
midpoint. A market is traded once, at its first snapshot with p in the band.
Buy NO at the NO ask (1 - YES bid) plus Kalshi's taker fee (rounded up per 100
contracts), hold to settlement (1 if NO), 1 contract a trade. Exactly
kalshi_nothing's entries and costs, with latest_expiration_time in place of
the deadline.

Primary test, once: band 5c <= p <= 40c. Profit summed per event (many
candidates of one event move together). PASS if the mean per event is above
0, t over events >= 2, and both halves (trades before and from the median
entry date) are positive in total.

Second test: band 2c <= p < 5c, same rule. The two are judged with Holm at 5%
(one-sided p from t over events, normal).

Reported, not part of the verdict: band 40-60c; by category; by strike_type;
events with one market vs several; by year; t over entry months; return per
year of capital held; largest losing events.

  python -m kbot.kalshi_longdated list --part 0/2   # and 1/2, at most 2 streams
  python -m kbot.kalshi_longdated fetch
  python -m kbot.kalshi_longdated run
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

from .kalshi_nothing import FREQ, Quick, entries, f, log, snaps, stats, ts, want

DATA = Path("data/kalshi_longdated")
REPORT = Path("reports/kalshi_longdated.json")
CLOSE_MIN, CLOSE_MAX = "2024-08-01", "2026-11-15"
N_SAMPLE = 12000


def lst(part=0, parts=1):
    DATA.mkdir(parents=True, exist_ok=True)
    cl = Quick(0.15)
    ss = sorted((s for s in (cl.get("series", {}) or {}).get("series") or [] if s.get("frequency") in FREQ), key=lambda s: s["ticker"])
    ss = ss[part::parts]
    sf = DATA / f"series_done_{part}_of_{parts}.json"      # one file per slice; a later, finer slice (1/4 and 3/4 of 1/2) skips what any run finished
    done = set()
    for fp in DATA.glob("series_done_*.json"):
        try:
            done |= set(json.loads(fp.read_text()))
        except ValueError:
            pass
    mine = set()
    log(f"{len(ss)} series, {len(done)} done")
    n = 0
    with gzip.open(DATA / f"markets_{part}_{int(time.time())}.jsonl.gz", "wt") as fh:      # a new file per run: a killed run leaves a truncated gzip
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
                        sub = m.get("yes_sub_title") or ""
                        if m["ticker"] in seen or m["event_ticker"].startswith("KXMVE") or sub.lower().startswith("before"):
                            continue
                        seen.add(m["ticker"])
                        fh.write(json.dumps(dict(ticker=m["ticker"], event=m["event_ticker"], series=t, sub=sub,
                                                 category=s.get("category"), strike_type=m.get("strike_type"),
                                                 open_time=m.get("open_time"), close_time=m.get("close_time"),
                                                 latest=m.get("latest_expiration_time"), result=m.get("result"))) + "\n")
                        n += 1
                    cursor = d.get("cursor")
                    if not cursor or not ms:
                        break
            mine.add(t)
            if i % 100 == 0:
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
        except (EOFError, OSError):             # a run stopped at the time limit: keep what was flushed
            pass


def universe():
    lo, hi = ts(CLOSE_MIN + "T00:00:00Z"), ts(CLOSE_MAX + "T00:00:00Z")
    S = snaps()
    ev, seen, cnt = defaultdict(list), set(), defaultdict(int)
    for m in listed():
        if m["ticker"] in seen:
            continue
        seen.add(m["ticker"])
        c = ts(m.get("close_time"))
        if not c or not lo <= c < hi:
            continue
        if m.get("result") not in ("yes", "no"):
            cnt["in_window_not_settled"] += 1
            continue
        if not m.get("latest") or not m.get("open_time"):
            cnt["no_latest_expiration"] += 1
            continue
        m["deadline"] = ts(m["latest"])        # kalshi_nothing.want() reads the horizon from "deadline"
        if not want(m, S):
            cnt["never_open_on_an_entry_date"] += 1
            continue
        ev[m["event"]].append(m)
    cnt["events"], cnt["markets"] = len(ev), sum(len(v) for v in ev.values())
    out = []
    for e in sorted(ev, key=lambda e: hashlib.sha1(e.encode()).hexdigest()):
        if len(out) >= N_SAMPLE:
            break
        out += ev[e]
    for m in out:
        m["n_in_event"] = len(ev[m["event"]])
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
    S = snaps()
    done = set(read_candles())
    todo = [m for m in U if m["ticker"] not in done][part::parts]       # --part k/n: n download streams, each its own file
    log(f"{len(U)} markets sampled {cnt}; {len(todo)} to fetch")
    cl = Quick(0.2)
    g = lambda o: f((o or {}).get("close_dollars", (o or {}).get("close")))
    with gzip.open(DATA / f"candles_{int(time.time())}_{part}.jsonl.gz", "wt") as fh:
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
            if (i + 1) % 500 == 0:
                fh.flush()
                log(f"candles {i + 1}/{len(todo)}")
    log("fetch done")


def run():
    U, cnt = universe()
    C = read_candles()
    rule = lambda r: bool(r.get("trades")) and r["mean_per_event"] > 0 and (r["t_events"] or 0) >= 2 and r["half1"] > 0 and r["half2"] > 0
    pv = lambda r: 0.5 * math.erfc((r.get("t_events") or 0) / math.sqrt(2)) if r.get("trades") else 1.0
    E = entries(U, C, (0.05, 0.40))
    main, tail = stats(E), stats(entries(U, C, (0.02, 0.0499)))
    ps = sorted([("primary", pv(main)), ("tail_2_5c", pv(tail))], key=lambda x: x[1])
    holm, alive = {}, True
    for k, (name, p) in enumerate(ps):
        alive = alive and p <= 0.05 / (len(ps) - k)
        holm[name] = alive
    by_m = {m["ticker"]: m for m in U}
    st = defaultdict(list)
    for e in E:
        st[by_m[e["ticker"]].get("strike_type") or "none"].append(e)
    one = [e for e in E if by_m[e["ticker"]]["n_in_event"] == 1]
    many = [e for e in E if by_m[e["ticker"]]["n_in_event"] > 1]
    evp = defaultdict(float)
    for e in E:
        evp[e["event"]] += e["no"] - e["buy"] - e["fee"]
    rep = dict(declared="kbot/kalshi_longdated.py docstring", counts=cnt, sampled=len(U),
               with_candles=sum(1 for m in U if C.get(m["ticker"])),
               primary=main, PASS=rule(main) and holm["primary"], tail_2_5c=tail, PASS2=rule(tail) and holm["tail_2_5c"],
               one_sided_p=dict(ps), holm=holm,
               reported=dict(band_40_60c=stats(entries(U, C, (0.4001, 0.60))),
                             by_strike_type={k: stats(v) for k, v in sorted(st.items(), key=lambda kv: -len(kv[1]))},
                             single_market_events=stats(one), multi_market_events=stats(many)),
               worst_events=sorted(((k, round(v, 2)) for k, v in evp.items()), key=lambda kv: kv[1])[:15])
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(rep, indent=1, default=str))
    print(json.dumps(rep, indent=1, default=str))


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["list", "fetch", "run"])
    ap.add_argument("--part", default="0/1")
    a = ap.parse_args(argv)
    k, n = map(int, a.part.split("/"))
    {"list": lambda: lst(k, n), "fetch": lambda: fetch(k, n), "run": run}[a.cmd]()


if __name__ == "__main__":
    main()
