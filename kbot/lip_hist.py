"""Do Kalshi's liquidity rewards cover what resting orders lose to the traders who fill them?

Declared 2026-12-05, before any trade of these markets was downloaded.

Kalshi lists its finished liquidity programs (`incentive_programs`,
status paid_out and closed): market, period start and end, reward. For each
finished program on a market that has since settled YES or NO, every trade in
the program's period is read from `markets/trades` (min_ts/max_ts). A trade
has a taker side; the resting order on the other side is the maker. The maker
of a trade bought the other side at that side's price:
    maker P&L per contract = 1 if the market settled on the maker's side, else 0,
                             minus the maker's price
(no maker fee where the series fee type has no maker fee; series with maker
fees are reported separately).

All resting orders together receive at most the whole reward (snapshots
without 1,000 contracts on both sides pay nobody), and together they take every
maker fill. So per program
    liquidity providers' best case = reward + sum of maker P&L
is an upper bound on what quoting in that market made for the group. If it
is negative, the reward does not cover the fills and quoting there loses; if
it is positive, quoting can pay, and the forward test (kbot.lip paper) measures
the part of the reward that is actually paid and a single quoter's fills.

Pre-declared outputs (reports/lip_hist.json):
* totals: programs, markets, reward, maker contracts, maker P&L, and their sum;
  reward per maker contract and maker P&L per maker contract;
* t of the per-event sums (reward + maker P&L) over events, one-sided;
* the same by category, by reward per day (quintiles), by maker price bucket
  (maker P&L only), and for the last hour before close vs earlier;
* the share of programs whose upper bound is positive.
Verdict rule, fixed now: "quoting for rewards pays as a group" only if the
total upper bound is positive with t >= 2 over events; a subgroup counts only
if it also holds in both halves of the period (split by program start).

Universe and caps (fixed now): liquidity programs with status paid_out (the
listing was read to 400 pages: 378,629 liquidity programs starting Feb 3 -
Dec 3 2026), whose market has settled yes/no; markets ordered by their latest
program end, newest first, at most 6,000 markets and at most 150 per series;
trades read up to 50,000 per program.

  python -m kbot.lip_hist fetch
  python -m kbot.lip_hist run
"""
from __future__ import annotations

import argparse
import gzip
import json
import math
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from .all_mass import Slow
from .weather_data import f

DATA = Path("data/lip")
PROGS = DATA / "past_programs.json.gz"
TRADES = "hist_trades_*.jsonl.gz"                 # one file per fetch run, so a killed run cannot corrupt earlier ones
OUT = Path("reports/lip_hist.json")
MAX_MARKETS, PER_SERIES, MAX_TRADES = 6000, 150, 50000


def ts(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()


def log(s):
    print(f"{datetime.now(timezone.utc).isoformat(timespec='seconds')} {s}", flush=True)


def programs():
    ps = json.load(gzip.open(PROGS, "rt"))
    seen, out = set(), []
    for p in ps:
        if p.get("incentive_type") != "liquidity" or p["id"] in seen:
            continue
        seen.add(p["id"])
        out.append(p)
    return out


def market_meta(cl, tickers):
    meta = {}
    tickers = list(tickers)
    for i in range(0, len(tickers), 100):
        d = cl.get("markets", {"tickers": ",".join(tickers[i:i + 100]), "limit": 100}) or {}
        for m in d.get("markets") or []:
            meta[m["ticker"]] = dict(result=m.get("result"), status=m.get("status"), close_ts=ts(m["close_time"]),
                                     event=m["event_ticker"])
    return meta


def trades(cl, tk, a, b):
    out, cursor = [], None
    while len(out) < MAX_TRADES:
        p = {"ticker": tk, "min_ts": int(a), "max_ts": int(b), "limit": 1000}
        if cursor:
            p["cursor"] = cursor
        d = cl.get("markets/trades", p) or {}
        out += d.get("trades") or []
        cursor = d.get("cursor")
        if not cursor or not d.get("trades"):
            break
    return out


CUTOFF_URL = "historical/cutoff"


def cutoff(cl):
    """Trades created before this time are served only by `historical/trades` (Kalshi archives older data)."""
    d = cl.get(CUTOFF_URL, {}) or {}
    return ts(d["trades_created_ts"])


def trades_archived(cl, tk, a, b):
    """Same as trades(), from Kalshi's archive of trades older than the cutoff."""
    out, cursor = [], None
    while len(out) < MAX_TRADES:
        p = {"ticker": tk, "min_ts": int(a), "max_ts": int(b), "limit": 1000}
        if cursor:
            p["cursor"] = cursor
        d = cl.get("historical/trades", p) or {}
        out += d.get("trades") or []
        cursor = d.get("cursor")
        if not cursor or not d.get("trades"):
            break
    return out


def merge(live, archived):
    """Live trades plus the archived trades that are not already among them. Identical trades (same side, price,
    size, millisecond) are real and kept; only the overlap between the two sources is dropped, by count."""
    from collections import Counter
    key = lambda x: (x[0], x[1], x[2], round(x[3], 3))
    have = Counter(key(x) for x in live)
    out = list(live)
    for x in archived:
        k = key(x)
        if have[k] > 0:
            have[k] -= 1
        else:
            out.append(x)
    return sorted(out, key=lambda x: x[3])


def read_trades():
    """Every complete line of every fetch file (a run killed mid-write loses only its last lines)."""
    for fp in sorted(DATA.glob(TRADES)):
        try:
            with gzip.open(fp, "rt") as fh:
                for line in fh:
                    try:
                        yield json.loads(line)
                    except ValueError:
                        return
        except (EOFError, OSError):
            continue


def fetch(gap):
    cl = Slow(gap)
    ps = programs()
    by_m = defaultdict(list)
    for p in ps:
        by_m[p["market_ticker"]].append(p)
    log(f"{len(ps)} finished liquidity programs on {len(by_m)} markets")
    meta_p = DATA / "hist_meta.json"
    meta = json.loads(meta_p.read_text()) if meta_p.exists() else {}
    order = sorted(by_m, key=lambda t: -max(ts(p["end_date"]) for p in by_m[t]))     # newest programs first
    per_s, chosen = defaultdict(int), []
    for i in range(0, len(order), 2000):
        part = [t for t in order[i:i + 2000] if per_s[by_m[t][0]["series_ticker"]] < PER_SERIES]
        meta.update(market_meta(cl, [t for t in part if t not in meta]))
        meta_p.write_text(json.dumps(meta))
        for t in part:
            s = by_m[t][0]["series_ticker"]
            if t in meta and meta[t]["result"] in ("yes", "no") and per_s[s] < PER_SERIES and len(chosen) < MAX_MARKETS:
                per_s[s] += 1
                chosen.append(t)
        log(f"meta {len(meta)}, chosen {len(chosen)}")
        if len(chosen) >= MAX_MARKETS:
            break
    log(f"{len(chosen)} settled markets chosen over {len(per_s)} series")
    ser_p = DATA / "hist_series.json"
    ser = json.loads(ser_p.read_text()) if ser_p.exists() else {}
    for s in per_s:
        if s not in ser:
            d = (cl.get(f"series/{s}", {}) or {}).get("series") or {}
            ser[s] = dict(fee_type=d.get("fee_type"), category=d.get("category"))
    ser_p.write_text(json.dumps(ser))
    done = {r["id"] for r in read_trades()}
    with gzip.open(DATA / f"hist_trades_{int(time.time())}.jsonl.gz", "wt") as fh:
        for i, t in enumerate(chosen):
            for p in by_m[t]:
                if p["id"] in done:
                    continue
                tr = trades(cl, t, ts(p["start_date"]), ts(p["end_date"]))
                fh.write(json.dumps(dict(id=p["id"], market=t, trades=[
                    [x.get("taker_side"), f(x.get("yes_price_dollars")), f(x.get("count_fp")) or 0.0,
                     ts(x["created_time"])] for x in tr])) + "\n")
                done.add(p["id"])
            if (i + 1) % 200 == 0:
                fh.flush()
                log(f"trades: {i + 1}/{len(chosen)} markets")
    log("fetch done")


def run():
    ps = {p["id"]: p for p in programs()}
    meta = json.loads((DATA / "hist_meta.json").read_text())
    fees = json.loads((DATA / "hist_series.json").read_text())
    rows, seen = [], set()
    for r in read_trades():
            if r["id"] in seen:
                continue
            seen.add(r["id"])
            p, m = ps[r["id"]], meta[r["market"]]
            res = m["result"]
            a, b = ts(p["start_date"]), ts(p["end_date"])
            pnl = vol = pnl_last = vol_last = 0.0
            buckets = defaultdict(lambda: [0.0, 0.0])
            for side, yp, n, t in r["trades"]:
                if yp is None or n <= 0 or side not in ("yes", "no"):
                    continue
                mk = "no" if side == "yes" else "yes"
                px = yp if mk == "yes" else round(1 - yp, 4)
                g = n * ((1.0 if res == mk else 0.0) - px)
                pnl += g
                vol += n
                bk = min(9, int(px * 10))
                buckets[bk][0] += g
                buckets[bk][1] += n
                if t >= m["close_ts"] - 3600:
                    pnl_last += g
                    vol_last += n
            fe = fees.get(p["series_ticker"], {})
            rows.append(dict(id=r["id"], market=r["market"], event=m["event"], series=p["series_ticker"],
                             category=fe.get("category"), fee_type=fe.get("fee_type"), start=a,
                             days=(b - a) / 86400, reward=p["period_reward"] / 1e4, maker_pnl=pnl, maker_vol=vol,
                             pnl_last=pnl_last, vol_last=vol_last, buckets={k: v for k, v in buckets.items()}))

    def block(rs):
        if not rs:
            return None
        ev = defaultdict(float)
        for r in rs:
            ev[r["event"]] += r["reward"] + r["maker_pnl"]
        x = np.array(list(ev.values()))
        t = float(x.mean() / (x.std(ddof=1) / math.sqrt(len(x)))) if len(x) > 1 and x.std(ddof=1) > 0 else None
        rew, pnl, vol = sum(r["reward"] for r in rs), sum(r["maker_pnl"] for r in rs), sum(r["maker_vol"] for r in rs)
        return dict(programs=len(rs), markets=len({r["market"] for r in rs}), events=len(ev), reward=round(rew, 2),
                    maker_pnl=round(pnl, 2), upper_bound=round(rew + pnl, 2), maker_contracts=round(vol),
                    reward_per_contract_c=round(100 * rew / vol, 3) if vol else None,
                    maker_pnl_per_contract_c=round(100 * pnl / vol, 3) if vol else None,
                    t_events=None if t is None else round(t, 2),
                    share_positive=round(sum(1 for r in rs if r["reward"] + r["maker_pnl"] > 0) / len(rs), 3))

    rows.sort(key=lambda r: r["start"])
    half = len(rows) // 2
    out = dict(all=block(rows), first_half=block(rows[:half]), second_half=block(rows[half:]),
               no_maker_fee=block([r for r in rows if "maker" not in str(r["fee_type"])]),
               maker_fee=block([r for r in rows if "maker" in str(r["fee_type"])]))
    out["by_category"] = {c: block([r for r in rows if r["category"] == c]) for c in sorted({str(r["category"]) for r in rows})
                          if c != "None"}
    rpd = np.array([r["reward"] / max(r["days"], 1e-6) for r in rows])
    qs = np.quantile(rpd, [0.2, 0.4, 0.6, 0.8]) if len(rows) else []
    out["by_reward_per_day_quintile"] = {
        f"q{i + 1}": block([r for r, v in zip(rows, rpd) if (i == 0 or v > qs[i - 1]) and (i == 4 or v <= qs[i])])
        for i in range(5)}
    agg = defaultdict(lambda: [0.0, 0.0])
    for r in rows:
        for k, (g, n) in r["buckets"].items():
            agg[int(k)][0] += g
            agg[int(k)][1] += n
    out["maker_pnl_by_price_c"] = {f"{10 * k}-{10 * k + 10}c": dict(contracts=round(n), pnl_per_contract_c=round(100 * g / n, 3))
                                   for k, (g, n) in sorted(agg.items()) if n}
    vl, pl = sum(r["vol_last"] for r in rows), sum(r["pnl_last"] for r in rows)
    ve, pe = sum(r["maker_vol"] for r in rows) - vl, sum(r["maker_pnl"] for r in rows) - pl
    out["last_hour_vs_earlier"] = dict(last_hour=dict(contracts=round(vl), pnl_per_contract_c=round(100 * pl / vl, 3) if vl else None),
                                       earlier=dict(contracts=round(ve), pnl_per_contract_c=round(100 * pe / ve, 3) if ve else None))
    top = sorted(((s, block([r for r in rows if r["series"] == s])) for s in {r["series"] for r in rows}),
                 key=lambda x: -x[1]["reward"])[:25]
    out["top_series_by_reward"] = dict(top)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(out, indent=1))
    print(json.dumps({k: out[k] for k in ("all", "first_half", "second_half", "no_maker_fee", "maker_fee")}, indent=1))
    print(json.dumps(out["by_reward_per_day_quintile"], indent=1))
    print(json.dumps(out["last_hour_vs_earlier"]), json.dumps(out["maker_pnl_by_price_c"]))


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["fetch", "run"])
    ap.add_argument("--gap", type=float, default=0.3)
    a = ap.parse_args(argv)
    fetch(a.gap) if a.cmd == "fetch" else run()


if __name__ == "__main__":
    main()
