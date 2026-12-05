"""Backward out-of-sample test of the 2 frozen all-category tail-NO rules.

Declared 2026-12-04, after the rules were frozen (kbot/all_rules.json) and
before any of this data was downloaded or looked at (only the endpoint and the
listing page format were probed).

The search used markets closing 2026-10-06 to 2026-12-04. Markets that closed
earlier never entered it, so they are an independent test of the two rules
going backward in time. Kalshi serves them from its historical endpoints
(listing with close-time filters; one candlestick request per market).

Universe: settled yes/no markets with close time 2026-07-01 00:00 to
2026-10-05 00:00 UTC, no multivariate combos, not in the search's EXCLUDE set
or prefixes, in one of two groups:
* A: series in category group 1 (Politics, Elections, World), the only
  category rule 0 can fire in;
* B: any other category, only events with at least one market whose price
  structure is not "linear_cent" (a 1c-tick market cannot quote a spread
  under 1c, which rule 1 requires; float32 1c is the bin edge itself).
In each group: whole events, at most 4,000 markets per series, events taken in
order of the SHA-1 of the event ticker (blind to prices and outcomes), and at
most BUDGET[group] markets in total, events again in SHA-1 order.

Data, rows, features, trade and costs: exactly kbot.all_mass (hourly candles
over the last 169 hours, rows at the declared hours-left points, NO bought at
ask + 1c, at most 99c, taker fee on 10 contracts, held to settlement), binned
as float32 with the frozen edges in kbot/all_rules.json.

Test, once:
* each rule: one trade per market (its first qualifying row in time), profit
  summed per close day (ET), t over days, one-sided p from the normal;
* a rule passes if its mean is above 0 and it survives Holm at 5% over the 2
  rules;
* also reported: trades, losses, net, worst day, by month and by category.
Nothing is tuned on this data; a failing rule is reported as failing and its
forward paper test keeps running unchanged.

Listing note (added before any candle or price was fetched): the historical
listing ignores min_close_ts and runs newest-OPENED first, so the global pass
was stopped once it reached markets opened 2026-06-14 (in-window share near 0).
Markets opened earlier that close in the window (long-lived: elections, awards)
are then found per series ("list2"): every series not excluded, except busy
short-lived ones (50+ markets listed, none open 14 days or more), paged until a
whole page closed before the window and opened before 2026-06-14, at most 60
pages. The universe definition above is unchanged.

Fetch note (2026-12-05): the first candle download read the live endpoint's
field names (close_dollars, volume_fp); historical candles use close and
volume, so every stored quote was empty and the first run found 0 rows for
both rules (it revealed nothing about them). The parser was fixed, the empty
files deleted and the candles fetched again; the run is then made once.

  python -m kbot.all_oos list
  python -m kbot.all_oos list2
  python -m kbot.all_oos fetch --part 0/2      # and --part 1/2, separate files
  python -m kbot.all_oos run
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

from .all_mass import CAT_GROUP, ET, NAMES, Slow, event_mids, excluded, market_rows, series_of, ts
from .weather_data import f
from .weather_paper import in_box

DATA = Path("data/allk_oos")
MIN_CLOSE, MAX_CLOSE = "2026-07-01", "2026-10-05"
CAP = 4000
BUDGET = {"A": 150_000, "B": 60_000}
RULES = Path(__file__).with_name("all_rules.json")


def list_markets():
    DATA.mkdir(parents=True, exist_ok=True)
    cl = Slow(0.35)
    out, state = DATA / "markets.jsonl.gz", DATA / "list_cursor.json"
    cursor, n, pages = None, 0, 0
    if state.exists():
        st = json.loads(state.read_text())
        if st.get("done"):
            print("listing already complete")
            return
        cursor, n = st["cursor"], st["n"]
    t0 = time.time()
    while True:
        pages += 1
        p = {"min_close_ts": ts(MIN_CLOSE), "max_close_ts": ts(MAX_CLOSE), "limit": 1000, "mve_filter": "exclude"}
        if cursor:
            p["cursor"] = cursor
        d = cl.get("historical/markets", p)
        ms = d.get("markets") or []
        with gzip.open(out, "at") as fh:
            for m in ms:
                s = series_of(m["event_ticker"])
                if excluded(s) or m.get("result") not in ("yes", "no"):
                    continue
                fh.write(json.dumps(dict(
                    ticker=m["ticker"], event=m["event_ticker"], series=s, strike_type=m.get("strike_type"),
                    open_ts=ts(m["open_time"]), close_ts=ts(m["close_time"]), result=m["result"],
                    pls=m.get("price_level_structure"))) + "\n")
                n += 1
        cursor = d.get("cursor")
        done = not cursor or not ms
        state.write_text(json.dumps(dict(cursor=cursor, n=n, done=done)))
        if done:
            print(f"listing done: {n} markets kept, {pages} pages ({time.time() - t0:.0f}s)", flush=True)
            return
        if pages % 100 == 0:
            print(f"  {pages} pages, kept {n} ({time.time() - t0:.0f}s)", flush=True)


def list_series(part=0, parts=1):
    """Per-series pass for markets opened before the global pass stopped (see the listing note).
    Part k of n scans every n-th remaining series into its own files (parts never share a file)."""
    cats = json.loads(Path("data/allk/series.json").read_text())
    span, cnt, known = defaultdict(float), defaultdict(int), set()
    with gzip.open(DATA / "markets.jsonl.gz", "rt") as fh:
        for l in fh:
            m = json.loads(l)
            cnt[m["series"]] += 1
            known.add(m["ticker"])
            span[m["series"]] = max(span[m["series"]], (m["close_ts"] - m["open_ts"]) / 86400)
    todo = sorted(s for s in cats if not excluded(s) and not (cnt[s] >= 50 and span[s] < 14))
    done = set()
    for fp in DATA.glob("list2_done*.json"):
        done |= set(json.loads(fp.read_text()))
    for fp in DATA.glob("markets_extra*.jsonl.gz"):
        try:
            with gzip.open(fp, "rt") as fh:
                for l in fh:
                    known.add(json.loads(l)["ticker"])
        except (EOFError, OSError, ValueError):
            pass
    todo = [s for s in todo if s not in done][part::parts]
    state, out = DATA / f"list2_done_{part}.json", DATA / f"markets_extra_{part}.jsonl.gz"
    mine = set(json.loads(state.read_text())) if state.exists() else set()
    print(f"list2 part {part}/{parts}: {len(todo)} series to scan ({len(done)} done)", flush=True)
    lo, stop_open = ts(MIN_CLOSE), ts("2026-06-14")
    cl, t0, added = Slow(0.25), time.time(), 0
    for i, s in enumerate(todo):
        cursor, rows = None, []
        for _ in range(60):
            p = {"series_ticker": s, "limit": 1000}
            if cursor:
                p["cursor"] = cursor
            d = cl.get("historical/markets", p) or {}
            ms = d.get("markets") or []
            for m in ms:
                if m["ticker"] in known or m.get("result") not in ("yes", "no") or m["event_ticker"].startswith("KXMVE"):
                    continue
                known.add(m["ticker"])
                rows.append(dict(ticker=m["ticker"], event=m["event_ticker"], series=s,
                                 strike_type=m.get("strike_type"), open_ts=ts(m["open_time"]),
                                 close_ts=ts(m["close_time"]), result=m["result"],
                                 pls=m.get("price_level_structure")))
            cursor = d.get("cursor")
            if not cursor or not ms or all(ts(m["close_time"]) < lo and ts(m["open_time"]) < stop_open for m in ms):
                break
        if rows:
            with gzip.open(out, "at") as fh:
                for r in rows:
                    fh.write(json.dumps(r) + "\n")
            added += len(rows)
        mine.add(s)
        if i % 200 == 0 or i == len(todo) - 1:
            state.write_text(json.dumps(sorted(mine)))
            print(f"  list2 {i + 1}/{len(todo)} series, {added} markets added ({time.time() - t0:.0f}s)", flush=True)
    print(f"list2 done: {added} markets added", flush=True)


def selected():
    """The declared universe: [(group, market dict)], whole events, SHA-1 order, caps and budgets."""
    cache = DATA / "selected.jsonl.gz"
    if cache.exists():
        with gzip.open(cache, "rt") as fh:
            return [json.loads(l) for l in fh]
    cats = json.loads(Path("data/allk/series.json").read_text())
    lo, hi = ts(MIN_CLOSE), ts(MAX_CLOSE)

    def markets():
        for fp in [DATA / "markets.jsonl.gz"] + sorted(DATA.glob("markets_extra*.jsonl.gz")):
            with gzip.open(fp, "rt") as fh:
                for l in fh:
                    try:
                        m = json.loads(l)
                    except ValueError:
                        continue
                    if lo <= m["close_ts"] < hi:
                        yield m

    # pass 1, compact: per event its series, its distinct tickers, and whether any market has sub-cent ticks
    ev = {}
    for m in markets():
        e = ev.setdefault(m["event"], [m["series"], set(), False])
        e[1].add(m["ticker"])
        e[2] = e[2] or m.get("pls") != "linear_cent"
    sha = lambda e: hashlib.sha1(e.encode()).hexdigest()
    pick = {}
    for g in ("A", "B"):
        per_series, total = defaultdict(int), 0
        for e in sorted(ev, key=sha):
            s, tks, subcent = ev[e]
            grp = CAT_GROUP.get(cats.get(s), 5)
            if g == "A" and grp != 1:
                continue
            if g == "B" and (grp == 1 or not subcent):
                continue
            if per_series[s] + len(tks) > CAP or total + len(tks) > BUDGET[g]:
                continue
            per_series[s] += len(tks)
            total += len(tks)
            pick[e] = (g, grp)
    del ev
    # pass 2: the chosen events' markets only
    out, seen = [], set()
    for m in markets():
        if m["event"] in pick and m["ticker"] not in seen:
            seen.add(m["ticker"])
            g, grp = pick[m["event"]]
            out.append(dict(m, group=g, cat=grp))
    with gzip.open(cache, "wt") as fh:
        for m in out:
            fh.write(json.dumps(m) + "\n")
    return out


def candle_file(part):
    return DATA / f"candles_fix_{part}.jsonl.gz"          # the re-fetch (see the fetch note); read after candles_*


def fetch(part, parts):
    """A market is done if a re-fetch file has it, or the first download found no candle for it at all
    (that count did not depend on the misread price field); everything else is fetched again."""
    sel = selected()
    done = set()
    for fp in sorted(DATA.glob("candles_*.jsonl.gz")):
        fix = "candles_fix_" in fp.name
        try:
            with gzip.open(fp, "rt") as fh:
                for l in fh:
                    c = json.loads(l)
                    if fix or not c["candles"]:
                        done.add(c["ticker"])
        except (EOFError, OSError, ValueError):
            pass
    todo = [m for m in sel if m["ticker"] not in done]
    todo = [m for i, m in enumerate(todo) if i % parts == part]
    print(f"part {part}/{parts}: {len(sel)} selected, {len(done)} saved, {len(todo)} to fetch", flush=True)
    cl = Slow(0.3)
    t0 = time.time()
    with gzip.open(candle_file(part), "at") as fh:
        for i, m in enumerate(todo):
            d = cl.get(f"historical/markets/{m['ticker']}/candlesticks",
                       {"start_ts": m["close_ts"] - 169 * 3600, "end_ts": m["close_ts"], "period_interval": 60}) or {}
            rows = []
            for c in d.get("candlesticks") or []:
                yb, ya, pr = c.get("yes_bid") or {}, c.get("yes_ask") or {}, c.get("price") or {}
                g = lambda o: f(o.get("close_dollars", o.get("close")))     # historical candles use "close"
                rows.append([int(c["end_period_ts"]), g(yb), g(ya), g(pr),
                             f(c.get("volume_fp", c.get("volume"))) or 0.0])
            fh.write(json.dumps(dict(ticker=m["ticker"], candles=rows)) + "\n")
            if i % 2000 == 0:
                fh.flush()
                print(f"  part {part}: {i}/{len(todo)} ({time.time() - t0:.0f}s)", flush=True)
    print(f"part {part} done ({time.time() - t0:.0f}s)", flush=True)


def run():
    rules = json.loads(RULES.read_text())
    sel = {m["ticker"]: m for m in selected()}
    for fp in sorted(DATA.glob("candles_*.jsonl.gz")):
        with gzip.open(fp, "rt") as fh:
            for l in fh:
                try:
                    c = json.loads(l)
                except ValueError:
                    continue
                if c["ticker"] in sel:
                    sel[c["ticker"]]["candles"] = [[t, None if a is None else round(a, 4), None if b is None else round(b, 4),
                                                    None if x is None else round(x, 4), v] for t, a, b, x, v in c["candles"]]
    have = [m for m in sel.values() if "candles" in m]
    by_ev = defaultdict(list)
    for m in have:
        by_ev[m["event"]].append(m)
    rows = []                                          # (t, ticker, rule hits, no_hold pnl, close day, month, cat, group)
    for e, ms in by_ev.items():
        evm = event_mids(ms)[e]
        for m in ms:
            won = 1.0 if m["result"] == "yes" else 0.0
            for t, x, ys in market_rows(m, evm, won):
                x32 = [float(v) for v in np.array(x, dtype=np.float32)]
                hits = [i for i, ru in enumerate(rules["rules"]) if in_box(x32, ru, rules["edges"], NAMES)]
                if hits and ys[1] == ys[1]:
                    d = datetime.fromtimestamp(m["close_ts"], ET)
                    rows.append((t, m["ticker"], hits, float(np.float32(ys[1])), d.date().isoformat(),
                                 d.strftime("%Y-%m"), m["cat"], m["group"]))
    rows.sort(key=lambda r: r[0])
    out = dict(selected=len(sel), with_candles=len(have), events=len(by_ev),
               groups={g: sum(1 for m in have if m["group"] == g) for g in ("A", "B")}, rules={})
    pv = []
    for i, ru in enumerate(rules["rules"]):
        seen, tr = set(), []
        for r in rows:
            if i in r[2] and r[1] not in seen:
                seen.add(r[1])
                tr.append(r)
        p = np.array([r[3] for r in tr])
        days = defaultdict(float)
        for r in tr:
            days[r[4]] += r[3]
        dv = np.array(list(days.values()))
        t = float(dv.mean() / (dv.std(ddof=1) / math.sqrt(len(dv)))) if len(dv) > 1 and dv.std(ddof=1) > 0 else 0.0
        pval = 0.5 * math.erfc(t / math.sqrt(2))
        pv.append(pval)
        sub = lambda key: {k: dict(n=len(v), losses=sum(1 for q in v if q < 0), mean_c=round(float(np.mean(v)) * 100, 3))
                           for k, v in sorted(_group(tr, key).items())}
        out["rules"][str(i)] = dict(text=ru["text"], n=len(tr), losses=int((p < 0).sum()) if len(p) else 0,
                                    net_usd_10=round(float(p.sum()) * 10, 2) if len(p) else 0.0,
                                    mean_c=round(float(p.mean()) * 100, 3) if len(p) else None, days=len(dv),
                                    worst_day_usd_10=round(float(dv.min()) * 10, 2) if len(dv) else None,
                                    t_days=round(t, 2), p_one_sided=round(pval, 5),
                                    by_month=sub(5), by_category=sub(6), by_group=sub(7))
    order = np.argsort(pv)
    passed = set()
    for rank, i in enumerate(order):
        if pv[i] <= 0.05 / (len(pv) - rank) and out["rules"][str(i)]["mean_c"] and out["rules"][str(i)]["mean_c"] > 0:
            passed.add(int(i))
        else:
            break
    for i in range(len(pv)):
        out["rules"][str(i)]["passes"] = i in passed
    print(json.dumps(out, indent=1))
    Path("reports").mkdir(exist_ok=True)
    Path("reports/all_oos.json").write_text(json.dumps(out, indent=1))


def _group(tr, k):
    g = defaultdict(list)
    for r in tr:
        g[r[k]].append(r[3])
    return g


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["list", "list2", "fetch", "run"])
    ap.add_argument("--part", default="0/1")
    a = ap.parse_args()
    if a.cmd == "list":
        list_markets()
    elif a.cmd == "list2":
        k, n = map(int, a.part.split("/"))
        list_series(k, n)
    elif a.cmd == "fetch":
        k, n = map(int, a.part.split("/"))
        fetch(k, n)
    else:
        run()
