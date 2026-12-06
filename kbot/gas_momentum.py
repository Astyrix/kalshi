"""Daily AAA gas-price markets: does the trend in retail gas prices beat Kalshi's price?

Declared 2026-12-06, before any price or candle of these markets was downloaded
or looked at. Only the series list, the event dates per series and the fields
of a handful of markets were seen (to learn the market structure).

Why it might work: AAA's state and national averages move slowly and in
trends (station prices follow wholesale with a lag), so tomorrow's change is
partly predictable from today's. Kalshi lists a daily ladder per state and for
the US ("above $X on <date>", KXAAAGASD and KXAAAGASD<ST>, Aug 24 - Nov 14
2026 for states) and, since Nov 11, daily change buckets per state ("small
increase: +0.5 to +1.5 cents", KXAAAGASCD<ST>). If the market prices
tomorrow as "today plus noise", strikes between today's value and the trend
forecast are mispriced.

Data (all from Kalshi):
* x[s][d], the AAA average for series s on date d: the expiration_value of
  ladder event d; for change buckets, the previous day's value written into
  the bucket subtitles ("$3.0441 to below $3.0541" for +0.5 to +1.5 cents
  means x[d-1] = 3.0391).
* Quotes: the hourly candle closing at 22:00 UTC the day before the event
  date (5 pm New York; the markets open at 13:00 UTC that day and the ladders
  close at 04:59 UTC). Latest candle with both a bid and an ask in the 6 hours
  up to 22:00 UTC.

Model, fitted on formation dates only (event dates up to Oct 15 2026):
* Daily change in cents, D[d] = 100 (x[d] - x[d-1]). Pooled over series,
  D[d] = phi * D[d-1] + e (least squares, no intercept).
* Scale per series: mean |e| in formation (a series with fewer than 10
  formation residuals uses the median scale of the others). Standardized
  residuals z = e / scale, pooled, form the error distribution (empirical,
  not normal, because Midwest price cycles jump).
* Forecast for event date d: x[d-1] + (phi * D[d-1] + scale * z) / 100, so
  P(YES) is the share of the pooled z for which the market's YES condition
  holds (ladders: above the floor strike, or the strike type's condition;
  change buckets: change inside the bounds read from the market's rules).

Trade: at the quote, buy YES at the ask + 1c (at most 99c) if
P(YES) - cost - fee >= 5c, or NO at 1 - bid + 1c if P(NO) - cost - fee >= 5c
(the better one if both; a side with no offer, ask of $1 or bid of 0, is not
bought); one trade per market, hold to settlement, payoff
from the market's own result, Kalshi taker fee on 100 contracts.

Markets and dates (holdout only; nothing from formation is traded):
* T1 ladders: KXAAAGASD (US) and every KXAAAGASD<ST>, event dates Oct 16 -
  Dec 6 2026, strikes within 2 cents of x[d-1] (known at the quote).
* T2 change buckets: every KXAAAGASCD<ST>, event dates up to Dec 6 2026.

Pass, per test: mean profit per event > 0 with t >= 2 clustered by event,
t >= 2 clustered by event date (gas moves together across states), both
halves of the holdout positive; Holm over T1 and T2.

Reported, not tested: the same with phi = 0 (today's value plus noise, to see
whether any edge is the trend or just the error distribution); no slippage;
per series; and for change buckets the winning bucket's ask at 08, 12 and
16 UTC on the event date (whether the result is visible before the market
closes, as with weather locks).

Data notes recorded after listing, before any candle was downloaded (Dec 6):
* The fit gave phi = 0.575 on 1,271 formation pairs over 51 series.
* Change buckets dated Nov 11-18 have no dollar values in their subtitles
  ("Up at least 0.5c but less than 1.5c/gal"), so x is unknown for those days
  and those events, and the day after, are skipped. State ladders end Nov
  10-14, so ladder values and subtitle values never cover the same day and
  the planned cross-check has nothing to compare; instead, the change the
  subtitle values imply is checked against which bucket settled YES: 743 of
  743 agree.
* Holdout candidates: 12,001 ladder markets (1,497 events) and 3,965 change
  buckets (793 events).

Result (Dec 6): both FAIL. T1 -7.2c a contract (t -23.6 by event, -6.9 by
date), T2 -11.7c (t -12.6, -6.2); phi = 0 is no better. The holdout months
fell steadily while the formation errors were skewed up by price-cycle jumps,
and the market's own prices are well calibrated. Change buckets close within
minutes of AAA's update (median 08:33 UTC), so there is no locked window.

T3, declared Dec 6 after T1/T2 and before any formation-period candle was
downloaded. In the T1/T2 holdout, the side priced 95-99c made +0.6c a contract
on ladders (t 2.7) and +1.1c on change buckets (t 4.9) at the ask, while
favorites at 60-95c lost to the spread. That was found by looking, so it is
tested on data not yet seen: ladder markets (KXAAAGASD and KXAAAGASD<ST>)
with event dates up to Oct 15 2026 (the formation period, whose prices were
never downloaded), strikes within 2 cents of x[d-1], the same 22:00 UTC quote.
Buy the side whose mid is 95-99c (YES if the mid is at least 50c, else NO,
with the favorite's mid in [0.95, 0.99]) at its ask, no slippage, skipping a
side with no offer; taker fee on 100 contracts; hold to settlement. Pass:
mean per event > 0, t >= 2 by event and by date, both halves positive.

  python -m kbot.gas_momentum list
  python -m kbot.gas_momentum fit
  python -m kbot.gas_momentum fetch --part 0/2
  python -m kbot.gas_momentum run
  python -m kbot.gas_momentum fetch --set form --part 0/2
  python -m kbot.gas_momentum fav
"""
from __future__ import annotations

import argparse
import gzip
import json
import math
import re
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

from .kalshi_nothing import Quick, log, stats, ts
from .strategy import taker_fee
from .weather_data import f

DATA = Path("data/gas_momentum")
REPORT = Path("reports/gas_momentum.json")
FIT = Path("reports/gas_momentum_fit.json")
DAY = 86400
FORM_END = datetime(2026, 10, 15, tzinfo=timezone.utc).timestamp()
HOLD_END = datetime(2026, 12, 6, tzinfo=timezone.utc).timestamp()
EDGE, SLIP, NEAR = 0.05, 0.01, 0.02
LADDER = re.compile(r"^KXAAAGASD([A-Z]{2})?$")
CHANGE = re.compile(r"^KXAAAGASCD[A-Z]{2}$")
MON = {m: i + 1 for i, m in enumerate(["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"])}
EV = re.compile(r"-(\d\d)([A-Z]{3})(\d\d)$")
BOUND = re.compile(r"(greater|less) than (or equal to )?(-?\d+(?:\.\d+)?)", re.I)
MONEY = re.compile(r"\$(\d+\.\d+)")


def edate(event):
    m = EV.search(event or "")
    if not m or m.group(2) not in MON:
        return None
    return datetime(2000 + int(m.group(1)), MON[m.group(2)], int(m.group(3)), tzinfo=timezone.utc).timestamp()


def kind(s):
    return "ladder" if LADDER.match(s) else "change" if CHANGE.match(s) else None


def state(s):
    return s.replace("KXAAAGASCD", "").replace("KXAAAGASD", "") or "US"


def lst():
    DATA.mkdir(parents=True, exist_ok=True)
    cl = Quick(0.15)
    ss = sorted(s["ticker"] for s in (cl.get("series", {}) or {}).get("series") or [] if kind(s["ticker"]))
    log(f"{len(ss)} series")
    n = 0
    with gzip.open(DATA / "markets.jsonl.gz", "wt") as fh:
        for i, t in enumerate(ss):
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
                        if m["ticker"] in seen:
                            continue
                        seen.add(m["ticker"])
                        fh.write(json.dumps(dict(ticker=m["ticker"], event=m["event_ticker"], series=t, open_time=m.get("open_time"),
                                                 close_time=m.get("close_time"), result=m.get("result"), strike_type=m.get("strike_type"),
                                                 floor=m.get("floor_strike"), cap=m.get("cap_strike"), value=m.get("expiration_value"),
                                                 sub=m.get("yes_sub_title"), subtitle=m.get("subtitle"), rules=m.get("rules_primary"))) + "\n")
                        n += 1
                    cursor = d.get("cursor")
                    if not cursor or not ms:
                        break
            if i % 10 == 0:
                log(f"series {i + 1}/{len(ss)}: {n} markets")
    log(f"list done: {n} markets")


def markets():
    out = []
    try:
        for line in gzip.open(DATA / "markets.jsonl.gz", "rt"):
            try:
                m = json.loads(line)
            except ValueError:
                continue
            m["E"] = edate(m["event"])
            m["kind"] = kind(m["series"])
            m["state"] = state(m["series"])
            if m["E"] and m["kind"] and m.get("result") in ("yes", "no"):
                out.append(m)
    except (EOFError, OSError):
        pass
    return out


def bounds(rules):
    """Change bucket in cents from the rules text: (lo, hi), either may be None."""
    lo = hi = None
    for w, _, v in BOUND.findall(rules or ""):
        if w.lower() == "greater":
            lo = float(v)
        else:
            hi = float(v)
    return lo, hi


def anchor(m):
    """x[d-1] from a change bucket: its first dollar bound minus its lower cent bound (or upper, for the bottom bucket)."""
    lo, hi = bounds(m.get("rules"))
    xs = [float(v) for v in MONEY.findall(m.get("subtitle") or "")]
    if not xs:
        return None
    if lo is not None:
        return round(xs[0] - lo / 100, 4)
    if hi is not None:
        return round(xs[-1] - hi / 100, 4)
    return None


def values(M):
    """x[state][date] from ladder settlements, then change-bucket anchors where no ladder value exists."""
    X = defaultdict(dict)
    for m in M:
        if m["kind"] == "ladder" and f(m.get("value")) is not None:
            X[m["state"]][m["E"]] = f(m["value"])
    anc = defaultdict(lambda: defaultdict(list))
    for m in M:
        if m["kind"] == "change":
            a = anchor(m)
            if a is not None:
                anc[m["state"]][m["E"] - DAY].append(a)
    check = []
    for s, d in anc.items():
        for day, v in d.items():
            a = sorted(v)[len(v) // 2]
            if day in X[s]:
                check.append(abs(X[s][day] - a))
            else:
                X[s][day] = a
    return X, check


def changes(X, s):
    return {d: 100 * (x - X[s][d - DAY]) for d, x in X[s].items() if d - DAY in X[s]}


def fit():
    M = markets()
    X, check = values(M)
    pairs = []
    for s in X:
        D = changes(X, s)
        for d, v in D.items():
            if d <= FORM_END and d - DAY in D:
                pairs.append((s, D[d - DAY], v))
    sxx = sum(a * a for _, a, _ in pairs)
    phi = sum(a * b for _, a, b in pairs) / sxx if sxx else 0.0
    res = defaultdict(list)
    for s, a, b in pairs:
        res[s].append(b - phi * a)
    sc = {s: sum(abs(e) for e in v) / len(v) for s, v in res.items() if len(v) >= 10 and sum(abs(e) for e in v) > 0}
    med = sorted(sc.values())[len(sc) // 2] if sc else 1.0
    scale = {s: sc.get(s, med) for s in X}
    z = sorted(e / scale[s] for s, v in res.items() for e in v)
    out = dict(phi=round(phi, 4), pairs=len(pairs), series=len(X), scale=scale, median_scale=med, z=z,
               anchor_check=dict(n=len(check), max_abs=max(check) if check else None,
                                 within_0_1c=sum(c <= 0.001 for c in check)))
    FIT.parent.mkdir(parents=True, exist_ok=True)
    FIT.write_text(json.dumps(out))
    print(json.dumps({k: v for k, v in out.items() if k not in ("z", "scale")}, indent=1))


def candidates(M, X, form=False):
    out = []
    for m in M:
        d = m["E"]
        if form:
            if d > FORM_END or m["kind"] != "ladder":
                continue
        elif d > HOLD_END or d <= FORM_END:
            continue
        x1 = X[m["state"]].get(d - DAY)
        x2 = X[m["state"]].get(d - 2 * DAY)
        if x1 is None or x2 is None:
            continue
        if m["kind"] == "ladder":
            k = m.get("floor") if m.get("floor") is not None else m.get("cap")
            if k is None or abs(k - x1) > NEAR + 1e-9:
                continue
        elif bounds(m.get("rules")) == (None, None):
            continue
        out.append(dict(m, x1=x1, x2=x2))
    return out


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


def fetch(part=0, parts=1, form=False):
    M = markets()
    X, _ = values(M)
    allm = sorted(candidates(M, X, form), key=lambda m: m["ticker"])
    done = set(read_candles())
    todo = [m for m in allm[part::parts] if m["ticker"] not in done]
    log(f"{len(allm)} candidate markets; part {part}/{parts}: {len(todo)} to fetch")
    cl = Quick(0.2)
    g = lambda o: f((o or {}).get("close_dollars", (o or {}).get("close")))
    with gzip.open(DATA / f"candles_{int(time.time())}_{part}.jsonl.gz", "wt") as fh:
        for i, m in enumerate(todo):
            a, b = int(m["E"] - DAY + 12 * 3600), int(m["E"] + 20 * 3600)
            rows = []
            for path in (f"historical/markets/{m['ticker']}/candlesticks", f"series/{m['series']}/markets/{m['ticker']}/candlesticks"):
                d = cl.get(path, {"start_ts": a, "end_ts": b, "period_interval": 60}) or {}
                rows = [[int(c["end_period_ts"]), g(c.get("yes_bid")), g(c.get("yes_ask"))] for c in d.get("candlesticks") or []]
                if rows:
                    break
            fh.write(json.dumps(dict(ticker=m["ticker"], candles=rows)) + "\n")
            if (i + 1) % 500 == 0:
                fh.flush()
                log(f"part {part}: candles {i + 1}/{len(todo)}")
    log(f"fetch part {part} done")


def p_yes(m, fitd, phi):
    s = fitd["scale"].get(m["state"], fitd["median_scale"])
    mu = phi * 100 * (m["x1"] - m["x2"])
    Z = fitd["z"]
    if m["kind"] == "ladder":
        st, fl, cp = m.get("strike_type"), m.get("floor"), m.get("cap")
        def ok(c):
            x = m["x1"] + c / 100
            if st == "greater":
                return x > fl
            if st == "less":
                return x < cp
            return (fl is None or x >= fl) and (cp is None or x <= cp)
    else:
        lo, hi = bounds(m.get("rules"))
        ok = lambda c: (lo is None or c >= lo) and (hi is None or c < hi)
    return sum(ok(mu + s * z) for z in Z) / len(Z)


def quote(C, m, at):
    q = [(t, b, a) for t, b, a in C.get(m["ticker"]) or [] if at - 6 * 3600 < t <= at and b is not None and a is not None and a > b]
    return max(q) if q else None


def entries(U, C, fitd, phi, slip=SLIP):
    out = []
    for m in U:
        at = m["E"] - 2 * 3600
        if ts(m["open_time"]) >= at:
            continue
        q = quote(C, m, at)
        if not q:
            continue
        _, b, a = q
        p = p_yes(m, fitd, phi)
        cy = min(0.99, a + slip)
        cn = min(0.99, 1 - b + slip)
        ey = p - cy - taker_fee(cy, 100) if a <= 0.99 else -1.0   # no YES offer
        en = (1 - p) - cn - taker_fee(cn, 100) if b >= 0.01 else -1.0   # no YES bid = no NO offer
        if max(ey, en) < EDGE:
            continue
        side, buy = ("yes", cy) if ey >= en else ("no", cn)
        out.append(dict(ticker=m["ticker"], event=m["event"], d=at, p=(a + b) / 2, buy=buy, fee=taker_fee(buy, 100),
                        no=1.0 if m["result"] == side else 0.0, days=1.0, category=m["series"], side=side, model=p))
    return out


def by_date(E):
    v = defaultdict(float)
    for e in E:
        v[e["d"]] += e["no"] - e["buy"] - e["fee"]
    x = list(v.values())
    if len(x) < 2:
        return dict(dates=len(x), t_dates=None)
    mu = sum(x) / len(x)
    sd = math.sqrt(sum((y - mu) ** 2 for y in x) / (len(x) - 1))
    return dict(dates=len(x), mean_per_date=round(mu, 4), t_dates=round(mu / sd * math.sqrt(len(x)), 2) if sd else None)


def locks(U, C):
    out = defaultdict(list)
    for m in U:
        if m["kind"] != "change" or m["result"] != "yes":
            continue
        for h in (8, 12, 16):
            q = quote(C, m, m["E"] + h * 3600)
            if q and q[0] > m["E"] + (h - 1) * 3600:
                out[f"{h:02d}utc"].append(q[2])
    return {k: dict(n=len(v), ask_le_95=sum(a <= 0.95 for a in v), ask_le_90=sum(a <= 0.90 for a in v),
                    median_ask=sorted(v)[len(v) // 2] if v else None) for k, v in out.items()}


def run():
    M = markets()
    X, check = values(M)
    fitd = json.loads(FIT.read_text())
    C = read_candles()
    U = candidates(M, X)
    G = {"ladder": [m for m in U if m["kind"] == "ladder"], "change": [m for m in U if m["kind"] == "change"]}
    T, R = {}, {}
    for name, g in (("T1_ladders", "ladder"), ("T2_change", "change")):
        E = entries(G[g], C, fitd, fitd["phi"])
        T[name] = dict(stats(E), **by_date(E), yes_side=sum(e["side"] == "yes" for e in E))
        R[f"{name}_phi0"] = dict(stats(entries(G[g], C, fitd, 0.0)))
        R[f"{name}_noslip"] = dict(stats(entries(G[g], C, fitd, fitd["phi"], 0.0)))
    rule = lambda r: bool(r.get("trades")) and r["mean_per_event"] > 0 and (r["t_events"] or 0) >= 2 and (r.get("t_dates") or 0) >= 2 \
        and r["half1"] > 0 and r["half2"] > 0
    pv = lambda r: 0.5 * math.erfc(min(r.get("t_events") or 0, r.get("t_dates") or 0) / math.sqrt(2)) if r.get("trades") else 1.0
    ps = sorted(((k, pv(r)) for k, r in T.items()), key=lambda x: x[1])
    holm, alive = {}, True
    for k, (name, p) in enumerate(ps):
        alive = alive and p <= 0.05 / (len(ps) - k)
        holm[name] = alive
    rep = dict(declared="kbot/gas_momentum.py docstring", phi=fitd["phi"], formation_pairs=fitd["pairs"],
               candidates={g: len(v) for g, v in G.items()}, with_quote={g: sum(1 for m in v if quote(C, m, m["E"] - 2 * 3600)) for g, v in G.items()},
               tests={k: dict(r, PASS=rule(r) and holm[k]) for k, r in T.items()}, one_sided_p=dict(ps), holm=holm,
               reported=R, change_bucket_locks=locks(U, C), anchor_check=fitd.get("anchor_check"))
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(rep, indent=1, default=str))
    print(json.dumps(rep, indent=1, default=str)[:7000])


def fav_entries(U, C):
    out = []
    for m in U:
        at = m["E"] - 2 * 3600
        if ts(m["open_time"]) >= at:
            continue
        q = quote(C, m, at)
        if not q:
            continue
        _, b, a = q
        mid = (a + b) / 2
        side = "yes" if mid >= 0.5 else "no"
        if not 0.95 <= max(mid, 1 - mid) <= 0.99:
            continue
        if (side == "yes" and a > 0.99) or (side == "no" and b < 0.01):
            continue
        buy = a if side == "yes" else 1 - b
        out.append(dict(ticker=m["ticker"], event=m["event"], d=at, p=mid, buy=buy, fee=taker_fee(buy, 100),
                        no=1.0 if m["result"] == side else 0.0, days=1.0, category=m["series"], side=side))
    return out


def fav():
    M = markets()
    X, _ = values(M)
    C = read_candles()
    U = candidates(M, X, form=True)
    E = fav_entries(U, C)
    r = dict(stats(E), **by_date(E))
    r["PASS"] = bool(r.get("trades")) and r["mean_per_event"] > 0 and (r["t_events"] or 0) >= 2 and (r.get("t_dates") or 0) >= 2 \
        and r["half1"] > 0 and r["half2"] > 0
    rep = dict(declared="kbot/gas_momentum.py docstring, T3", candidates=len(U),
               with_quote=sum(1 for m in U if quote(C, m, m["E"] - 2 * 3600)), T3_favorite_95_99=r,
               losses=sum(e["no"] == 0 for e in E), yes_side=sum(e["side"] == "yes" for e in E))
    out = REPORT.with_name("gas_momentum_fav.json")
    out.write_text(json.dumps(rep, indent=1, default=str))
    print(json.dumps(rep, indent=1, default=str)[:4000])


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["list", "fit", "fetch", "run", "fav"])
    ap.add_argument("--part", default="0/1")
    ap.add_argument("--set", default="hold", choices=["hold", "form"])
    a = ap.parse_args(argv)
    k, n = map(int, a.part.split("/"))
    {"list": lst, "fit": fit, "fetch": lambda: fetch(k, n, a.set == "form"), "run": run, "fav": fav}[a.cmd]()


if __name__ == "__main__":
    main()
