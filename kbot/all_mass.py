"""All-category Kalshi mass search: every series, one protocol, fixed in advance.

Declared 2026-12-04, before any of this data was downloaded or looked at (only
the count of markets per series was seen, to size the download).

Kalshi's batch candlestick endpoint (markets/candlesticks, 100 tickers a call)
serves markets that settled after its historical cutoff (2026-10-05), which
makes a search over every category practical: sports, politics, economics,
mentions, entertainment, crypto, commodities. Earlier searches covered only BTC
15-minute markets, daily highs, and a few index/FX/commodity ladders.

Universe
* every market settled yes/no with close time 2026-10-06 00:00 to 2026-12-04
  00:00 UTC, excluding multivariate combos (KXMVE*, mve_filter=exclude) and the
  series already searched or tested (EXCLUDE, EXCLUDE_PREFIX below), so the
  holdout is fresh;
* at most CAP markets per series: whole events, taken in order of the SHA-1 of
  the event ticker (blind to prices and outcomes), until the cap is reached.

Data: hourly candles (best YES bid and ask at the close of each hour, last
trade, volume), the last 7 days before close.

Rows: one per market at hours-left 1, 2, 3, 4, 6, 8, 12, 18, 24, 36, 48, 72,
96, 120, 144, 168 (the first hourly quote in each), when quoted on both sides
or one.

Features (NAMES): YES mid, spread, hours left, hours since open, share of the
market's life gone, hour of day (ET), weekday of close (ET), mid change over
1/6/24 h, volume that hour and so far (log), last trade minus mid, the event's
mids summed minus 1, rank in the event by mid (0 = favourite) as a share,
markets quoted in the event, strike type, category group, mid range over the
last 24 h.

Trades (TNAMES): buy YES or NO at ask + 1c (at most 99c) with Kalshi's taker
fee, then hold to settlement, or sell at bid - 1c (fee again) 6 or 24 hours
later (held if the market closes first or no bid is left).

Search: kbot.mass_search unchanged (1-3 feature boxes over 6 quantile bins,
every box of every pair, triples over the 40 best single features).
* discovery: close before 2026-11-08; validation: 2026-11-08 to 2026-11-22;
  holdout: 2026-11-22 to 2026-12-04;
* one trade per market (first qualifying row), t over close days (ET), as in
  the daily search;
* validation: t >= 2.5 and profit in both halves; top 20 distinct to the
  holdout, scored once, Holm at 5% one-sided. No earlier holdout tests are
  counted: none of these series was in an earlier holdout.
A rule that passes goes to a forward paper test before anything else.

Known bias (found 2026-12-07, after the search; nothing re-run or re-tuned):
rows are placed back from each market's actual close. Where the close time
depends on the outcome (touch markets such as KXBTCMINMON close early only when
the price touches; "before <date>" questions close early only on YES), or where
an event resolves at an unscheduled moment (announcements), a live trader could
not know that window, so the rows can miss trades that later lost. The crypto
YES-above-65c box that just missed the holdout is this artifact: its 169 trades
in monthly/yearly min/max markets won every time (+14.4c), while in fixed-close
crypto markets the box made +4.0c on 97 trades with 6 losses. The 2 frozen
tail-NO rules may be flattered the same way; their live paper test, which only
sees the listed close time, is the real check.

  python -m kbot.all_mass list        # settled markets since the cutoff -> data/allk/markets.jsonl.gz
  python -m kbot.all_mass fetch       # hourly candles, 40 markets a call -> data/allk/candles.jsonl.gz
  python -m kbot.mass_search --source all --val-start 2026-11-08 --hold-start 2026-11-22 \\
      --out reports/mass_search_all.json
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import math
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import requests

from .weather_mass import entry, fee, fee_n

B = "https://api.elections.kalshi.com/trade-api/v2"
DATA = Path("data/allk")
CACHE = Path("data/processed/all_rows.npz")
MIN_CLOSE = "2026-10-06"
MAX_CLOSE = "2026-12-04"
CAP = 4000
EXCLUDE = {"KXINX", "KXNASDAQ100", "KXEURUSD", "KXUSDJPY", "KXWTI", "KXGOLDD", "KXSILVERD", "KXCOPPERD",
           "KXBRENTD", "KXGBPUSDAD", "KXUSDJPYAD", "KXAUDUSDAD", "KXUSDCADAD", "KXNATGASD", "KXBTC15M"}
EXCLUDE_PREFIX = ("KXHIGH", "KXMVE")
HOURS_LEFT = [1, 2, 3, 4, 6, 8, 12, 18, 24, 36, 48, 72, 96, 120, 144, 168]
WINDOW_H = 7 * 24
CAT_GROUP = {"Sports": 0, "Elections": 1, "Politics": 1, "World": 1, "Economics": 2, "Financials": 2,
             "Companies": 2, "Business": 2, "Commodities": 2, "Crypto": 3, "Entertainment": 4,
             "Mentions": 4, "Social": 4, "Culture": 4, "Climate and Weather": 5, "Science and Technology": 5,
             "Health": 5, "Transportation": 5, "Education": 5, "Exotics": 5}
STRIKE = {"between": 0, "greater": 1, "greater_or_equal": 1, "less": 2, "less_or_equal": 2}
NAMES = ["mid", "spread", "hours_left", "hours_open", "life_frac", "hour_et", "dow_close", "d_mid_1h", "d_mid_6h",
         "d_mid_24h", "vol_h", "vol_cum", "last_minus_mid", "event_sum", "event_rank", "event_n", "strike_type",
         "category", "range_24h"]
TNAMES = ["yes_hold", "no_hold", "yes_6h", "no_6h", "yes_24h", "no_24h"]
ET = timezone(timedelta(hours=-5))


def f(x):
    try:
        return None if x is None else float(x)
    except (TypeError, ValueError):
        return None


def ts(iso):
    return int(datetime.fromisoformat(iso.replace("Z", "+00:00")).replace(tzinfo=timezone.utc).timestamp()) \
        if "T" in iso else int(datetime.fromisoformat(iso).replace(tzinfo=timezone.utc).timestamp())


class Slow:
    """One request at a time, at least `gap` seconds apart, backing off on 429/5xx."""

    def __init__(self, gap):
        self.s, self.gap, self.last = requests.Session(), gap, 0.0
        self.s.headers.update({"accept": "application/json", "user-agent": "kbot-research/0.1"})

    def get(self, path, params):
        for a in range(40):
            w = self.gap - (time.monotonic() - self.last)
            if w > 0:
                time.sleep(w)
            self.last = time.monotonic()
            try:
                r = self.s.get(f"{B}/{path}", params=params, timeout=60)
                if r.status_code == 429:                  # rate limit: wait for the bucket's own reset time
                    try:
                        time.sleep(min(30.0, float(r.headers.get("x-ratelimit-reset", 3))) + 0.1)
                    except ValueError:
                        time.sleep(3)
                    continue
                if r.status_code >= 500:
                    raise requests.HTTPError(str(r.status_code))
                r.raise_for_status()
                return r.json()
            except (requests.RequestException, ValueError):
                time.sleep(min(120, 5 * 2 ** a))
        raise RuntimeError(f"gave up on {path}")


def series_of(ev):
    return ev.split("-")[0]


def excluded(s):
    return s in EXCLUDE or s.startswith(EXCLUDE_PREFIX)


# ---------------------------------------------------------------- download
def list_markets():
    DATA.mkdir(parents=True, exist_ok=True)
    cl = Slow(1.2)
    sp = DATA / "series.json"
    if not sp.exists():
        sp.write_text(json.dumps({s["ticker"]: s.get("category") for s in cl.get("series", {}).get("series") or []}))
    out, state = DATA / "markets.jsonl.gz", DATA / "list_cursor.json"
    cursor, n = None, 0
    if state.exists():
        st = json.loads(state.read_text())
        if st.get("done"):
            print("listing already complete")
            return
        cursor, n = st["cursor"], st["n"]
    t0, pages = time.time(), 0
    while True:
        pages += 1
        p = {"status": "settled", "min_close_ts": ts(MIN_CLOSE), "max_close_ts": ts(MAX_CLOSE), "limit": 1000,
             "mve_filter": "exclude"}
        if cursor:
            p["cursor"] = cursor
        d = cl.get("markets", p)
        ms = d.get("markets") or []
        with gzip.open(out, "at") as fh:
            for m in ms:
                s = series_of(m["event_ticker"])
                if excluded(s) or m.get("result") not in ("yes", "no"):
                    continue
                fh.write(json.dumps(dict(
                    ticker=m["ticker"], event=m["event_ticker"], series=s, strike_type=m.get("strike_type"),
                    open_ts=ts(m["open_time"]), close_ts=ts(m["close_time"]), result=m["result"],
                    volume=f(m.get("volume_fp", m.get("volume"))))) + "\n")
                n += 1
        cursor = d.get("cursor")
        done = not cursor or not ms
        state.write_text(json.dumps(dict(cursor=cursor, n=n, done=done)))
        if done:
            print(f"listing done: {n} markets kept ({time.time() - t0:.0f}s)", flush=True)
            return
        if pages % 50 == 0:
            print(f"  listed, kept {n} ({time.time() - t0:.0f}s)", flush=True)


def selected():
    """The capped universe: per series, whole events in SHA-1 order of the event ticker, up to CAP markets.
    Computed once from the full listing (raw lines kept, to save memory) and cached in selected.jsonl.gz."""
    cache = DATA / "selected.jsonl.gz"
    if cache.exists():
        with gzip.open(cache, "rt") as fh:
            return [json.loads(l) for l in fh if l.strip()]
    by = defaultdict(lambda: defaultdict(list))
    seen = set()
    with gzip.open(DATA / "markets.jsonl.gz", "rt") as fh:
        for l in fh:
            if not l.strip():
                continue
            try:
                m = json.loads(l)
            except ValueError:
                continue
            if m["ticker"] in seen:
                continue
            seen.add(m["ticker"])
            by[m["series"]][m["event"]].append(l if l.endswith("\n") else l + "\n")
    del seen
    tmp = cache.with_suffix(".tmp")
    with gzip.open(tmp, "wt") as out:
        for s, evs in by.items():
            k = 0
            for ev in sorted(evs, key=lambda e: hashlib.sha1(e.encode()).hexdigest()):
                if k >= CAP:
                    break
                out.writelines(evs[ev])
                k += len(evs[ev])
    tmp.rename(cache)
    del by
    return selected()


def candle_rows(cs):
    rows = []
    for c in cs:
        yb, ya, pr = c.get("yes_bid") or {}, c.get("yes_ask") or {}, c.get("price") or {}
        rows.append([int(c["end_period_ts"]), f(yb.get("close_dollars")), f(ya.get("close_dollars")),
                     f(pr.get("close_dollars")), f(c.get("volume_fp")) or 0.0])
    return rows


def candle_files():
    return sorted(DATA.glob("candles*.jsonl.gz"))


def fetch(part=0, parts=1):
    """Part `part` of `parts` of the remaining batches, into its own file (parts never share a file)."""
    cl = Slow(0.5)
    out = DATA / ("candles.jsonl.gz" if part == 0 else f"candles_{part}.jsonl.gz")
    have = set()
    for fp in set(candle_files()) | {out}:
        good = []
        if not fp.exists():
            continue
        try:
            with gzip.open(fp, "rt") as fh:
                for l in fh:
                    if l.strip():
                        have.add(json.loads(l)["ticker"])
                        good.append(l)
        except (EOFError, OSError, ValueError):            # cut off mid-write: keep the good lines
            if fp == out:
                with gzip.open(fp, "wt") as fh:
                    fh.writelines(good)
    ms = sorted((m for m in selected() if m["ticker"] not in have), key=lambda m: m["close_ts"])
    print(f"{len(have)} saved, {len(ms)} to fetch", flush=True)
    batches, cur = [], []
    for m in ms:
        if cur and (len(cur) >= 40 or m["close_ts"] - cur[0]["close_ts"] > 12 * 3600):
            batches.append(cur)
            cur = []
        cur.append(m)
    if cur:
        batches.append(cur)
    k = len(batches)
    batches = batches[k * part // parts:k * (part + 1) // parts]
    print(f"part {part}/{parts}: {len(batches)} batches -> {out.name}", flush=True)
    t0 = time.time()

    def get(bt):
        p = {"market_tickers": ",".join(m["ticker"] for m in bt), "period_interval": 60,
             "start_ts": max(min(m["open_ts"] for m in bt), bt[0]["close_ts"] - WINDOW_H * 3600 - 3600),
             "end_ts": max(m["close_ts"] for m in bt)}
        d = cl.get("markets/candlesticks", p)
        got = {x["market_ticker"]: x.get("candlesticks") or [] for x in d.get("markets") or []}
        if sum(len(v) for v in got.values()) >= 9900 and len(bt) > 1:   # may be cut at the 10,000 limit
            h = len(bt) // 2
            return {**get(bt[:h]), **get(bt[h:])}
        return got

    with gzip.open(out, "at") as fh:
        for i, bt in enumerate(batches):
            got = get(bt)
            for m in bt:
                fh.write(json.dumps({**m, "candles": candle_rows(got.get(m["ticker"], []))}) + "\n")
            if i % 100 == 0:
                fh.flush()
                print(f"  batch {i}/{len(batches)} ({time.time() - t0:.0f}s)", flush=True)
    print("fetch done", flush=True)


# ---------------------------------------------------------------- rows
def load_markets():
    """Every downloaded market, candles kept as compact arrays (times int64, bid/ask/last/volume float32)."""
    cats = json.loads((DATA / "series.json").read_text())
    ms, seen = [], set()
    for fp in candle_files():
        try:
            with gzip.open(fp, "rt") as fh:
                for l in fh:
                    if not l.strip():
                        continue
                    m = json.loads(l)
                    if m["ticker"] in seen:
                        continue
                    seen.add(m["ticker"])
                    cs = m.pop("candles")
                    m["ct"] = np.array([c[0] for c in cs], dtype=np.int64)
                    m["cv"] = np.array([[np.nan if v is None else v for v in c[1:5]] for c in cs],
                                       dtype=np.float32).reshape(-1, 4)
                    m["cat"] = CAT_GROUP.get(cats.get(m["series"]), 5)
                    ms.append(m)
        except (EOFError, OSError, ValueError):
            pass
    return ms


def candles_of(m):
    """Back to [t, bid, ask, last, volume] rows with None for missing (prices rounded to 0.0001)."""
    if "candles" in m:
        return m["candles"]
    r = lambda v, k: None if v != v else round(float(v), k)
    return [[int(t), r(v[0], 4), r(v[1], 4), r(v[2], 4), r(v[3], 2)] for t, v in zip(m["ct"], m["cv"])]


def event_mids(ms):
    ev = defaultdict(lambda: defaultdict(list))
    for m in ms:
        for t, yb, ya, *_ in candles_of(m):
            if yb is not None and ya is not None and ya >= yb and not (yb < 0.01 and ya > 0.99):
                ev[m["event"]][t].append((yb + ya) / 2)
    return ev


def market_rows(m, evm, won=None):
    """(t, x, trades) at each declared hours-left point; won=None for live use."""
    q = [c for c in candles_of(m) if c[1] is not None and c[2] is not None and c[2] >= c[1] and c[0] < m["close_ts"]]
    if not q:
        return
    qt = np.array([c[0] for c in q])
    mids = {c[0]: (c[1] + c[2]) / 2 for c in q}
    close, life = m["close_ts"], max(m["close_ts"] - m["open_ts"], 3600)
    dow = datetime.fromtimestamp(close, ET).weekday()
    taken, cum = set(), 0.0
    for i, (t, yb, ya, last, vol) in enumerate(q):
        cum += vol or 0.0
        hl = (close - t) / 3600
        b = next((h for h in HOURS_LEFT if h <= hl < h + 1), None) if hl < HOURS_LEFT[-1] + 1 else None
        if b is None or b in taken or (yb < 0.01 and ya > 0.99):
            continue
        taken.add(b)
        mid = (yb + ya) / 2
        e = sorted(evm.get(t, []), reverse=True)
        dm = lambda h: mid - mids[t - 3600 * h] if (t - 3600 * h) in mids else math.nan
        past = [mids[u] for u in qt[max(0, i - 24):i + 1]]
        x = [mid, ya - yb, hl, (t - m["open_ts"]) / 3600, (t - m["open_ts"]) / life,
             ((t - 5 * 3600) % 86400) / 3600, dow, dm(1), dm(6), dm(24), math.log1p(vol or 0.0), math.log1p(cum),
             (last - mid) if last is not None else math.nan, (sum(e) - 1) if e else math.nan,
             (e.index(mid) / max(len(e) - 1, 1)) if mid in e else math.nan, len(e),
             STRIKE.get(m.get("strike_type"), 3), m["cat"], max(past) - min(past)]
        if won is None:
            yield t, x, None
            continue
        ey, en = entry(ya), entry(round(1 - yb, 4))
        hy, hn = won - ey - fee_n(ey), (1 - won) - en - fee_n(en)
        ys = [hy, hn]
        for h in (6, 24):
            jx = np.searchsorted(qt, t + 3600 * h)
            if jx < len(q):
                _, yb2, ya2, *_ = q[jx]
                xy = yb2 - 0.01 - fee(yb2 - 0.01) - ey - fee_n(ey) if yb2 >= 0.02 else hy
                xn = (1 - ya2) - 0.01 - fee(1 - ya2 - 0.01) - en - fee_n(en) if ya2 <= 0.98 else hn
                ys += [xy, xn]
            else:
                ys += [hy, hn]
        yield t, x, ys


def build():
    ms = load_markets()
    by_ev = defaultdict(list)
    for wi, m in enumerate(ms):
        by_ev[m["event"]].append(wi)
    parts = []                                       # per event, compact arrays (keeps memory near the final size)
    for ev, idx in by_ev.items():                    # one event at a time: its mids, then its rows
        group = [ms[i] for i in idx]
        evm = event_mids(group)[ev]
        X, Y, W, T, S, C = [], [], [], [], [], []
        for wi, m in zip(idx, group):
            won = 1.0 if m["result"] == "yes" else 0.0
            day = datetime.fromtimestamp(m["close_ts"], ET).date().toordinal()
            for t, x, ys in market_rows(m, evm, won):
                X.append(x), Y.append(ys), W.append(wi), T.append(t), S.append(m["close_ts"]), C.append(day)
        if T:
            parts.append((np.array(X, np.float32), np.array(Y, np.float32), np.array(W, np.int64),
                          np.array(T, np.int64), np.array(S, np.int64), np.array(C, np.int64)))
    X, Y, W, T, S, C = (np.concatenate([p[k] for p in parts]) for k in range(6))
    del parts
    o = np.argsort(T, kind="stable")
    return X[o], Y[o], W[o], T[o], S[o], C[o]


def load_all():
    if CACHE.exists():
        z = np.load(CACHE)
        X, Y, W, T, S, C = (z[k] for k in "XYWTSC")
    else:
        X, Y, W, T, S, C = build()
        CACHE.parent.mkdir(parents=True, exist_ok=True)
        np.savez_compressed(CACHE, X=X, Y=Y, W=W, T=T, S=S, C=C)
    return X.astype(np.float64), Y.astype(np.float64), W, T, S, C, list(NAMES), list(TNAMES)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["list", "fetch", "count"])
    ap.add_argument("--part", default="0/1", help="k/n: fetch the k-th of n slices (separate files)")
    a = ap.parse_args()
    if a.cmd == "list":
        list_markets()
    elif a.cmd == "fetch":
        k, n = map(int, a.part.split("/"))
        fetch(k, n)
    else:
        sel = selected()
        print(len(sel), "markets selected in", len({m["series"] for m in sel}), "series")
