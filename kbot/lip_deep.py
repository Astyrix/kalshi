"""Deep resting orders in YouTube-views markets: do fills eat the liquidity reward?

Declared 2026-12-05 13:00 UTC, before any trade or result of these markets was
downloaded or looked at.

Why: the forward paper test (kbot.lip paper) quotes 20 YouTube-views markets
(series KXYTVIEWSW) and earns their liquidity reward with Target-size bids, 12
of 20 markets at 1c on both sides. It has no fills yet and its markets settle on
Dec 8. The open risk is the end of each market: once the outcome is known,
traders sweep the sure side (buy YES at 99c = fill our 1c NO bid, or sell YES at
1c = fill our 1c YES bid) and every such fill loses its price at settlement.
This test measures that cost on settled history.

Universe (fixed now): every market of series KXYTVIEWSW, KXYTVIEWSHIGH,
KXYTVIEWSD, KXYTVIEWS with at least one finished (paid_out) liquidity program in
data/lip/past_programs.json.gz, that settled yes or no, and whose trades were
NOT downloaded by kbot.lip_hist (those markets fed an earlier test). No cap.

Quoting window, mirroring the paper rules: a program period counts if at its
start the market closes more than 6 h later and the period lasts at least 2 h;
we quote from that period's start to its end (or the close). Trades come from
`markets/trades` over each market's quoting windows.

Our orders: a YES bid at P and a NO bid at P (= a YES ask at 1 - P), each of
Target Size (the program's target_size_fp); a side stops once 2 x Target has
filled (orders refill at once: more fills than the paper bot, so conservative).
Fill models:
* "queue-first" (primary, worst case for fills): every taker contract at our
  price or through it fills us: YES bid P by NO takers at YES price <= P; NO bid
  P by YES takers at YES price >= 1 - P;
* "through-only": only trades strictly through our price fill us.
P&L per filled contract: 1 - P if the market settled on our side, else -P; no
maker fee (the series has fee_type without maker fees; checked and reported).
Reward: the program's period_reward x (our quoting time in the period / period
length), summed over counted periods.

Pre-declared outputs (reports/lip_deep.json), for P = 1c, 2c, 3c x both fill
models: markets, events, markets with fills, contracts filled, fill P&L,
reward in the windows, break-even share = -fill P&L / reward (the share of the
reward we must win for fills to be paid for), the 10 largest event losses.
Verdict rule (fixed now), on P = 1c, queue-first: "fills leave room for the
reward" only if, per event, 0.5 x reward + fill P&L sums to > 0 with t >= 2
over events AND is positive in both halves (events split at the median close
date). The 0.5 is an assumed share of the reward; the forward test measures the
real share. This test says nothing about competition for the reward.

Data fix (2026-12-05, after the first run): Kalshi serves trades older than its
archive cutoff (Oct 6 2026) only from `historical/trades`; `markets/trades`
returns none of them, so the first run missed fills in windows before Oct 6.
`backfill` reads them from the archive and `run` merges both sources. Rules
and verdict are unchanged.

  python -m kbot.lip_deep fetch
  python -m kbot.lip_deep backfill
  python -m kbot.lip_deep run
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

from .all_mass import Slow
from .lip_hist import cutoff, market_meta, merge, programs, read_trades as hist_trades, trades, trades_archived, ts
from .weather_data import f

DATA = Path("data/lip")
META = DATA / "deep_meta.json"
TRADES = "deep_trades_*.jsonl.gz"
OUT = Path("reports/lip_deep.json")
SERIES = ("KXYTVIEWSW", "KXYTVIEWSHIGH", "KXYTVIEWSD", "KXYTVIEWS")
PRICES = (0.01, 0.02, 0.03)
H = 3600
D = 86400


def log(s):
    print(f"{datetime.now(timezone.utc).isoformat(timespec='seconds')} {s}", flush=True)


def universe():
    seen = {r["market"] for r in hist_trades()}
    by_m = defaultdict(list)
    for p in programs():
        if p["series_ticker"] in SERIES and p.get("_status") == "paid_out" and p["market_ticker"] not in seen:
            by_m[p["market_ticker"]].append(p)
    return by_m, len(seen)


def windows(progs, close):
    """Counted program periods, clipped at the close: [(start, end, reward_in_window, target)]."""
    out = []
    for p in sorted(progs, key=lambda p: p["start_date"]):
        a, b = ts(p["start_date"]), ts(p["end_date"])
        if b - a < 2 * H or close - a <= 6 * H:
            continue
        e = min(b, close)
        if e > a:
            out.append((a, e, p["period_reward"] / 1e4 * (e - a) / (b - a), float(p["target_size_fp"])))
    return out


def read_deep():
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
    by_m, n_seen = universe()
    log(f"{len(by_m)} YouTube-views markets with paid-out programs, excluding {n_seen} markets the earlier test fetched")
    meta = json.loads(META.read_text()) if META.exists() else {}
    todo = [t for t in by_m if t not in meta]
    for i in range(0, len(todo), 2000):
        meta.update(market_meta(cl, todo[i:i + 2000]))
        META.write_text(json.dumps(meta))
    fees = {}
    for s in SERIES:
        d = (cl.get(f"series/{s}", {}) or {}).get("series") or {}
        fees[s] = d.get("fee_type")
    (DATA / "deep_series.json").write_text(json.dumps(fees))
    log(f"meta {len(meta)}; fee types {fees}")
    done = {r["market"] for r in read_deep()}
    chosen = [t for t in by_m if t in meta and meta[t]["result"] in ("yes", "no") and t not in done]
    log(f"{len(chosen)} settled markets to fetch")
    with gzip.open(DATA / f"deep_trades_{int(time.time())}.jsonl.gz", "wt") as fh:
        for i, t in enumerate(chosen):
            ws = windows(by_m[t], meta[t]["close_ts"])
            tr = []
            if ws:
                tr = trades(cl, t, min(w[0] for w in ws), max(w[1] for w in ws))
            fh.write(json.dumps(dict(market=t, trades=[
                [x.get("taker_side"), f(x.get("yes_price_dollars")), f(x.get("count_fp")) or 0.0,
                 ts(x["created_time"])] for x in tr])) + "\n")
            if (i + 1) % 200 == 0:
                fh.flush()
                log(f"trades: {i + 1}/{len(chosen)} markets")
    log("fetch done")


def read_backfill():
    out = defaultdict(list)
    for fp in sorted(DATA.glob("deep_backfill_*.jsonl.gz")):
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
    by_m, _ = universe()
    meta = json.loads(META.read_text())
    done = set(read_backfill())
    todo = []
    for r in read_deep():
        t = r["market"]
        ws = windows(by_m[t], meta[t]["close_ts"])
        if ws and min(w[0] for w in ws) < cut and t not in done:
            todo.append((t, min(w[0] for w in ws), min(cut + D, max(w[1] for w in ws))))
    log(f"archive cutoff {datetime.fromtimestamp(cut, timezone.utc).isoformat()}; {len(todo)} markets to backfill")
    with gzip.open(DATA / f"deep_backfill_{int(time.time())}.jsonl.gz", "wt") as fh:
        for i, (t, a, b) in enumerate(todo):
            tr = trades_archived(cl, t, a, b)
            fh.write(json.dumps(dict(market=t, trades=[
                [x.get("taker_side"), f(x.get("yes_price_dollars")), f(x.get("count_fp")) or 0.0, ts(x["created_time"])]
                for x in tr])) + "\n")
            if (i + 1) % 200 == 0:
                fh.flush()
                log(f"backfill {i + 1}/{len(todo)}")
    log("backfill done")


def simulate(tr, ws, result, P, model):
    """Fill P&L of a YES bid at P and a NO bid at P over the windows."""
    pnl, filled = 0.0, 0.0
    for side in ("yes", "no"):
        got = 0.0
        for a, b, _, target in ws:
            cap = 2 * target
            for tk_side, yp, q, t in tr:
                if not (a <= t < b) or yp is None or got >= cap:
                    continue
                if side == "yes":
                    hit = tk_side == "no" and (yp <= P + 1e-9 if model == "queue" else yp < P - 1e-9)
                else:
                    hit = tk_side == "yes" and (yp >= 1 - P - 1e-9 if model == "queue" else yp > 1 - P + 1e-9)
                if hit:
                    x = min(q, cap - got)
                    got += x
            # cap counts over the whole market, so carry `got` across windows
        win = (result == side)
        pnl += got * ((1 - P) if win else -P)
        filled += got
    return pnl, filled


def tstat(xs):
    n = len(xs)
    if n < 2:
        return None
    m = sum(xs) / n
    v = sum((x - m) ** 2 for x in xs) / (n - 1)
    return m / math.sqrt(v / n) if v > 0 else None


def run():
    by_m, _ = universe()
    meta = json.loads(META.read_text())
    fees = json.loads((DATA / "deep_series.json").read_text())
    rows = []
    bf = read_backfill()
    for r in read_deep():
        t = r["market"]
        m = meta[t]
        ws = windows(by_m[t], m["close_ts"])
        tr = merge(r["trades"], bf.get(t, []))
        rows.append(dict(market=t, event=m["event"], close=m["close_ts"], result=m["result"], ws=ws, tr=tr,
                         reward=sum(w[2] for w in ws)))
    rows = [x for x in rows if x["ws"]]
    out = dict(declared="2026-12-05", archived_trades_merged=sum(len(v) for v in bf.values()), fee_types=fees, markets=len(rows), events=len({x["event"] for x in rows}),
               reward_usd=round(sum(x["reward"] for x in rows), 2), variants={})
    closes = sorted({x["event"]: x["close"] for x in rows}.values())
    med = closes[len(closes) // 2] if closes else 0
    for P in PRICES:
        for model in ("queue", "through"):
            ev = defaultdict(lambda: dict(rew=0.0, pnl=0.0, close=0.0))
            nf, q = 0, 0.0
            for x in rows:
                pnl, filled = simulate(x["tr"], x["ws"], x["result"], P, model)
                e = ev[x["event"]]
                e["rew"] += x["reward"]
                e["pnl"] += pnl
                e["close"] = max(e["close"], x["close"])
                nf += filled > 0
                q += filled
            rew = sum(e["rew"] for e in ev.values())
            pnl = sum(e["pnl"] for e in ev.values())
            net = [0.5 * e["rew"] + e["pnl"] for e in ev.values()]
            h1 = [0.5 * e["rew"] + e["pnl"] for e in ev.values() if e["close"] < med]
            h2 = [0.5 * e["rew"] + e["pnl"] for e in ev.values() if e["close"] >= med]
            worst = sorted(((k, round(e["pnl"], 2), round(e["rew"], 2)) for k, e in ev.items()), key=lambda z: z[1])[:10]
            out["variants"][f"{int(round(P * 100))}c_{model}"] = dict(
                markets_with_fills=nf, contracts_filled=round(q), fill_pnl_usd=round(pnl, 2), reward_usd=round(rew, 2),
                breakeven_share=round(-pnl / rew, 4) if rew else None,
                half_share_net_usd=round(sum(net), 2), t_events=tstat(net) and round(tstat(net), 2),
                half1=dict(events=len(h1), net=round(sum(h1), 2)), half2=dict(events=len(h2), net=round(sum(h2), 2)),
                worst_events=worst)
    v = out["variants"]["1c_queue"]
    out["verdict"] = ("PASS: fills leave room for the reward" if v["half_share_net_usd"] > 0 and (v["t_events"] or 0) >= 2
                      and v["half1"]["net"] > 0 and v["half2"]["net"] > 0 else "FAIL")
    OUT.write_text(json.dumps(out, indent=1))
    print(json.dumps(out, indent=1))


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["fetch", "backfill", "run"])
    ap.add_argument("--gap", type=float, default=0.3)
    a = ap.parse_args(argv)
    {"fetch": fetch, "backfill": backfill}.get(a.cmd, lambda g: run())(a.gap)


if __name__ == "__main__":
    main()
