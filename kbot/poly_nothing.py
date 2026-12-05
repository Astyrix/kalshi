""""Nothing ever happens": NO on "will X happen by <date>" questions.

Declared 2026-12-05, before any of this data was downloaded or looked at (only
the field names of one Polymarket market record were probed).

The idea comes from traders, not from our data: a well-known Polymarket bot
buys NO on every non-sports market and holds, on the view that dramatic events
are overpriced. Public reports say about 73% of long-running markets resolve
NO, but also that the bot's creator loses money, because the price already
reflects the base rate. This tests the narrower version traders argue for:
NO on deadline questions ("... by June 30?", "... before 2026?") priced as
long shots to moderate (YES 5-40c), held to resolution.

Data: Polymarket's public gamma API (market list, outcome) and CLOB
prices-history (YES token price). No keys, no cost.

Universe (fixed now, blind to prices and outcomes):
* every market listed by gamma with closed=true and endDate from 2024-01-15
  to 2026-11-15 (markets scheduled to end by then; those still open are
  counted and reported, not used);
* outcomes exactly ["Yes", "No"], no sportsMarketType, volumeNum >= $10,000;
* the question is a deadline question: it matches DEADLINE below ("by" or
  "before" followed by a date word: a month, a year, a quarter, "end of", or
  a d/m date);
* group "path": questions with a dollar amount or the words price, reach,
  hit, dip, above, below, ATH (asset price paths: crypto, stocks, oil) are
  kept apart and reported only; the primary group is everything else.

Entry (calendar-based, so it cannot depend on when a market resolves): on
the 1st of each month 00:00 UTC from 2024-02-01 to 2026-11-01, for every market
in the universe that is open then (startDate at least 2 days earlier,
closedTime later, endDate at least 7 days later) and has a YES price point in
the 48 hours before: YES price p = the last such point. A market is traded
once, at its first snapshot with p in the band. Buy NO at 1 - p + c, hold to
resolution, payout = the NO outcome price at resolution (1, 0, or 0.5 if
split).

Primary test, once: band 5c <= p <= 40c, c = 1c (half a typical spread), no
fee (most Polymarket markets charged none), 1 contract a trade. Profit summed
per Polymarket event (markets of one event move together). PASS if the mean
per event is above 0, t over events >= 2, and both halves (trades before and
from the median entry date) are positive in total.

Reported, not part of the verdict: bands 2-5c and 40-60c; c = 2c and 3c;
Kalshi's taker fee (0.07 p (1-p) per contract, rounded per 100) as a guide to
running it on Kalshi; the "path" group; return per year of capital held; t
over entry months; by year.

What a pass would NOT show: that Kalshi prices the same questions the same way
(a separate declared test on Kalshi would follow), or that the edge survives
in 2027.

Fetch note (2026-12-05, before any price or outcome was read): the first
listing paged by 500 but gamma returns at most 100 markets a page, so it stopped
after 100 a month; it was stopped and the listing restarted with paging by the
count returned. Rules unchanged.

  python -m kbot.poly_nothing list
  python -m kbot.poly_nothing fetch
  python -m kbot.poly_nothing run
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

import requests

from .strategy import taker_fee

GAMMA = "https://gamma-api.polymarket.com"
CLOB = "https://clob.polymarket.com"
DATA = Path("data/poly_nothing")
REPORT = Path("reports/poly_nothing.json")
END_MIN, END_MAX = "2024-01-15", "2026-11-15"
MIN_VOL = 10_000
MONTHS = r"jan(uary)?|feb(ruary)?|mar(ch)?|apr(il)?|may|june?|july?|aug(ust)?|sep(t(ember)?)?|oct(ober)?|nov(ember)?|dec(ember)?"
DEADLINE = re.compile(r"\b(by|before)\s+(the\s+)?(end\s+of\b|q[1-4]\b|20\d\d\b|(" + MONTHS + r")\b|\d{1,2}/\d{1,2}\b)", re.I)
PATH = re.compile(r"\$\s?\d|\bprice\b|\breach(es)?\b|\bhits?\b|\bdips?\b|\babove\b|\bbelow\b|\bATH\b|all[- ]time high", re.I)
BAND, COST = (0.05, 0.40), 0.01


def log(s):
    print(f"{datetime.now(timezone.utc).isoformat(timespec='seconds')} {s}", flush=True)


def ts(s):
    if not s:
        return None
    s = s.replace(" ", "T").replace("Z", "+00:00")
    if s.endswith("+00"):
        s += ":00"
    try:
        return datetime.fromisoformat(s).timestamp()
    except ValueError:
        return None


def pget(url, params, tries=5):
    for k in range(tries):
        try:
            r = requests.get(url, params=params, timeout=30)
            if r.status_code == 200:
                return r.json()
            if r.status_code in (429, 500, 502, 503, 504):
                time.sleep(3 * (k + 1))
                continue
            return None
        except requests.RequestException:
            time.sleep(3 * (k + 1))
    return None


def months(a, b):
    y, m = a
    while (y, m) <= b:
        yield y, m
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)


def keep(m):
    return {k: m.get(k) for k in ("id", "question", "endDate", "closedTime", "startDate", "createdAt", "volumeNum",
                                   "clobTokenIds", "outcomes", "outcomePrices", "sportsMarketType", "feesEnabled")} | \
        {"event": ((m.get("events") or [{}])[0] or {}).get("id")}


def listed():
    """Every listed market row from all listing files (a run stopped at the time limit leaves a truncated one)."""
    for fp in sorted(DATA.glob("markets*.jsonl.gz")):
        try:
            for line in gzip.open(fp, "rt"):
                try:
                    yield json.loads(line)
                except ValueError:
                    continue
        except (EOFError, OSError):
            pass


def lst():
    """Every market whose endDate is in the window, one day of end dates at a time (keeps offsets small).
    If an earlier listing was stopped before it finished, start again at the last end day it holds."""
    DATA.mkdir(parents=True, exist_ok=True)
    n = {"closed": 0, "open": 0}
    t0 = datetime.fromisoformat(END_MIN + "T00:00:00+00:00").timestamp()
    t1 = datetime.fromisoformat(END_MAX + "T00:00:00+00:00").timestamp()
    iso = lambda t: datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    out = DATA / "markets.jsonl.gz"
    if out.exists() and not (DATA / "list_counts.json").exists():
        last = max((ts(m.get("endDate")) or t0) for m in listed())
        t0 = t0 + math.floor((last - t0) / 86400) * 86400
        out = DATA / f"markets_r{int(time.time())}.jsonl.gz"
        log(f"resuming the listing at {iso(t0)[:10]}")
    with gzip.open(out, "wt") as fh:
        t = t0
        while t < t1:
            a, b = iso(t), iso(min(t + 86400, t1))
            for closed in ("true", "false"):
                off = 0
                while True:
                    d = pget(f"{GAMMA}/markets", {"closed": closed, "end_date_min": a, "end_date_max": b,
                                                  "limit": 500, "offset": off})
                    if not d:
                        break
                    if off >= 20000:
                        log(f"offset cap at {a[:10]} closed={closed}")
                        break
                    for x in d:
                        e = ts(x.get("endDate"))
                        if e is None or not (t <= e < t + 86400):     # each market once: its own end day
                            continue
                        if closed == "true":
                            fh.write(json.dumps(keep(x)) + "\n")
                        n["closed" if closed == "true" else "open"] += 1
                    off += len(d)              # gamma returns at most 100 a page whatever the limit
                    time.sleep(0.1)
            t += 86400
            if int((t - t0) / 86400) % 30 == 0:
                log(f"listed to {b[:10]}: {n}")
            fh.flush()
    n["closed_unique_all_files"] = len({m["id"] for m in listed()})
    (DATA / "list_counts.json").write_text(json.dumps(n))
    log(f"list done {n}")


def jl(x):
    return json.loads(x) if isinstance(x, str) else (x or [])


def universe():
    out, seen = [], set()
    for m in listed():
        if m["id"] in seen:
            continue
        seen.add(m["id"])
        if jl(m["outcomes"]) != ["Yes", "No"] or m.get("sportsMarketType") or (m.get("volumeNum") or 0) < MIN_VOL:
            continue
        q = m.get("question") or ""
        if not DEADLINE.search(q):
            continue
        if not (ts(m.get("startDate")) and ts(m.get("closedTime")) and ts(m.get("endDate"))) or len(jl(m["clobTokenIds"])) != 2:
            continue
        m["group"] = "path" if PATH.search(q) else "primary"
        out.append(m)
    return out


def snaps():
    return [datetime(y, m, 1, tzinfo=timezone.utc).timestamp() for y, m in months((2024, 2), (2026, 11))]


def fetch():
    U = universe()
    S = snaps()
    done = set(read_prices())
    p = DATA / f"prices_{int(time.time())}.jsonl.gz"          # a new file per run: a run stopped at the time limit leaves a truncated gzip
    log(f"{len(U)} markets in the universe, {len(done)} already fetched")
    with gzip.open(p, "wt") as fh:
        for i, m in enumerate(U):
            if m["id"] in done:
                continue
            s0, c0, e0 = ts(m["startDate"]), ts(m["closedTime"]), ts(m["endDate"])
            want = [d for d in S if s0 + 2 * 86400 <= d < c0 and e0 - d >= 7 * 86400]
            hist = []
            if want:
                a, b = int(want[0] - 3 * 86400), int(want[-1] + 3600)
                for lo in range(a, b, 90 * 86400):          # long ranges in 90-day pieces
                    h = pget(f"{CLOB}/prices-history", {"market": jl(m["clobTokenIds"])[0], "startTs": lo,
                                                        "endTs": min(b, lo + 90 * 86400), "fidelity": 180})
                    hist += [[x["t"], x["p"]] for x in (h or {}).get("history") or []]
                    time.sleep(0.12)
            fh.write(json.dumps({"id": m["id"], "hist": hist}) + "\n")
            if (i + 1) % 200 == 0:
                fh.flush()
                log(f"prices {i + 1}/{len(U)}")
    log("fetch done")


def read_prices():
    H = {}
    for fp in sorted(DATA.glob("prices*.jsonl.gz")):
        try:
            for line in gzip.open(fp, "rt"):
                try:
                    x = json.loads(line)
                except ValueError:
                    continue
                H[x["id"]] = x["hist"]
        except (EOFError, OSError):
            pass
    return H


def entries(U, H, band):
    S = snaps()
    out = []
    for m in U:
        h = sorted(H.get(m["id"]) or [])
        if not h:
            continue
        s0, c0, e0 = ts(m["startDate"]), ts(m["closedTime"]), ts(m["endDate"])
        for d in S:
            if not (s0 + 2 * 86400 <= d < c0 and e0 - d >= 7 * 86400):
                continue
            pts = [p for t, p in h if d - 48 * 3600 <= t <= d]
            if not pts:
                continue
            p = pts[-1]
            if band[0] <= p <= band[1]:
                op = [float(x) for x in jl(m["outcomePrices"])]
                no = op[1] if len(op) == 2 else None
                if no is None:
                    break
                out.append(dict(id=m["id"], event=m.get("event") or m["id"], group=m["group"], d=d, p=p, no=no,
                                days=max(1.0, (c0 - d) / 86400), q=m["question"][:120]))
                break
    return out


def stats(E, cost, fee=False):
    if not E:
        return {"trades": 0}
    pnl = []
    for e in E:
        buy = 1 - e["p"] + cost
        f = taker_fee(min(0.99, buy), 100) if fee else 0.0
        pnl.append(e["no"] - buy - f)
    ev = defaultdict(float)
    for e, x in zip(E, pnl):
        ev[e["event"]] += x
    v = list(ev.values())
    n = len(v)
    mu = sum(v) / n
    sd = math.sqrt(sum((x - mu) ** 2 for x in v) / (n - 1)) if n > 1 else 0
    med = sorted(e["d"] for e in E)[len(E) // 2]
    h1 = sum(x for e, x in zip(E, pnl) if e["d"] < med)
    h2 = sum(x for e, x in zip(E, pnl) if e["d"] >= med)
    mo = defaultdict(float)
    for e, x in zip(E, pnl):
        mo[datetime.fromtimestamp(e["d"], timezone.utc).strftime("%Y-%m")] += x
    mv = list(mo.values())
    mmu = sum(mv) / len(mv)
    msd = math.sqrt(sum((x - mmu) ** 2 for x in mv) / (len(mv) - 1)) if len(mv) > 1 else 0
    yr = defaultdict(lambda: [0, 0.0])
    for e, x in zip(E, pnl):
        y = datetime.fromtimestamp(e["d"], timezone.utc).year
        yr[y][0] += 1
        yr[y][1] += x
    capdays = sum((1 - e["p"] + cost) * e["days"] for e in E)
    return dict(trades=len(E), events=n, yes_rate=round(sum(e["no"] < 0.5 for e in E) / len(E), 4),
                mean_yes_price=round(sum(e["p"] for e in E) / len(E), 4),
                pnl_per_contract=round(sum(pnl) / len(E), 4), total=round(sum(pnl), 2),
                mean_per_event=round(mu, 4), t_events=round(mu / sd * math.sqrt(n), 2) if sd else None,
                half1=round(h1, 2), half2=round(h2, 2), median_entry=datetime.fromtimestamp(med, timezone.utc).date().isoformat(),
                t_months=round(mmu / msd * math.sqrt(len(mv)), 2) if msd else None, months=len(mv),
                return_per_year_of_capital=round(sum(pnl) / (capdays / 365), 4) if capdays else None,
                median_days_held=round(sorted(e["days"] for e in E)[len(E) // 2], 1),
                by_year={y: dict(trades=a, total=round(b, 2)) for y, (a, b) in sorted(yr.items())})


def run():
    U = universe()
    H = read_prices()
    counts = json.loads((DATA / "list_counts.json").read_text())
    prim = [m for m in U if m["group"] == "primary"]
    path = [m for m in U if m["group"] == "path"]
    E = entries(prim, H, BAND)
    main = stats(E, COST)
    verdict = bool(main.get("trades")) and main["mean_per_event"] > 0 and (main["t_events"] or 0) >= 2 \
        and main["half1"] > 0 and main["half2"] > 0
    rep = dict(declared="kbot/poly_nothing.py docstring", listed=counts, universe=dict(primary=len(prim), path=len(path)),
               with_prices=sum(1 for m in U if H.get(m["id"])),
               primary=main, PASS=verdict,
               reported=dict(
                   cost_2c=stats(E, 0.02), cost_3c=stats(E, 0.03), kalshi_fee=stats(E, COST, fee=True),
                   band_2_5c=stats(entries(prim, H, (0.02, 0.0499)), COST),
                   band_40_60c=stats(entries(prim, H, (0.4001, 0.60)), COST),
                   path_group=stats(entries(path, H, BAND), COST)),
               biggest_losses=sorted(({"q": e["q"], "p": round(e["p"], 3), "event": e["event"]} for e in E if e["no"] < 0.5),
                                     key=lambda r: r["p"])[:15])
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(rep, indent=1, default=str))
    print(json.dumps(rep, indent=1, default=str))


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["list", "fetch", "run"])
    a = ap.parse_args(argv)
    {"list": lst, "fetch": fetch, "run": run}[a.cmd]()


if __name__ == "__main__":
    main()
