"""Kalshi combo (parlay) markets: what do the sellers of combos earn?

Declared 2026-12-06, before the listing below was downloaded. Seen before:
the 18 KXMVE* series, the fields of 2 markets and 1 trade, and one probe of
the hour Dec 1 00:00-01:00 UTC (15,875 settled KXMVECROSSCATEGORY markets,
21.5M contracts, $478k of YES at the last price, 1,087 settled YES).

Combos are created on request (RFQ): a trader asks for a parlay, market makers
quote, and the trader buys YES from the best quote. The seller holds NO. If
combo buyers pay a large margin, as sportsbook parlay bettors do, quoting
combos is a business; it needs Kalshi API access to see and answer RFQs, which
this project does not have, so this is a measurement, not a paper strategy.

Data: every market in every KXMVE* series with a close time Nov 1 - Dec 5 2026
(UTC), settled, with volume > 0: ticker, series, close time, volume, last
price, result, number of legs and the series of each leg.

Measure, per market: YES buyers' P&L = volume x (1 if YES else 0 - last
price), i.e. as if every contract traded at the last price; sellers' P&L is
its negative (before any maker fee). Checked on 2,000 markets sampled by hash,
whose trades are fetched: the exact P&L (sum over trades of count x (payoff -
price)) against the last-price version.

Test: sellers' P&L summed per close date (UTC); pass if the mean per date > 0,
t >= 2 over dates and both halves of the dates positive. Reported: the
margin (sellers' P&L / YES premium paid), by YES price band (0-2c, 2-5c,
5-10c, 10-25c, 25-50c, 50-100c), by number of legs, by the category of the
legs, and the YES rate against the mean price in each band.

  python -m kbot.mve_study list --part 0/2
  python -m kbot.mve_study trades
  python -m kbot.mve_study run

Deviations: none in the rules. The run step was changed in 3f5a5d6,
committed before the sample trades or the run, to stream the hash sample and
load only sampled tickers, because sorting ~50M rows would not fit in memory;
same sample, same sums.

Result (2026-12-06, reports/mve_study.json): PASS. 52.9M settled combos
(3 of the 18 series had any: KXMVECROSSCATEGORY 51.0M, ...CATEGORY0 1.9M,
-1MISS 491), 97.6B contracts, $4.19B of YES premium at the last price.
Sellers kept $448M, a 10.7% margin. By close date: mean +$12.8M, t 4.55,
28 of 35 dates positive, halves +$110M / +$338M. Sample check (2,000 by
hash): exact P&L +$18.7k against +$28.8k at the last price; same sign,
about two thirds. Margin by YES price: 0-2c 58.9%, 2-5c 40.2%, 5-10c 33.7%,
10-25c 23.0%, 25-50c 12.0%, 50-100c -0.3% (YES rate 0.27% against a mean
price of 0.61% in 0-2c; 76.5% against 77.5% in 50-100c). By legs: 2 legs
5.7%, 3 9.3%, 4-7 10-11%, 10+ 18.2%.

Post-hoc, descriptive (after the result, not part of the test):
- Same sample, counting each trade from the maker's side (taker_side "no"
  means the maker bought YES, e.g. a buyer cashing out; 8% of contracts):
  makers +$15.9k, 55% of the last-price figure; 20.2% of the YES premium
  the takers paid, against 26.4% at the last price.
- Margin by date runs from -15% to +31%; the losing dates (Nov 2, 4, 8, 9,
  10, 16, Dec 1) are mostly Monday UTC closes, i.e. Sunday NFL slates.
  Nov 1-10 netted only about +1%, which is why the 10-day interim looked flat.
- Sellers' P&L is 0.48% of the NO collateral they posted ($93.4B in all).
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

from .kalshi_nothing import Quick, log, ts
from .weather_data import f

DATA = Path("data/mve_study")
REPORT = Path("reports/mve_study.json")
START = datetime(2026, 11, 1, tzinfo=timezone.utc).timestamp()
END = datetime(2026, 12, 6, tzinfo=timezone.utc).timestamp()
DAY = 86400
BANDS = [(0, 0.02), (0.02, 0.05), (0.05, 0.10), (0.10, 0.25), (0.25, 0.50), (0.50, 1.01)]
SAMPLE = 2000


def series(cl):
    return sorted(s["ticker"] for s in (cl.get("series", {}) or {}).get("series") or [] if s["ticker"].startswith("KXMVE"))


def lst(part=0, parts=1):
    """Each part takes every parts-th day; one file per day so a restart resumes."""
    DATA.mkdir(parents=True, exist_ok=True)
    cl = Quick(0.15)
    ss = series(cl)
    days = [START + k * DAY for k in range(int((END - START) // DAY))][part::parts]
    for d0 in days:
        fp = DATA / f"day_{datetime.fromtimestamp(d0, timezone.utc).date()}.jsonl.gz"
        if fp.exists() and (DATA / (fp.name + ".done")).exists():
            continue
        n = 0
        with gzip.open(fp, "wt") as fh:
            for s in ss:
                for h0 in range(int(d0), int(d0 + DAY), 6 * 3600):   # 6-hour windows keep cursors short
                    cursor = None
                    for _ in range(2000):
                        p = {"series_ticker": s, "status": "settled", "min_close_ts": h0, "max_close_ts": h0 + 6 * 3600 - 1, "limit": 1000}
                        if cursor:
                            p["cursor"] = cursor
                        r = cl.get("markets", p) or {}
                        ms = r.get("markets") or []
                        for m in ms:
                            v = f(m.get("volume_fp")) or 0
                            if v <= 0 or m.get("result") not in ("yes", "no"):
                                continue
                            legs = m.get("mve_selected_legs") or []
                            fh.write(json.dumps(dict(t=m["ticker"], s=s, c=m.get("close_time"), v=v, p=f(m.get("last_price_dollars")),
                                                     r=m["result"], n=len(legs),
                                                     ls=sorted({(x.get("market_ticker") or "").split("-")[0] for x in legs}))) + "\n")
                            n += 1
                        cursor = r.get("cursor")
                        if not cursor or not ms:
                            break
        (DATA / (fp.name + ".done")).write_text(str(n))
        log(f"part {part}: {fp.name} {n} markets")
    log(f"list part {part} done")


def rows():
    for fp in sorted(DATA.glob("day_*.jsonl.gz")):
        if not (DATA / (fp.name + ".done")).exists():
            continue
        try:
            for line in gzip.open(fp, "rt"):
                try:
                    yield json.loads(line)
                except ValueError:
                    continue
        except (EOFError, OSError):
            continue


def sampled(t):
    return int(hashlib.sha1(t.encode()).hexdigest()[:8], 16)


def trades():
    import heapq
    R = [m for _, _, m in heapq.nsmallest(SAMPLE, ((sampled(m["t"]), m["t"], m) for m in rows() if m["p"] is not None),
                                          key=lambda x: (x[0], x[1]))]
    cl = Quick(0.2)
    out = DATA / "sample_trades.jsonl.gz"
    done = set()
    if out.exists():
        try:
            done = {json.loads(l)["t"] for l in gzip.open(out, "rt")}
        except (EOFError, OSError, ValueError):
            pass
    with gzip.open(out, "at") as fh:
        for i, m in enumerate(R):
            if m["t"] in done:
                continue
            tr, cursor = [], None
            for path in ("historical/trades", "markets/trades"):
                for _ in range(50):
                    p = {"ticker": m["t"], "limit": 1000}
                    if cursor:
                        p["cursor"] = cursor
                    r = cl.get(path, p) or {}
                    tt = r.get("trades") or []
                    tr += [(f(x.get("count_fp")), f(x.get("yes_price_dollars")), x.get("taker_side")) for x in tt]
                    cursor = r.get("cursor")
                    if not cursor or not tt:
                        break
                if tr:
                    break
            fh.write(json.dumps(dict(t=m["t"], trades=tr)) + "\n")
            if (i + 1) % 200 == 0:
                fh.flush()
                log(f"sample trades {i + 1}/{len(R)}")


def tstat(v):
    n = len(v)
    if n < 2:
        return None
    mu = sum(v) / n
    sd = math.sqrt(sum((x - mu) ** 2 for x in v) / (n - 1))
    return round(mu / sd * math.sqrt(n), 2) if sd else None


def run():
    day = defaultdict(float)
    agg = lambda: dict(markets=0, contracts=0.0, premium=0.0, payout=0.0, yes=0, price_sum=0.0)
    band, legs, cat, ser = defaultdict(agg), defaultdict(agg), defaultdict(agg), defaultdict(agg)
    tot = agg()
    for m in rows():
        if m["p"] is None:
            continue
        c = ts(m["c"])
        if not START <= c < END:
            continue
        prem, pay = m["v"] * m["p"], m["v"] * (m["r"] == "yes")
        day[int(c // DAY)] += prem - pay
        b = next(f"{int(lo * 100)}-{int(min(hi, 1) * 100)}c" for lo, hi in BANDS if lo <= m["p"] < hi)
        nl = str(m["n"]) if m["n"] < 10 else "10+"
        cs = "+".join(sorted({x[:8] for x in m["ls"]})) if len(m["ls"]) <= 2 else "mixed"
        for g in (tot, band[b], legs[nl], cat[cs], ser[m["s"]]):
            g["markets"] += 1
            g["contracts"] += m["v"]
            g["premium"] += prem
            g["payout"] += pay
            g["yes"] += m["r"] == "yes"
            g["price_sum"] += m["p"]
    fin = lambda g: dict(markets=g["markets"], contracts=round(g["contracts"]), premium=round(g["premium"], 2), payout=round(g["payout"], 2),
                         sellers_pnl=round(g["premium"] - g["payout"], 2),
                         margin=round((g["premium"] - g["payout"]) / g["premium"], 4) if g["premium"] else None,
                         yes_rate=round(g["yes"] / g["markets"], 4) if g["markets"] else None,
                         mean_price=round(g["price_sum"] / g["markets"], 4) if g["markets"] else None)
    keys = sorted(day)
    v = [day[k] for k in keys]
    h = len(v) // 2
    res = dict(dates=len(v), mean_per_date=round(sum(v) / len(v), 2) if v else None, t_dates=tstat(v),
               half1=round(sum(v[:h]), 2), half2=round(sum(v[h:]), 2), positive_dates=sum(x > 0 for x in v))
    res["PASS"] = bool(v) and res["mean_per_date"] > 0 and (res["t_dates"] or 0) >= 2 and res["half1"] > 0 and res["half2"] > 0
    chk = {}
    sp = DATA / "sample_trades.jsonl.gz"
    if sp.exists():
        want = set()
        for line in gzip.open(sp, "rt"):
            try:
                want.add(json.loads(line)["t"])
            except ValueError:
                continue
        M = {m["t"]: m for m in rows() if m["t"] in want}
        ex = ap = 0.0
        n = 0
        for line in gzip.open(sp, "rt"):
            try:
                x = json.loads(line)
            except ValueError:
                continue
            m = M.get(x["t"])
            if not m or not x["trades"]:
                continue
            y = 1.0 if m["r"] == "yes" else 0.0
            ex += sum((q or 0) * ((p or 0) - y) for q, p, _ in x["trades"])
            ap += m["v"] * (m["p"] - y)
            n += 1
        chk = dict(markets=n, sellers_pnl_exact=round(ex, 2), sellers_pnl_last_price=round(ap, 2))
    rep = dict(declared="kbot/mve_study.py docstring", total=fin(tot), test=res, sample_check=chk,
               by_price_band={k: fin(g) for k, g in sorted(band.items())}, by_legs={k: fin(g) for k, g in sorted(legs.items())},
               by_series={k: fin(g) for k, g in sorted(ser.items(), key=lambda kv: -kv[1]["premium"])},
               by_leg_category={k: fin(g) for k, g in sorted(cat.items(), key=lambda kv: -kv[1]["premium"])[:25]},
               by_date={datetime.fromtimestamp(k * DAY, timezone.utc).date().isoformat(): round(day[k], 2) for k in keys})
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(rep, indent=1))
    print(json.dumps({k: rep[k] for k in ("total", "test", "sample_check", "by_price_band", "by_legs")}, indent=1))


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["list", "trades", "run"])
    ap.add_argument("--part", default="0/1")
    a = ap.parse_args(argv)
    k, n = map(int, a.part.split("/"))
    {"list": lambda: lst(k, n), "trades": trades, "run": run}[a.cmd]()


if __name__ == "__main__":
    main()
