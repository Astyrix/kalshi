"""Crypto touch markets: Kalshi's "will X ever be above / below K by <date>" against a path model.

Declared 2026-12-07 (~23:30 UTC), before any Kalshi price, any outcome or any Coinbase
candle of this test was downloaded or looked at. Only the listing format of a few markets
was probed (titles, strike fields, open/close/expiration times, rules text).

Why: the all-category search's best YES box (crypto YES above 65c, holdout +8.9c) turned
out to be a lookahead artifact of these markets (they close early only when touched and
that search anchored its rows on the actual close; see kbot.all_mass). The question it
raised is still open: are touch probabilities priced well? Path questions are harder to
price by eye than a close-above question, and Kalshi's S&P close brackets were well priced
(kbot.spx_fair). This test enters only at fixed clock times and measures time left to the
scheduled end, so nothing it uses depends on when a market actually closed.

Universe
* Series: every Kalshi series in category Crypto (data/allk/series.json) whose ticker has
  a coin from COIN followed by MAX or MIN (e.g. KXBTCMAXMON, KXETHMINMON, KXBTCMAXW,
  KXBTCMAXD, KXSOLMAXY, BTCMAXY, KXBTCMAX150). Stablecoin series (USDC/USDT) and series
  not about a coin's price are left out. A coin with no Coinbase <COIN>-USD hourly
  candles (e.g. BNB, HYPE, TON) is dropped and counted.
* Markets: settled yes/no markets of those series (live and historical endpoints), strike
  type greater/greater_or_equal (barrier K = floor_strike, touch = ever above) or
  less/less_or_equal (K = cap_strike, touch = ever below). At most 6,000 markets a series,
  whole events taken in SHA-1 order of the event ticker.
* Period end T_end of an event: the latest close_time among its markets, capped at
  expected_expiration_time (untouched markets close at the scheduled end; that time is
  in the listing in advance).

Snapshots: every day at 17:00 UTC while the market is open (open_time + 1 h <= t <
close_time) and 6 h <= T_end - t <= 31 days. Kalshi quote: the hourly candle ending at t
(YES bid, YES ask at its close); no fill-forward. Spot S: the Coinbase hourly candle
ending at t (gaps up to 3 hours forward-filled, otherwise the snapshot is skipped).
Skipped when spot is already past the barrier.

Model (driftless, from the coin's own past only)
* x = log hourly Coinbase close; sig(t) = stdev of the 480 hourly log returns ending at t.
* tau = T_end - t, rounded to the nearest grid value G = 6, 12, 18 h and 1..31 days.
* D = log(K / S) / sig(t) for an above-barrier, log(S / K) / sig(t) for a below-barrier.
* For every start hour h with h > t - 365 days and h + tau <= t: up(h) = max over the next
  tau hours of (x(h+k) - x(h)) / sig(h); down(h) the same for x(h) - x(h+k).
* P(touch) = share of start hours with up(h) >= D (above) or down(h) >= D (below);
  needs at least 2,000 start hours, else no model for that snapshot.
  Hourly closes miss intra-hour extremes and Kalshi uses a short trimmed mean of CF
  Benchmarks' index, so this is an approximation; it is fixed before the data is seen.

Rule (one trade per market, its first trigger in time, held to settlement)
* buy YES when p - entry(ask) - fee >= M; else buy NO when (1 - p) - entry(1 - bid) - fee >= M.
  entry() and fee_n() are kbot.weather_mass's: the ask + 1c (at most 99c), Kalshi taker
  fee at 10 contracts. YES needs a YES ask, NO needs a YES bid.
* M = 5c is the test; 3c and 10c are printed for context only.

Verdict (M = 5c): PASS only if at least 100 trades in at least 30 clusters, mean profit
per contract > 0, t >= 2 over cluster sums, and both halves (clusters in T_end order) > 0.
Cluster = the UTC date of T_end (every coin's monthly markets end together, so they count
once). Descriptive only: by side, coin, horizon (<= 1 d, 1-7 d, 7-31 d), model-p bucket;
Brier score of the model vs the Kalshi mid on every snapshot with both; and a no-model
baseline (NO at the first snapshot with YES ask <= 5c).

Deviation (2026-12-07 23:10 UTC, after the listing, before any price, candle or
outcome was looked at): the listing step's period end (latest close in the event,
capped at the expected expiration) is outcome-selected for events still running (only
their touched markets are settled, so the "latest close" is a touch time) and for
events whose every strike touched early. Now: events whose expected expiration is
after the listing (2026-12-07 23:02 UTC) are dropped, and T_end = the latest close in
the event if it is within 2 days of the expected expiration, else the expected
expiration. Only the structure (counts of markets per period-end date) was seen.

Correction: the header says ~23:30 UTC; the declaration was committed at 22:56 UTC
(a53b3a9), before any download. The fetch was fixed to skip the wrong candle endpoint
(776cd9b, code only).

Result (2026-12-08 00:35 UTC, first and only run): FAIL. 2,116 markets listed, 1,973 used
(15 coins, none dropped), 28,156 snapshots with a model price. M = 5c: 1,030 trades in 31
period-end clusters, +5.5c a contract, but t 1.05 over clusters (needs 2); halves +6.8 /
+50.2. ZEC alone is +45.9 of the +57.0 total; without it about +1.6c. M = 3c +3.6c (t 0.79),
M = 10c +10.6c (t 1.83, 27 clusters). By coin: DOGE +16.2c (t 2.64), ZEC +14.5c, BTC -1.7c,
ETH -8.7c, HYPE -7.7c. Pooled Brier favours the model (0.0922 vs Kalshi mid 0.0986), but
per cluster the model is worse on average (gain -0.034, t -1.22; better in 18 of 33):
Kalshi is better calibrated on BTC, ETH, SOL, XRP and HYPE, the model only on ZEC, BNB,
DOGE. No-model baseline, NO at the first snapshot with YES ask <= 5c: -2.4c (739 trades).
The path model does not beat Kalshi's touch prices in a way that holds across periods;
no forward test.

  python -m kbot.crypto_touch list          # series + settled markets -> data/crypto_touch/markets.jsonl.gz
  python -m kbot.crypto_touch spot          # Coinbase hourly candles per coin
  python -m kbot.crypto_touch fetch --part 0/2   # Kalshi hourly candles (and --part 1/2, own files)
  python -m kbot.crypto_touch run           # writes reports/crypto_touch.json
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
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np

from .all_mass import Slow
from .external import _get
from .weather_data import f
from .weather_mass import entry, fee_n

DATA = Path("data/crypto_touch")
OUT = Path("reports/crypto_touch.json")
SERIES_CATS = Path("data/allk/series.json")
COIN = {"BTC": "BTC", "BITCOIN": "BTC", "BTX": "BTC", "ETH": "ETH", "SOL": "SOL", "XRP": "XRP", "RIPPLE": "XRP",
        "DOGE": "DOGE", "ADA": "ADA", "AVAX": "AVAX", "BCH": "BCH", "LINK": "LINK", "LTC": "LTC", "DOT": "DOT",
        "NEAR": "NEAR", "SHIBA": "SHIB", "BNB": "BNB", "HYPE": "HYPE", "TON": "TON", "STRK": "STRK", "ZEC": "ZEC"}
PAT = re.compile(r"^(?:KX)?(" + "|".join(sorted(COIN, key=len, reverse=True)) + r")(MAX|MIN)")
MAX_PER_SERIES = 6000
SNAP_HOUR_UTC = 17
H = 3600
D = 86400
GRID = [6, 12, 18] + [24 * k for k in range(1, 32)]
VOLN = 480
LOOK = 365 * 24
MIN_STARTS = 2000
M_TEST = 0.05


def ts(s):
    return int(datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp())


def log(s):
    print(f"{datetime.now(timezone.utc).isoformat(timespec='seconds')} {s}", flush=True)


# ---------------------------------------------------------------- listing
def series_list():
    cats = json.loads(SERIES_CATS.read_text())
    out = {}
    for s, c in cats.items():
        if c != "Crypto":
            continue
        m = PAT.match(s)
        if m:
            out[s] = COIN[m.group(1)]
    return out


def _page(cl, path, params):
    cursor, out = None, []
    while True:
        p = dict(params, limit=1000)
        if cursor:
            p["cursor"] = cursor
        d = cl.get(path, p) or {}
        out += d.get("markets") or []
        cursor = d.get("cursor") or d.get("next_cursor")
        if not cursor or not d.get("markets"):
            return out


def list_markets():
    DATA.mkdir(parents=True, exist_ok=True)
    cl = Slow(0.2)
    ser = series_list()
    log(f"{len(ser)} crypto max/min series")
    rows, n_ser = [], {}
    for s, coin in sorted(ser.items()):
        got = {}
        for path, prm in (("markets", {"series_ticker": s, "status": "settled"}), ("historical/markets", {"series_ticker": s})):
            for m in _page(cl, path, prm):
                if m.get("result") in ("yes", "no") and m["ticker"] not in got:
                    got[m["ticker"]] = m
        keep = []
        for m in got.values():
            st = m.get("strike_type")
            if st in ("greater", "greater_or_equal"):
                k, side = f(m.get("floor_strike")), "above"
            elif st in ("less", "less_or_equal"):
                k, side = f(m.get("cap_strike")), "below"
            else:
                continue
            if not k or k <= 0:
                continue
            keep.append(dict(ticker=m["ticker"], event=m["event_ticker"], series=s, coin=coin, side=side, k=k,
                             open_ts=ts(m["open_time"]), close_ts=ts(m["close_time"]),
                             exp_ts=ts(m.get("expected_expiration_time") or m["close_time"]), result=m["result"]))
        evs = sorted({m["event"] for m in keep}, key=lambda e: hashlib.sha1(e.encode()).hexdigest())
        by_e = defaultdict(list)
        for m in keep:
            by_e[m["event"]].append(m)
        sel = []
        for e in evs:
            if len(sel) + len(by_e[e]) > MAX_PER_SERIES:
                break
            end = min(max(x["close_ts"] for x in by_e[e]), min(x["exp_ts"] for x in by_e[e]))
            for x in by_e[e]:
                sel.append(dict(x, t_end=end))
        n_ser[s] = len(sel)
        rows += sel
        log(f"  {s} ({coin}): {len(got)} settled, {len(keep)} barrier markets, {len(sel)} selected")
    with gzip.open(DATA / "markets.jsonl.gz", "wt") as fh:
        for r in rows:
            fh.write(json.dumps(r) + "\n")
    (DATA / "series_counts.json").write_text(json.dumps(n_ser))
    log(f"{len(rows)} markets listed")


LISTED_AT = ts("2026-12-07T23:02:00Z")


def markets():
    """Listed markets with the period end recomputed per event (see the deviation note)."""
    with gzip.open(DATA / "markets.jsonl.gz", "rt") as fh:
        rows = [json.loads(l) for l in fh if l.strip()]
    by_e = defaultdict(list)
    for r in rows:
        by_e[r["event"]].append(r)
    out = []
    for e, ms in by_e.items():
        ex = min(x["exp_ts"] for x in ms)
        if ex > LISTED_AT:                       # still running: only its touched markets are settled
            continue
        mx = max(x["close_ts"] for x in ms)
        end = mx if mx >= ex - 2 * D else ex     # every strike touched early: the scheduled end
        out += [dict(x, t_end=min(end, ex)) for x in ms]
    return out


def snapshots(m):
    """Snapshot times (17:00 UTC) for a market under the declared window."""
    lo = max(m["open_ts"] + H, m["t_end"] - 31 * D)
    t = (lo // D) * D + SNAP_HOUR_UTC * H
    if t < lo:
        t += D
    out = []
    while t < m["close_ts"] and m["t_end"] - t >= 6 * H:
        if m["t_end"] - t <= 31 * D:
            out.append(t)
        t += D
    return out


# ---------------------------------------------------------------- spot
def spot_file(coin):
    return DATA / f"cb_{coin}_1h.json.gz"


def fetch_spot():
    ms = markets()
    span = defaultdict(lambda: [10 ** 12, 0])
    for m in ms:
        sn = snapshots(m)
        if sn:
            span[m["coin"]][0] = min(span[m["coin"]][0], sn[0])
            span[m["coin"]][1] = max(span[m["coin"]][1], sn[-1])
    for coin, (a, b) in sorted(span.items()):
        if spot_file(coin).exists():
            continue
        start = a - (LOOK + VOLN + 48) * H
        rows, t = {}, start
        ok = True
        while t < b + H:
            u = min(t + 299 * H, b + H)
            try:
                got = _get(f"https://api.exchange.coinbase.com/products/{coin}-USD/candles",
                           {"granularity": 3600, "start": datetime.fromtimestamp(t, timezone.utc).isoformat(),
                            "end": datetime.fromtimestamp(u, timezone.utc).isoformat()})
            except Exception as e:                       # noqa: BLE001
                log(f"  {coin}: no Coinbase candles ({e!r}); coin dropped")
                ok = False
                break
            for c in got:
                rows[int(c[0])] = float(c[4])            # candle start -> close
            t = u + H
            time.sleep(0.15)
        if ok:
            with gzip.open(spot_file(coin), "wt") as fh:
                json.dump(sorted(rows.items()), fh)
            log(f"  {coin}: {len(rows)} hourly candles")


class Path_:
    """Hourly log closes on a continuous grid; candle END time -> index."""
    def __init__(self, coin):
        with gzip.open(spot_file(coin), "rt") as fh:
            rows = json.load(fh)
        st = {int(t) + H: c for t, c in rows}           # end time of each candle
        t0, t1 = min(st), max(st)
        n = (t1 - t0) // H + 1
        x = np.full(n, np.nan)
        for t, c in st.items():
            x[(t - t0) // H] = math.log(c)
        gap = np.zeros(n, int)                           # forward-fill gaps up to 3 hours
        for i in range(1, n):
            if np.isnan(x[i]) and not np.isnan(x[i - 1]) and gap[i - 1] < 3:
                x[i], gap[i] = x[i - 1], gap[i - 1] + 1
        self.t0, self.x, self.gap = t0, x, gap
        r = np.diff(x, prepend=np.nan)
        sig = np.full(n, np.nan)
        cs, cs2, cn = (np.concatenate([[0], np.nancumsum(v)]) for v in (r, r * r, ~np.isnan(r)))
        for i in range(VOLN, n):
            k = cn[i + 1] - cn[i + 1 - VOLN]
            if k >= VOLN * 0.9:
                mu = (cs[i + 1] - cs[i + 1 - VOLN]) / k
                sig[i] = math.sqrt(max((cs2[i + 1] - cs2[i + 1 - VOLN]) / k - mu * mu, 0) * k / (k - 1))
        self.sig = sig
        self.up, self.dn = {}, {}
        from numpy.lib.stride_tricks import sliding_window_view
        for g in GRID:
            if n <= g + 1:
                continue
            w = sliding_window_view(x[1:], g)            # w[h] = x[h+1 .. h+g]
            hi, lo = np.nanmax(w, axis=1), np.nanmin(w, axis=1)
            u = np.full(n, np.nan)
            d = np.full(n, np.nan)
            u[:len(hi)] = (hi - x[:len(hi)]) / sig[:len(hi)]
            d[:len(lo)] = (x[:len(lo)] - lo) / sig[:len(lo)]
            self.up[g], self.dn[g] = u, d

    def idx(self, t):
        i = (t - self.t0) // H
        return int(i) if 0 <= i < len(self.x) else None

    def p_touch(self, t, k, side, tau):
        i = self.idx(t)
        if i is None or np.isnan(self.x[i]) or np.isnan(self.sig[i]) or self.sig[i] <= 0:
            return None, None
        s = math.exp(self.x[i])
        if (side == "above" and s >= k) or (side == "below" and s <= k):
            return None, s
        g = min(GRID, key=lambda v: abs(v - tau / H))
        dist = (math.log(k / s) if side == "above" else math.log(s / k)) / self.sig[i]
        a, b = max(0, i - LOOK), i - g                   # start hours whose path is fully past
        if b - a < MIN_STARTS or g not in self.up:
            return None, s
        v = (self.up if side == "above" else self.dn)[g][a:b + 1]
        v = v[~np.isnan(v)]
        if len(v) < MIN_STARTS:
            return None, s
        return float(np.mean(v >= dist)), s


# ---------------------------------------------------------------- kalshi candles
ARCHIVE_TS = ts("2026-10-06T00:00:00Z")          # Kalshi moved markets settled before this to historical/


def get_once(cl, path, params):
    """One endpoint: None on a 4xx other than 429 (wrong endpoint for this market), retries otherwise."""
    import requests
    from .all_mass import B
    for a in range(8):
        w = cl.gap - (time.monotonic() - cl.last)
        if w > 0:
            time.sleep(w)
        cl.last = time.monotonic()
        try:
            r = cl.s.get(f"{B}/{path}", params=params, timeout=60)
        except requests.RequestException:
            time.sleep(min(60, 3 * 2 ** a))
            continue
        if r.status_code == 429:
            time.sleep(3)
            continue
        if 400 <= r.status_code < 500:
            return None
        if r.status_code >= 500:
            time.sleep(min(60, 3 * 2 ** a))
            continue
        try:
            return r.json()
        except ValueError:
            return None
    return None


def candle_file(part):
    return DATA / f"candles_{part}.jsonl.gz"


def fetch(part, parts):
    ms = [m for m in markets() if snapshots(m)]
    done = set()
    for fp in sorted(DATA.glob("candles_*.jsonl.gz")):
        try:
            with gzip.open(fp, "rt") as fh:
                for l in fh:
                    done.add(json.loads(l)["ticker"])
        except (EOFError, OSError, ValueError):
            pass
    todo = [m for i, m in enumerate(ms) if i % parts == part and m["ticker"] not in done]
    log(f"part {part}/{parts}: {len(ms)} markets with snapshots, {len(done)} saved, {len(todo)} to fetch")
    cl = Slow(0.25)
    t0 = time.time()
    with gzip.open(candle_file(part), "at") as fh:
        for i, m in enumerate(todo):
            sn = snapshots(m)
            a, b = sn[0] - 2 * H, sn[-1] + H
            rows = []
            paths = [f"series/{m['series']}/markets/{m['ticker']}/candlesticks",
                     f"historical/markets/{m['ticker']}/candlesticks"]
            if m["close_ts"] < ARCHIVE_TS:
                paths.reverse()
            for path in paths:
                d = get_once(cl, path, {"start_ts": a, "end_ts": b, "period_interval": 60}) or {}
                cs = d.get("candlesticks") or []
                for c in cs:
                    yb, ya = c.get("yes_bid") or {}, c.get("yes_ask") or {}
                    g = lambda o: f(o.get("close_dollars", o.get("close")))
                    rows.append([int(c["end_period_ts"]), g(yb), g(ya)])
                if cs:
                    break
            fh.write(json.dumps(dict(ticker=m["ticker"], candles=rows)) + "\n")
            if i % 500 == 0:
                fh.flush()
                log(f"  part {part}: {i}/{len(todo)} ({time.time() - t0:.0f}s)")
    log(f"part {part} done ({time.time() - t0:.0f}s)")


# ---------------------------------------------------------------- run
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
        by[t["cluster"]] += t["pnl"]
    cl = sorted(by)
    half = len(cl) // 2
    pnl = [t["pnl"] for t in trades]
    return {"trades": len(trades), "clusters": len(cl), "per_contract_c": round(100 * float(np.mean(pnl)), 3),
            "net_per_contract_sum": round(float(np.sum(pnl)), 2), "win_rate": round(float(np.mean([t["won"] for t in trades])), 3),
            "t_clusters": round(tstat([by[c] for c in cl]), 2),
            "half1": round(sum(by[c] for c in cl[:half]), 2), "half2": round(sum(by[c] for c in cl[half:]), 2)}


def verdict(b):
    return bool(b.get("trades", 0) >= 100 and b["clusters"] >= 30 and b["per_contract_c"] > 0
                and b["t_clusters"] >= 2 and b["half1"] > 0 and b["half2"] > 0)


def run():
    ms = {m["ticker"]: m for m in markets()}
    for fp in sorted(DATA.glob("candles_*.jsonl.gz")):
        with gzip.open(fp, "rt") as fh:
            for l in fh:
                try:
                    c = json.loads(l)
                except ValueError:
                    continue
                if c["ticker"] in ms:
                    ms[c["ticker"]]["q"] = {t: (yb, ya) for t, yb, ya in c["candles"]}
    paths, dropped = {}, set()
    for coin in sorted({m["coin"] for m in ms.values()}):
        if spot_file(coin).exists():
            paths[coin] = Path_(coin)
        else:
            dropped.add(coin)
    use = [m for m in ms.values() if m["coin"] in paths and "q" in m]
    log(f"{len(ms)} listed, {len(use)} with candles and spot; coins dropped: {sorted(dropped)}")
    trades = {M: [] for M in (0.03, 0.05, 0.10)}
    base, brier, n_snap = [], [], 0
    for m in sorted(use, key=lambda x: x["ticker"]):
        won_yes = m["result"] == "yes"
        cluster = datetime.fromtimestamp(m["t_end"], timezone.utc).date().isoformat()
        taken = {M: False for M in trades}
        btaken = False
        for t in snapshots(m):
            q = m["q"].get(t)
            if not q:
                continue
            yb, ya = q
            if yb is None and ya is None:
                continue
            if yb is not None and ya is not None and yb < 0.01 and ya > 0.99:
                continue
            tau = m["t_end"] - t
            p, s = paths[m["coin"]].p_touch(t, m["k"], m["side"], tau)
            if p is None:
                continue
            n_snap += 1
            if yb is not None and ya is not None and ya >= yb:
                brier.append(((p - won_yes) ** 2, ((yb + ya) / 2 - won_yes) ** 2))
            hz = "<=1d" if tau <= D else ("1-7d" if tau <= 7 * D else "7-31d")
            if not btaken and ya is not None and ya <= 0.05 and yb is not None:
                e = entry(round(1 - yb, 4))
                if e == e:
                    base.append(dict(pnl=(0.0 if won_yes else 1.0) - e - fee_n(e), won=not won_yes, cluster=cluster))
                    btaken = True
            for M in trades:
                if taken[M]:
                    continue
                tr = None
                if ya is not None:
                    e = entry(ya)
                    if e == e and p - e - fee_n(e) >= M:
                        tr = ("yes", e, (1.0 if won_yes else 0.0) - e - fee_n(e), won_yes)
                if tr is None and yb is not None:
                    e = entry(round(1 - yb, 4))
                    if e == e and (1 - p) - e - fee_n(e) >= M:
                        tr = ("no", e, (0.0 if won_yes else 1.0) - e - fee_n(e), not won_yes)
                if tr:
                    taken[M] = True
                    trades[M].append(dict(ticker=m["ticker"], series=m["series"], coin=m["coin"], side=tr[0],
                                          barrier=m["side"], price=tr[1], p=round(p, 4), pnl=tr[2], won=tr[3],
                                          cluster=cluster, horizon=hz, t=t))
    T = trades[M_TEST]
    res = dict(declared="2026-12-07", markets_listed=len(ms), markets_used=len(use), coins_dropped=sorted(dropped),
               snapshots_with_model=n_snap, test=block(T))
    res["pass"] = verdict(res["test"])
    res["context_M"] = {str(M): block(v) for M, v in trades.items()}
    for key in ("side", "coin", "horizon", "barrier", "series"):
        g = defaultdict(list)
        for t in T:
            g[t[key]].append(t)
        res[f"by_{key}"] = {k: block(v) for k, v in sorted(g.items())}
    g = defaultdict(list)
    for t in T:
        g[min(int(t["p"] * 10), 9) / 10].append(t)
    res["by_model_p"] = {str(k): block(v) for k, v in sorted(g.items())}
    if brier:
        b = np.array(brier)
        res["brier"] = {"snapshots": len(b), "model": round(float(b[:, 0].mean()), 4), "kalshi_mid": round(float(b[:, 1].mean()), 4)}
    res["baseline_no_when_yes_ask_le_5c"] = block(base)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(res, indent=1, default=str))
    print(json.dumps({k: res[k] for k in ("markets_listed", "markets_used", "coins_dropped", "snapshots_with_model",
                                          "test", "pass", "context_M", "brier", "baseline_no_when_yes_ask_le_5c") if k in res}, indent=1))
    for key in ("by_side", "by_horizon", "by_barrier", "by_coin", "by_model_p"):
        print(key, json.dumps(res[key]))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["list", "spot", "fetch", "run"])
    ap.add_argument("--part", default="0/1")
    a = ap.parse_args()
    if a.cmd == "list":
        list_markets()
    elif a.cmd == "spot":
        fetch_spot()
    elif a.cmd == "fetch":
        k, n = (int(v) for v in a.part.split("/"))
        fetch(k, n)
    else:
        run()


if __name__ == "__main__":
    main()
