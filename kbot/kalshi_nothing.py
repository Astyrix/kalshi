""""Nothing ever happens" on Kalshi: NO on "Before <date>" deadline markets.

Declared 2026-12-05, before any of this data was downloaded or looked at
(only the size of Kalshi's series list and its frequency labels were read).
It is the Kalshi twin of kbot/poly_nothing.py, declared before that test's
result was seen, so the two are independent tests of one idea: deadline
questions ("Will X happen before Jul 1?") are priced too high on YES.

Universe (blind to prices and outcomes):
* every series in Kalshi's series list with frequency one_off, custom, annual
  or quarterly (all categories);
* every market of those series listed by historical/markets (settled before
  Kalshi's Oct 6 2026 archive cutoff) or by markets?status=settled (after),
  deduplicated by ticker, result yes or no, no multivariate combos;
* yes_sub_title starts with "Before" and names a date DEADLINE can parse
  ("Before Jan 1, 2027", "Before July 2028" = Jul 1, "Before 2027" = Jan 1);
  unparsed ones are counted and left out;
* deadline from 2024-08-01 to 2026-11-15 (all should be settled by now).

Entry (calendar-based, so it cannot depend on when a market resolves): on the
1st of each month 00:00 UTC from 2024-08-01 to 2026-11-01, every market of the
universe that is open (open_time at least 2 days earlier, close_time later,
deadline at least 7 days later) and has a daily candle ending in the 48 hours
before with a YES bid and ask no more than 10c apart: p = their midpoint. A
market is traded once, at its first snapshot with p in the band. Buy NO at
the NO ask (1 - YES bid) plus Kalshi's taker fee (0.07 x price x (1 - price),
rounded up per 100 contracts), hold to settlement (1 if NO).

Primary test, once: band 5c <= p <= 40c, 1 contract a trade, profit summed per
event (deadlines of one question move together). PASS if the mean per event
is above 0, t over events >= 2, and both halves (trades before and from the
median entry date) are positive in total.

Second declared test (added 2026-12-05 20:05 UTC, after the Polymarket twin's
run and before any Kalshi candle was fetched or any Kalshi price looked at):
the Polymarket run's far tail, YES 2-5c, made money outside its declared test
(288 trades, 1 came true, +1.9c, t 5.4). On Kalshi the 2-5c band (2c <= p <
5c, same entry, same NO ask plus fee) is the confirmation test of that lead.
PASS2 under the same rule as the primary. The two tests are judged with
Holm at 5% (one-sided p from t over events, normal); the verdicts below
report both raw rules and Holm.

Reported, not part of the verdict: band 40-60c, t over entry months,
by year, return per year of capital held, how many listed markets were not
settled.

  python -m kbot.kalshi_nothing list --part 0/2   # and 1/2
  python -m kbot.kalshi_nothing fetch
  python -m kbot.kalshi_nothing run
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

from .all_mass import Slow
from .strategy import taker_fee
from .weather_data import f

DATA = Path("data/kalshi_nothing")
REPORT = Path("reports/kalshi_nothing.json")
FREQ = {"one_off", "custom", "annual", "quarterly"}
DL_MIN, DL_MAX = "2024-08-01", "2026-11-15"
BAND = (0.05, 0.40)
MON = {m: i + 1 for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"])}
DEADLINE = re.compile(r"^\s*before\s+(?:(?P<mon>[a-z]{3})[a-z]*\.?\s+(?:(?P<day>\d{1,2})(?:st|nd|rd|th)?,?\s+)?)?(?P<year>20\d\d)\b", re.I)


def log(s):
    print(f"{datetime.now(timezone.utc).isoformat(timespec='seconds')} {s}", flush=True)


def ts(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp() if s else None


def deadline(sub):
    m = DEADLINE.match(sub or "")
    if not m:
        return None
    mon = MON.get((m.group("mon") or "jan").lower()[:3])
    if not mon:
        return None
    try:
        return datetime(int(m.group("year")), mon, int(m.group("day") or 1), tzinfo=timezone.utc).timestamp()
    except ValueError:
        return None


class Quick(Slow):
    """Slow, but a 429 waits 1-4 s instead of up to 30 (the reset header is not seconds), and 4xx is not retried."""

    def get(self, path, params):
        for a in range(30):
            w = self.gap - (time.monotonic() - self.last)
            if w > 0:
                time.sleep(w)
            self.last = time.monotonic()
            try:
                r = self.s.get(f"https://api.elections.kalshi.com/trade-api/v2/{path}", params=params, timeout=60)
            except Exception:
                time.sleep(min(60, 2 * 2 ** a))
                continue
            if r.status_code == 429 or r.status_code >= 500:
                time.sleep(1 + min(3, a))
                continue
            if r.status_code != 200:
                return None
            return r.json()
        return None


def lst(part=0, parts=1):
    DATA.mkdir(parents=True, exist_ok=True)
    cl = Quick(0.15)
    ss = sorted((s for s in (cl.get("series", {}) or {}).get("series") or [] if s.get("frequency") in FREQ), key=lambda s: s["ticker"])
    ss = ss[part::parts]
    done = set()
    sf = DATA / f"series_done_{part}.json"
    if sf.exists():
        done = set(json.loads(sf.read_text()))
    log(f"{len(ss)} series, {len(done)} done")
    n = dict(rows=0, unsettled=0)
    with gzip.open(DATA / f"markets_{part}_{int(time.time())}.jsonl.gz", "wt") as fh:      # a new file per run: a killed run leaves a truncated gzip
        for i, s in enumerate(ss):
            t = s["ticker"]
            if t in done:
                continue
            seen = set()
            for path, extra in (("historical/markets", {}), ("markets", {"status": "settled"})):
                cursor = None
                for _ in range(50):
                    p = {"series_ticker": t, "limit": 1000} | extra
                    if cursor:
                        p["cursor"] = cursor
                    d = cl.get(path, p) or {}
                    ms = d.get("markets") or []
                    for m in ms:
                        sub = m.get("yes_sub_title") or ""
                        if m["ticker"] in seen or m["event_ticker"].startswith("KXMVE") or not sub.lower().startswith("before"):
                            continue
                        seen.add(m["ticker"])
                        fh.write(json.dumps(dict(ticker=m["ticker"], event=m["event_ticker"], series=t, sub=sub,
                                                 category=s.get("category"), open_time=m.get("open_time"),
                                                 close_time=m.get("close_time"), result=m.get("result"),
                                                 status=m.get("status"))) + "\n")
                        n["rows"] += 1
                    cursor = d.get("cursor")
                    if not cursor or not ms:
                        break
            done.add(t)
            if i % 100 == 0:
                fh.flush()
                sf.write_text(json.dumps(sorted(done)))
                log(f"series {i + 1}/{len(ss)}: {n}")
    sf.write_text(json.dumps(sorted(done)))
    log(f"list done {n}")


def universe():
    lo, hi = ts(DL_MIN + "T00:00:00Z"), ts(DL_MAX + "T00:00:00Z")
    out, seen, cnt = [], set(), defaultdict(int)
    def lines():
        for fp in sorted(DATA.glob("markets_*.jsonl.gz")):
            try:
                for l in gzip.open(fp, "rt"):
                    yield l
            except (EOFError, OSError):         # a run stopped at the time limit: keep what was flushed
                pass
    for line in lines():
        try:
            m = json.loads(line)
        except ValueError:
            continue
        if m["ticker"] in seen:
            continue
        seen.add(m["ticker"])
        dl = deadline(m["sub"])
        if dl is None:
            cnt["unparsed"] += 1
            continue
        if not lo <= dl < hi:
            continue
        if m.get("result") not in ("yes", "no"):
            cnt["in_window_not_settled"] += 1
            continue
        m["deadline"] = dl
        out.append(m)
    return out, dict(cnt)


def snaps():
    out, y, mo = [], 2024, 8
    while (y, mo) <= (2026, 11):
        out.append(datetime(y, mo, 1, tzinfo=timezone.utc).timestamp())
        y, mo = (y + 1, 1) if mo == 12 else (y, mo + 1)
    return out


def want(m, S):
    o, c = ts(m["open_time"]), ts(m["close_time"])
    return [d for d in S if o + 2 * 86400 <= d < c and m["deadline"] - d >= 7 * 86400]


def fetch():
    U, cnt = universe()
    S = snaps()
    p = DATA / "candles.jsonl.gz"
    done = set()
    if p.exists():
        for line in gzip.open(p, "rt"):
            done.add(json.loads(line)["ticker"])
    todo = [m for m in U if m["ticker"] not in done and want(m, S)]
    log(f"{len(U)} markets in the universe {cnt}; {len(todo)} to fetch")
    cl = Quick(0.2)
    g = lambda o: f((o or {}).get("close_dollars", (o or {}).get("close")))
    with gzip.open(p, "at") as fh:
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
                                category=m.get("category")))
                break
    return out


def stats(E):
    if not E:
        return {"trades": 0}
    pnl = [e["no"] - e["buy"] - e["fee"] for e in E]
    ev = defaultdict(float)
    for e, x in zip(E, pnl):
        ev[e["event"]] += x
    v = list(ev.values())
    n, mu = len(v), sum(v) / len(v)
    sd = math.sqrt(sum((x - mu) ** 2 for x in v) / (n - 1)) if n > 1 else 0
    med = sorted(e["d"] for e in E)[len(E) // 2]
    h1 = sum(x for e, x in zip(E, pnl) if e["d"] < med)
    h2 = sum(x for e, x in zip(E, pnl) if e["d"] >= med)
    mo, yr, cat = defaultdict(float), defaultdict(lambda: [0, 0.0]), defaultdict(lambda: [0, 0.0])
    for e, x in zip(E, pnl):
        dt = datetime.fromtimestamp(e["d"], timezone.utc)
        mo[dt.strftime("%Y-%m")] += x
        yr[dt.year][0] += 1
        yr[dt.year][1] += x
        cat[e["category"]][0] += 1
        cat[e["category"]][1] += x
    mv = list(mo.values())
    mmu = sum(mv) / len(mv)
    msd = math.sqrt(sum((x - mmu) ** 2 for x in mv) / (len(mv) - 1)) if len(mv) > 1 else 0
    capdays = sum((e["buy"] + e["fee"]) * e["days"] for e in E)
    return dict(trades=len(E), events=n, yes_rate=round(sum(e["no"] == 0 for e in E) / len(E), 4),
                mean_yes_mid=round(sum(e["p"] for e in E) / len(E), 4), pnl_per_contract=round(sum(pnl) / len(E), 4),
                total=round(sum(pnl), 2), mean_per_event=round(mu, 4), t_events=round(mu / sd * math.sqrt(n), 2) if sd else None,
                half1=round(h1, 2), half2=round(h2, 2),
                median_entry=datetime.fromtimestamp(med, timezone.utc).date().isoformat(),
                t_months=round(mmu / msd * math.sqrt(len(mv)), 2) if msd else None, months=len(mv),
                return_per_year_of_capital=round(sum(pnl) / (capdays / 365), 4) if capdays else None,
                median_days_held=round(sorted(e["days"] for e in E)[len(E) // 2], 1),
                by_year={y: dict(trades=a, total=round(b, 2)) for y, (a, b) in sorted(yr.items())},
                by_category={c: dict(trades=a, total=round(b, 2)) for c, (a, b) in sorted(cat.items(), key=lambda kv: -kv[1][0])})


def run():
    U, cnt = universe()
    C = {}
    for line in gzip.open(DATA / "candles.jsonl.gz", "rt"):
        x = json.loads(line)
        C[x["ticker"]] = x["candles"]
    E = entries(U, C, BAND)
    main = stats(E)
    tail = stats(entries(U, C, (0.02, 0.0499)))
    rule = lambda r: bool(r.get("trades")) and r["mean_per_event"] > 0 and (r["t_events"] or 0) >= 2 and r["half1"] > 0 and r["half2"] > 0
    pv = lambda r: 0.5 * math.erfc((r.get("t_events") or 0) / math.sqrt(2)) if r.get("trades") else 1.0
    ps = sorted([("primary", pv(main)), ("tail_2_5c", pv(tail))], key=lambda x: x[1])
    holm, alive = {}, True
    for k, (name, p) in enumerate(ps):
        alive = alive and p <= 0.05 / (len(ps) - k)
        holm[name] = alive
    rep = dict(declared="kbot/kalshi_nothing.py docstring", universe=len(U), counts=cnt,
               with_candles=sum(1 for m in U if C.get(m["ticker"])), primary=main, PASS=rule(main) and holm["primary"],
               tail_2_5c=tail, PASS2=rule(tail) and holm["tail_2_5c"], one_sided_p=dict(ps), holm=holm,
               reported=dict(band_40_60c=stats(entries(U, C, (0.4001, 0.60)))))
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(rep, indent=1, default=str))
    print(json.dumps(rep, indent=1, default=str))


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["list", "fetch", "run"])
    ap.add_argument("--part", default="0/1")
    a = ap.parse_args(argv)
    k, n = map(int, a.part.split("/"))
    if a.cmd == "list":
        lst(k, n)
    else:
        {"fetch": fetch, "run": run}[a.cmd]()


if __name__ == "__main__":
    main()
