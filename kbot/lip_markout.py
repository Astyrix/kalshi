"""Liquidity rewards in long-dated Kalshi markets: do fills lose more than the reward pays?

Declared 2026-12-05, before any trade or price of these markets was downloaded.

kbot.lip_hist needed settled markets, so it saw almost no long-dated ones. The
census says long-dated markets hold much of the reward pool (markets closing
more than 90 days out: about $9,900 a day for a Target-size quote on each side,
on about $3M of capital, if nobody reacted). Their fills cannot be scored at
settlement yet, so they are scored by markout: what the contract a maker
bought was worth 24 h later.

Universe (fixed now): paid_out liquidity programs (data/lip/past_programs.json.gz)
that ended Oct 1 - Dec 3 2026 on markets whose close time is at least 30 days
after the program's end, excluding markets whose trades kbot.lip_hist or
kbot.lip_deep downloaded. From those markets, a random sample (seed 11) of
3,000, at most 60 per series. Trades up to 50,000 per market.

Per maker fill (the resting side of a trade; taker_side no = maker bought YES
at yes_price, taker_side yes = maker bought NO at 1 - yes_price):
  markout_24h = value of what the maker bought at the first hourly candle
  ending >= 24 h after the fill (mid = (yes_bid + yes_ask) / 2) - price paid.
A fill is skipped (and counted) if that candle has no two-sided quote or a
spread over 20c. No maker fee where the series has none; series with maker
fees are reported separately and excluded from the verdict.

Per program: reward R = period_reward; M = sum of maker markout_24h of the
period's trades. Group upper bound R + M, as in lip_hist.
Verdict rule (fixed now): "long-dated quoting can pay" only if the per-event
sums of R + M add to > 0 with t >= 2 over events AND are positive in both
halves (programs split at the median end time); reported with the break-even
share -M / R (the share of the reward a quoter must win to cover the group's
markout, if its fills are average).
Also reported: by category; by maker price bucket; markout at 1 h and at the
latest price (or the settlement for markets that have settled since).

Replication R2 (declared 2026-12-05 after the first run passed, before any of
its data was downloaded): the same rules and verdict on programs that ended
Aug 1 - Sep 30 2026, sample seed 12, excluding every market of the first run;
files tagged "r2" (data/lip/markout_r2_*, reports/lip_markout_r2.json).

Data fix (2026-12-05, after both runs were fetched): Kalshi serves trades older
than its archive cutoff (Oct 6 2026) only from `historical/trades`;
`markets/trades` returns none of them, so programs before Oct 6 looked like
programs without fills (R2 almost entirely). `backfill` reads them from the
archive and `run` merges both sources. Rules and verdict are unchanged.

  python -m kbot.lip_markout fetch [--tag r2]
  python -m kbot.lip_markout backfill [--tag r2]
  python -m kbot.lip_markout run [--tag r2]
"""
from __future__ import annotations

import argparse
import gzip
import json
import math
import random
import time
from bisect import bisect_left
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

from .all_mass import Slow
from .lip_hist import cutoff, merge, programs, read_trades as hist_trades, trades, trades_archived, ts
from .weather_data import f

DATA = Path("data/lip")
META = DATA / "markout_meta.json"
SER = DATA / "markout_series.json"
TRADES = "markout_trades_*.jsonl.gz"
OUT = Path("reports/lip_markout.json")
LO = datetime(2026, 10, 1, tzinfo=timezone.utc).timestamp()
HI = datetime(2026, 12, 4, tzinfo=timezone.utc).timestamp()
D, H = 86400, 3600
N, PER_SERIES, SEED = 3000, 60, 11


def log(s):
    print(f"{datetime.now(timezone.utc).isoformat(timespec='seconds')} {s}", flush=True)


RUNS = {"": dict(lo=LO, hi=HI, seed=SEED),
        "r2": dict(lo=datetime(2026, 8, 1, tzinfo=timezone.utc).timestamp(),
                   hi=datetime(2026, 10, 1, tzinfo=timezone.utc).timestamp(), seed=12)}


def use(tag):
    """Point the module at run `tag` ("" = the first run)."""
    global LO, HI, SEED, TRADES, OUT, TAG
    TAG = tag
    r = RUNS[tag]
    LO, HI, SEED = r["lo"], r["hi"], r["seed"]
    TRADES = f"markout_{tag}_trades_*.jsonl.gz" if tag else "markout_trades_*.jsonl.gz"
    OUT = Path(f"reports/lip_markout_{tag}.json") if tag else Path("reports/lip_markout.json")


TAG = ""


def first_run_markets():
    out = set()
    for fp in sorted(DATA.glob("markout_trades_*.jsonl.gz")):
        try:
            with gzip.open(fp, "rt") as fh:
                for line in fh:
                    try:
                        out.add(json.loads(line)["market"])
                    except ValueError:
                        break
        except (EOFError, OSError):
            continue
    return out


def candidates():
    seen = {r["market"] for r in hist_trades()}
    dm = DATA / "deep_meta.json"
    if dm.exists():
        seen |= set(json.loads(dm.read_text()))
    if TAG:
        seen |= first_run_markets()
    by_m = defaultdict(list)
    for p in programs():
        if p.get("_status") == "paid_out" and LO <= ts(p["end_date"]) < HI and p["market_ticker"] not in seen:
            by_m[p["market_ticker"]].append(p)
    return by_m


def meta_fetch(cl, tickers, meta):
    for i in range(0, len(tickers), 100):
        d = cl.get("markets", {"tickers": ",".join(tickers[i:i + 100]), "limit": 100}) or {}
        for m in d.get("markets") or []:
            meta[m["ticker"]] = dict(close_ts=ts(m["close_time"]), event=m["event_ticker"], status=m.get("status"),
                                     result=m.get("result"), yes_bid=f(m.get("yes_bid_dollars")),
                                     yes_ask=f(m.get("yes_ask_dollars")))
        if (i // 100) % 50 == 0:
            log(f"meta {i + 100}/{len(tickers)}")


def sample(by_m, meta):
    ok = [t for t in sorted(by_m) if t in meta and meta[t]["close_ts"] >= max(ts(p["end_date"]) for p in by_m[t]) + 30 * D]
    rng = random.Random(SEED)
    rng.shuffle(ok)
    per, out = defaultdict(int), []
    for t in ok:
        s = by_m[t][0]["series_ticker"]
        if per[s] < PER_SERIES:
            per[s] += 1
            out.append(t)
        if len(out) >= N:
            break
    return ok, out


def read_mk():
    for fp in sorted(DATA.glob(TRADES)):
        try:
            with gzip.open(fp, "rt") as fh:
                for line in fh:
                    try:
                        yield json.loads(line)
                    except ValueError:
                        break
        except (EOFError, OSError):
            continue


def fetch(gap):
    cl = Slow(gap)
    by_m = candidates()
    log(f"{len(by_m)} candidate markets")
    meta = json.loads(META.read_text()) if META.exists() else {}
    meta_fetch(cl, [t for t in by_m if t not in meta], meta)
    META.write_text(json.dumps(meta))
    ok, chosen = sample(by_m, meta)
    log(f"{len(ok)} long-dated markets; sample {len(chosen)}")
    ser = json.loads(SER.read_text()) if SER.exists() else {}
    for s in {by_m[t][0]["series_ticker"] for t in chosen} - set(ser):
        d = (cl.get(f"series/{s}", {}) or {}).get("series") or {}
        ser[s] = dict(fee_type=d.get("fee_type"), category=d.get("category"))
    SER.write_text(json.dumps(ser))
    done = {r["market"] for r in read_mk()}
    with gzip.open(DATA / TRADES.replace("*", str(int(time.time()))), "wt") as fh:
        for i, t in enumerate(chosen):
            if t in done:
                continue
            ps = by_m[t]
            a, b = min(ts(p["start_date"]) for p in ps), max(ts(p["end_date"]) for p in ps)
            tr = trades(cl, t, a, b)
            s = ps[0]["series_ticker"]
            c = cl.get(f"series/{s}/markets/{t}/candlesticks", {"start_ts": int(a), "end_ts": int(b + 2 * D),
                                                               "period_interval": 60}) or {}
            fh.write(json.dumps(dict(market=t, trades=[
                [x.get("taker_side"), f(x.get("yes_price_dollars")), f(x.get("count_fp")) or 0.0, ts(x["created_time"])]
                for x in tr], candles=[[x["end_period_ts"], f((x.get("yes_bid") or {}).get("close_dollars")),
                                        f((x.get("yes_ask") or {}).get("close_dollars"))]
                                       for x in c.get("candlesticks") or []])) + "\n")
            if (i + 1) % 200 == 0:
                fh.flush()
                log(f"trades {i + 1}/{len(chosen)}")
    log("fetch done")


def bf_glob():
    return f"markout_{TAG}_backfill_*.jsonl.gz" if TAG else "markout_backfill_*.jsonl.gz"


def read_backfill():
    out = defaultdict(list)
    for fp in sorted(DATA.glob(bf_glob())):
        try:
            with gzip.open(fp, "rt") as fh:
                for line in fh:
                    try:
                        r = json.loads(line)
                    except ValueError:
                        break
                    out[r["market"]] += r["trades"]
        except (EOFError, OSError):
            continue
    return out


def backfill(gap):
    """Trades before Kalshi's archive cutoff, which `markets/trades` does not return (found after the first run)."""
    cl = Slow(gap)
    cut = cutoff(cl)
    by_m = candidates()
    done = set(read_backfill())
    todo = []
    for r in read_mk():
        t = r["market"]
        a = min(ts(p["start_date"]) for p in by_m[t])
        if a < cut and t not in done:
            todo.append((t, a, min(cut + D, max(ts(p["end_date"]) for p in by_m[t]))))
    log(f"archive cutoff {datetime.fromtimestamp(cut, timezone.utc).isoformat()}; {len(todo)} markets to backfill")
    with gzip.open(DATA / bf_glob().replace("*", str(int(time.time()))), "wt") as fh:
        for i, (t, a, b) in enumerate(todo):
            tr = trades_archived(cl, t, a, b)
            fh.write(json.dumps(dict(market=t, trades=[
                [x.get("taker_side"), f(x.get("yes_price_dollars")), f(x.get("count_fp")) or 0.0, ts(x["created_time"])]
                for x in tr])) + "\n")
            if (i + 1) % 200 == 0:
                fh.flush()
                log(f"backfill {i + 1}/{len(todo)}")
    log("backfill done")


def tstat(xs):
    n = len(xs)
    if n < 2:
        return None
    m = sum(xs) / n
    v = sum((x - m) ** 2 for x in xs) / (n - 1)
    return m / math.sqrt(v / n) if v > 0 else None


def run():
    by_m = candidates()
    meta = json.loads(META.read_text())
    ser = json.loads(SER.read_text())
    progs, skipped, fees_excl = [], 0, 0
    bucket = defaultdict(lambda: [0.0, 0.0])
    bf = read_backfill()
    for r in read_mk():
        t = r["market"]
        r["trades"] = merge(r["trades"], bf.get(t, []))
        m = meta[t]
        s = by_m[t][0]["series_ticker"]
        info = ser.get(s) or {}
        if "maker" in (info.get("fee_type") or ""):
            fees_excl += 1
            continue
        cs = sorted(c for c in r["candles"] if c[1] is not None and c[2] is not None and 0 < c[2] - c[1] <= 0.20 + 1e-9
                    and 0 < c[1] and c[2] < 1)
        ct = [c[0] for c in cs]
        if m.get("result") in ("yes", "no"):
            last = 1.0 if m["result"] == "yes" else 0.0
        elif m.get("yes_bid") and m.get("yes_ask") and m["yes_ask"] > m["yes_bid"]:
            last = (m["yes_bid"] + m["yes_ask"]) / 2
        else:
            last = None

        def mid_after(x):
            i = bisect_left(ct, x)
            return (cs[i][1] + cs[i][2]) / 2 if i < len(cs) else None

        for p in by_m[t]:
            a, b = ts(p["start_date"]), ts(p["end_date"])
            M24 = M1 = ML = 0.0
            q = 0.0
            for side, yp, n, x in r["trades"]:
                if not (a <= x < b) or yp is None or side not in ("yes", "no"):
                    continue
                v24, v1 = mid_after(x + 24 * H), mid_after(x + H)
                if v24 is None:
                    skipped += 1
                    continue
                sgn = 1 if side == "no" else -1          # maker bought YES (+) or NO (-)
                M24 += n * sgn * (v24 - yp)
                if v1 is not None:
                    M1 += n * sgn * (v1 - yp)
                if last is not None:
                    ML += n * sgn * (last - yp)
                q += n
                mp = yp if side == "no" else 1 - yp
                k = min(int(mp * 10), 9)
                bucket[k][0] += n
                bucket[k][1] += n * sgn * (v24 - yp)
            progs.append(dict(market=t, event=m["event"], category=info.get("category"), end=b,
                              R=p["period_reward"] / 1e4, M24=M24, M1=M1, ML=ML, q=q))
    ends = sorted(p["end"] for p in progs)
    med = ends[len(ends) // 2] if ends else 0
    ev = defaultdict(lambda: dict(v=0.0, end=0.0))
    for p in progs:
        e = ev[p["event"]]
        e["v"] += p["R"] + p["M24"]
        e["end"] = max(e["end"], p["end"])
    xs = [e["v"] for e in ev.values()]
    t = tstat(xs)
    h1 = sum(e["v"] for e in ev.values() if e["end"] < med)
    h2 = sum(e["v"] for e in ev.values() if e["end"] >= med)
    R, M24 = sum(p["R"] for p in progs), sum(p["M24"] for p in progs)
    cat = defaultdict(lambda: [0, 0.0, 0.0])
    for p in progs:
        c = cat[p["category"]]
        c[0] += 1
        c[1] += p["R"]
        c[2] += p["M24"]
    out = dict(declared="2026-12-05", archived_trades_merged=sum(len(v) for v in bf.values()),
               markets=len({p["market"] for p in progs}), events=len(ev), programs=len(progs),
               maker_fee_markets_excluded=fees_excl, fills_skipped_no_quote=skipped,
               maker_contracts=round(sum(p["q"] for p in progs)), reward_usd=round(R, 2),
               markout_24h_usd=round(M24, 2), markout_1h_usd=round(sum(p["M1"] for p in progs), 2),
               markout_latest_usd=round(sum(p["ML"] for p in progs), 2),
               upper_bound_usd=round(R + M24, 2), breakeven_share=round(-M24 / R, 4) if R else None,
               t_events=t and round(t, 2), half1_usd=round(h1, 2), half2_usd=round(h2, 2),
               by_category={k: dict(programs=v[0], reward=round(v[1], 2), markout_24h=round(v[2], 2),
                                    breakeven_share=round(-v[2] / v[1], 3) if v[1] else None)
                            for k, v in sorted(cat.items(), key=lambda kv: -kv[1][1])},
               by_maker_price={f"{k * 10}-{k * 10 + 10}c": dict(contracts=round(v[0]),
                                                                markout_c=round(100 * v[1] / v[0], 3) if v[0] else None)
                               for k, v in sorted(bucket.items())})
    out["verdict"] = ("PASS: long-dated quoting can pay as a group" if R + M24 > 0 and (t or 0) >= 2 and h1 > 0 and h2 > 0
                      else "FAIL")
    OUT.write_text(json.dumps(out, indent=1))
    print(json.dumps(out, indent=1))


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["fetch", "backfill", "run"])
    ap.add_argument("--gap", type=float, default=0.3)
    ap.add_argument("--tag", default="", choices=sorted(RUNS))
    a = ap.parse_args(argv)
    use(a.tag)
    {"fetch": fetch, "backfill": backfill}.get(a.cmd, lambda g: run())(a.gap)


if __name__ == "__main__":
    main()
