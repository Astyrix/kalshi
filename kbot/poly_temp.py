"""Polymarket daily-high temperature brackets in US cities against the NWS forecast.

Declared 2026-12-08 (committed 05:13 UTC, 6eedad9), before any Polymarket price of this test, any forecast or
any station observation was downloaded. Seen before declaring: event titles and counts in
Polymarket's weather listing (and kbot.poly_nothing's older listing: 6,733 US-city high-
temperature markets in 848 events, Jan 2025 - Jun 2026, 773 with fees enabled), the rules
text of ~20 events (station = the Wunderground link's ICAO id; newer rules: highest hourly
METAR temperature), the bracket wording of one event, and final outcomes in the listing.

Why: Polymarket lists ~80 cities' daily highs and lows every day with ~11 brackets each,
mostly without fees until late 2026; traders talk of "weather bots" profiting from forecast
models. Kalshi's own temperature markets track the NWS forecast closely (kbot.weather_study),
so this asks whether Polymarket's do. Its markets also resolve on a different number from
the one forecasts target: the highest reading among the station's reports (Wunderground's
table, later the hourly METARs), not the continuous daily maximum. A model fitted to that
number could see what a trader reading a forecast app would not.

Universe
* Every closed Polymarket event titled "Highest temperature in <city> on <date>?" listed by
  gamma-api /events/keyset (tag_slug=weather), whose rules name a US station (an ICAO id
  K???, from the Wunderground link or "(K???)") with a time zone in TZ. Others are dropped
  and counted. Day D = the event's date in the title (year from eventDate/endDate).
* Markets: the event's brackets, parsed from the question: "X°F or below/lower" (y <= X),
  "between X-Y°F" (X <= y <= Y), "X°F or higher/above" (y >= X), "X°F" (y == X). Unparsed
  and Celsius brackets are dropped. Outcome: outcomePrices exactly ["1","0"] (yes) or
  ["0","1"] (no); anything else dropped.
* If more than 20,000 markets: whole events in SHA-1 order of the event id up to 20,000.

Snapshots (fixed clock times, before day D starts locally in every continental US zone):
  S1 = D-1 16:00 UTC, S2 = D 03:00 UTC.
Price: the last CLOB prices-history point (YES token, fidelity 60 min) at or before the
snapshot and no older than 3 h. A trade is costed at that price + 1c (kbot.weather_mass
entry(): at most 99c) plus, for markets with feesEnabled, Kalshi's taker fee at 10 contracts
as a stand-in for Polymarket's fee.

Station data (Iowa State IEM): NBS text guidance TXN (daytime max, ftime 00Z D+1) from the
latest run with runtime <= t - 3 h (S1: 13Z D-1, S2: 19Z D-1); ASOS tmpf, all routine and
special reports. y(D) = floor(max tmpf over local clock day D + 0.5).

Model (past only, no fit to any price): for the station and slot, errors e = y(D') - TXN(D')
over days D' from D-121 to D-2 with both values (at least 60 needed);
  y ~ Normal(TXN(D) + mean(e), sd(e)); P(bracket lo..hi) = Phi((hi + .5 - mu)/sd) - Phi((lo - .5 - mu)/sd).

Rule (one trade per market, first trigger in time S1 then S2, held to resolution)
* buy YES when p - cost_yes >= M; else buy NO when (1 - p) - cost_no >= M;
  cost_yes = entry(price) [+ fee], cost_no = entry(1 - price) [+ fee].
* M = 5c is the test; 3c and 10c printed for context; also a +2c-cost reading.

Verdict (M = 5c): PASS only if at least 100 trades in at least 30 clusters, mean profit per
contract > 0, t >= 2 over cluster sums, and both halves (clusters in date order) > 0.
Cluster = day D. Validity check, declared: share of events whose resolved YES bracket
contains y(D); under 80% means y is not what the markets resolve on: verdict INVALID.
Descriptive: by slot, side, city, fees on/off, model-p bucket, quarter; Brier of the model
vs the price (pooled and per cluster); no-model baselines (NO on every bracket at S1;
NO on brackets priced <= 10c at S1).

Code fix (2026-12-08 05:20 UTC, before any price, forecast or observation): the listing
passed the keyset cursor as "cursor" and re-read the first page; it is "after_cursor"
(pages hold 100 events).

Listing (05:20 UTC): 212 pages, 14,640 high-temperature events, 3,002 in US stations
(29,999 markets); 2,005 events / 19,994 markets selected, Feb 2025 - Dec 6 2026, 13 stations;
15,268 of the selected markets have fees enabled.

Result (2026-12-08 ~06:08 UTC, first and only run): FAIL. 19,818 markets with prices, 38,437
snapshots with a model. Validity check passes: y(D) lies in the resolved bracket in 99.4% of
1,985 events. M = 5c: 7,085 trades in 503 day clusters, -1.0c a contract, t -2.15; halves
+86.0 / -154.7. M = 3c -1.0c (t -2.49), M = 10c -0.05c; price + 2c -1.9c. The edge was real
early and is gone: by quarter +8.6c (2025Q1), +7.4c, +10.8c, +4.1c (2025Q4), +1.3c (2026Q1),
then -3.6c, -3.4c, -3.2c (2026Q2-Q4). Polymarket's price beats the model (Brier 0.0603 vs
0.0684; per day the model is better on 152 of 504, gain t -5.63). Not part of the verdict:
no-fee markets +4.1c (t 5.06), fee-enabled -3.4c, but fees arrived later, so this mostly
repeats the time split; every market listed now has fees. Baselines: NO on every bracket at
S1 -0.6c, NO on brackets priced <= 10c -0.4c. No forward test.
Check added after kbot.poly_low (2026-12-08 ~06:30 UTC): at S1 the history prices of an event's
brackets (mutually exclusive, so they should add to about 1) had a median sum of 1.14, 1.26,
1.21, 1.11 in 2025Q1-Q4 (9-22% of events above 1.5) and 1.02-1.03 from 2026Q1. The 2025 profit
was earned at prices that were not tradeable, so it is not evidence of an early edge.

  python -m kbot.poly_temp list              # events + brackets -> data/poly_temp/markets.jsonl.gz
  python -m kbot.poly_temp wx                # IEM NBS + ASOS per station
  python -m kbot.poly_temp fetch --part 0/2  # CLOB price history (and --part 1/2, own files)
  python -m kbot.poly_temp run               # writes reports/poly_temp.json
"""
from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import io
import json
import math
import re
import time
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import requests

from .crypto_touch import block, tstat, verdict
from .weather_data import f
from .weather_mass import entry, fee_n

DATA = Path("data/poly_temp")
WX = DATA / "wx"
OUT = Path("reports/poly_temp.json")
GAMMA = "https://gamma-api.polymarket.com"
CLOB = "https://clob.polymarket.com"
IEM = "https://mesonet.agron.iastate.edu"
H, D = 3600, 86400
MAX_MARKETS = 20000
SLOTS = {"S1": (-1, 16), "S2": (0, 3)}
RUN_LAG = 3 * H
LOOK, MIN_ERR = 121, 60
M_TEST = 0.05
NY, CHI, DEN, PHX, LA = "America/New_York", "America/Chicago", "America/Denver", "America/Phoenix", "America/Los_Angeles"
TZ = {"KLGA": NY, "KNYC": NY, "KJFK": NY, "KEWR": NY, "KATL": NY, "KMIA": NY, "KBOS": NY, "KDCA": NY, "KPHL": NY,
      "KORD": CHI, "KMDW": CHI, "KDAL": CHI, "KDFW": CHI, "KAUS": CHI, "KHOU": CHI, "KIAH": CHI, "KMSY": CHI, "KMSP": CHI,
      "KDEN": DEN, "KBKF": DEN, "KPHX": PHX, "KLAX": LA, "KSFO": LA, "KSEA": LA, "KLAS": LA, "KSAN": LA}
MON = {m: i + 1 for i, m in enumerate(["January", "February", "March", "April", "May", "June", "July", "August",
                                        "September", "October", "November", "December"])}


def log(s):
    print(f"{datetime.now(timezone.utc).isoformat(timespec='seconds')} {s}", flush=True)


def ts(s):
    return int(datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp())


def at(d, off, hour):
    return int(datetime(d.year, d.month, d.day, tzinfo=timezone.utc).timestamp()) + off * D + hour * H


def get(s, url, params, tries=8, pause=0.0):
    for k in range(tries):
        try:
            r = s.get(url, params=params, timeout=120)
            if r.status_code == 200 and "Too many requests" not in r.text[:200]:
                if pause:
                    time.sleep(pause)
                return r
            if 400 <= r.status_code < 500 and r.status_code != 429:
                return None
        except requests.RequestException:
            pass
        time.sleep(5 * (k + 1))
    return None


# ---------------------------------------------------------------- listing
def station_of(desc):
    m = re.search(r"/(K[A-Z]{3})\b", desc or "") or re.search(r"\((K[A-Z]{3})\)", desc or "")
    return m.group(1) if m else None


def day_of(title, ref):
    m = re.search(r" on ([A-Z][a-z]+) (\d{1,2})\?", title or "")
    if not m or m.group(1) not in MON:
        return None
    r = datetime.fromisoformat(ref.replace("Z", "+00:00")).date()
    best = None
    for y in (r.year - 1, r.year, r.year + 1):
        try:
            c = date(y, MON[m.group(1)], int(m.group(2)))
        except ValueError:
            continue
        if best is None or abs((c - r).days) < abs((best - r).days):
            best = c
    return best


def bracket(q):
    q = (q or "").replace("º", "°").replace(" °", "°")
    if "°C" in q:
        return None
    m = re.search(r"be (-?\d+)°F or (below|lower)", q)
    if m:
        return (-999, int(m.group(1)))
    m = re.search(r"be (-?\d+)°F or (higher|above)", q)
    if m:
        return (int(m.group(1)), 999)
    m = re.search(r"between (-?\d+)\s*-\s*(-?\d+)°F", q)
    if m:
        return (int(m.group(1)), int(m.group(2)))
    m = re.search(r"be (-?\d+)°F on", q)
    if m:
        return (int(m.group(1)), int(m.group(1)))
    return None


def list_markets():
    DATA.mkdir(parents=True, exist_ok=True)
    s = requests.Session()
    p = {"tag_slug": "weather", "closed": "true", "limit": 500, "order": "endDate", "ascending": "false"}
    evs, n, pages, seen = [], defaultdict(int), 0, set()
    while True:
        r = get(s, f"{GAMMA}/events/keyset", p, pause=0.2)
        if r is None:
            raise RuntimeError("listing failed")
        d = r.json()
        page = d.get("events") or []
        pages += 1
        for e in page:
            t = e.get("title") or ""
            if not t.startswith("Highest temperature in ") or e["id"] in seen:
                continue
            seen.add(e["id"])
            n["high_events"] += 1
            st = station_of(e.get("description") or ((e.get("markets") or [{}])[0].get("description")))
            if not st or st not in TZ:
                n[f"station_not_us:{st}" if st and not st.startswith("K") else "station_us_no_tz_or_none"] += 1
                continue
            day = day_of(t, e.get("eventDate") or e.get("endDate") or e.get("startDate"))
            if not day:
                n["no_day"] += 1
                continue
            ms = []
            for m in e.get("markets") or []:
                b = bracket(m.get("question"))
                op = m.get("outcomePrices")
                if not b:
                    n["bracket_unparsed"] += 1
                    continue
                if op not in ('["1", "0"]', '["0", "1"]'):
                    n["not_resolved_0_1"] += 1
                    continue
                try:
                    tok = json.loads(m.get("clobTokenIds") or "[]")
                    outs = json.loads(m.get("outcomes") or "[]")
                except ValueError:
                    continue
                if len(tok) != 2 or outs[:1] != ["Yes"]:
                    n["no_yes_token"] += 1
                    continue
                ms.append(dict(id=m["id"], q=m.get("question"), lo=b[0], hi=b[1], yes=tok[0],
                               result="yes" if op == '["1", "0"]' else "no", fees=bool(m.get("feesEnabled"))))
            if ms:
                evs.append(dict(event=e["id"], title=t, station=st, day=day.isoformat(), city=t[23:].split(" on ")[0],
                                markets=ms))
        if pages % 20 == 0:
            log(f"  {pages} pages, {len(evs)} US events kept, last end {page[-1].get('endDate') if page else None}")
        cur = d.get("next_cursor")
        if not cur or not page:
            break
        p["after_cursor"] = cur
    evs.sort(key=lambda e: hashlib.sha1(e["event"].encode()).hexdigest())
    sel, tot = [], 0
    for e in evs:
        if tot + len(e["markets"]) > MAX_MARKETS:
            break
        sel.append(e)
        tot += len(e["markets"])
    with gzip.open(DATA / "markets.jsonl.gz", "wt") as fh:
        for e in sel:
            fh.write(json.dumps(e) + "\n")
    log(f"{pages} pages; {len(evs)} US events ({sum(len(e['markets']) for e in evs)} markets); selected {len(sel)} "
        f"events / {tot} markets; counts {dict(n)}")


def events():
    with gzip.open(DATA / "markets.jsonl.gz", "rt") as fh:
        return [json.loads(l) for l in fh]


# ---------------------------------------------------------------- weather
def months(a, b):
    y, m = a.year, a.month
    while date(y, m, 1) <= b:
        n = date(y + (m == 12), m % 12 + 1, 1)
        yield date(y, m, 1), min(n, b)
        y, m = n.year, n.month


def fetch_wx():
    WX.mkdir(parents=True, exist_ok=True)
    s = requests.Session()
    s.headers["User-Agent"] = "kbot-research/0.1"
    evs = events()
    span = defaultdict(list)
    for e in evs:
        span[e["station"]].append(date.fromisoformat(e["day"]))
    for st, days in sorted(span.items()):
        a, b = min(days) - timedelta(days=LOOK + 3), max(days) + timedelta(days=2)
        path = WX / f"{st}_NBS.csv.gz"
        if not path.exists():
            keep = ("runtime", "ftime", "txn")
            rows = []
            for m0, m1 in months(a, b):
                r = get(s, f"{IEM}/cgi-bin/request/mos.py", {"station": st, "model": "NBS", "sts": f"{m0}T00:00Z",
                                                            "ets": f"{m1}T00:00Z", "format": "csv"}, tries=12, pause=3.0)
                if r is None:
                    raise RuntimeError(f"NBS {st} {m0}")
                rows += [{k: x.get(k, "") for k in keep} for x in csv.DictReader(io.StringIO(r.text)) if x.get("txn")]
            with gzip.open(path, "wt", newline="") as fh:
                w = csv.DictWriter(fh, fieldnames=list(keep))
                w.writeheader()
                w.writerows(rows)
            log(f"  {st} NBS: {len(rows)} rows with txn ({a} - {b})")
        path = WX / f"{st}_asos.csv.gz"
        if not path.exists():
            r = get(s, f"{IEM}/cgi-bin/request/asos.py", {"station": st[1:], "data": "tmpf", "year1": a.year, "month1": a.month,
                                                         "day1": a.day, "year2": b.year, "month2": b.month, "day2": b.day,
                                                         "tz": "Etc/UTC", "format": "onlycomma", "latlon": "no",
                                                         "missing": "M", "trace": "T", "direct": "no",
                                                         "report_type": [3, 4]}, tries=12, pause=5.0)
            if r is None:
                raise RuntimeError(f"ASOS {st}")
            with gzip.open(path, "wt") as fh:
                fh.write(r.text)
            log(f"  {st} ASOS: {r.text.count(chr(10))} rows")


class Station:
    def __init__(self, st):
        self.tz = ZoneInfo(TZ[st])
        self.txn = defaultdict(dict)            # runtime ts -> {ftime ts: txn}
        with gzip.open(WX / f"{st}_NBS.csv.gz", "rt") as fh:
            for r in csv.DictReader(fh):
                v = f(r["txn"])
                if v is None:
                    continue
                self.txn[ts(r["runtime"].replace(" ", "T") + "Z")][ts(r["ftime"].replace(" ", "T") + "Z")] = v
        self.rts = np.array(sorted(self.txn))
        mx = {}
        with gzip.open(WX / f"{st}_asos.csv.gz", "rt") as fh:
            for r in csv.DictReader(fh):
                v = f(r.get("tmpf"))
                if v is None:
                    continue
                t = datetime.strptime(r["valid"], "%Y-%m-%d %H:%M").replace(tzinfo=timezone.utc)
                d = t.astimezone(self.tz).date()
                mx[d] = max(mx.get(d, -999.0), v)
        self.y = {d: math.floor(v + 0.5) for d, v in mx.items()}

    def fc(self, d, t):
        i = int(np.searchsorted(self.rts, t - RUN_LAG, side="right")) - 1
        if i < 0 or t - int(self.rts[i]) > 2 * D:
            return None
        return self.txn[int(self.rts[i])].get(at(d, 1, 0))

    def err(self, d, slot):
        off, hr = SLOTS[slot]
        out = []
        for k in range(2, LOOK + 1):
            dd = d - timedelta(days=k)
            y = self.y.get(dd)
            if y is None:
                continue
            x = self.fc(dd, at(dd, off, hr))
            if x is not None:
                out.append(y - x)
        return out


def phi(z):
    return 0.5 * (1 + math.erf(z / math.sqrt(2)))


def p_bracket(mu, sd, lo, hi):
    a = 0.0 if lo <= -999 else phi((lo - 0.5 - mu) / sd)
    b = 1.0 if hi >= 999 else phi((hi + 0.5 - mu) / sd)
    return min(max(b - a, 0.0), 1.0)


# ---------------------------------------------------------------- prices
def price_file(part):
    return DATA / f"prices_{part}.jsonl.gz"


def fetch(part, parts):
    evs = events()
    done = set()
    for fp in sorted(DATA.glob("prices_*.jsonl.gz")):
        try:
            with gzip.open(fp, "rt") as fh:
                for l in fh:
                    done.add(json.loads(l)["id"])
        except (EOFError, OSError, ValueError):
            pass
    todo = [(e, m) for i, e in enumerate(evs) if i % parts == part for m in e["markets"] if m["id"] not in done]
    log(f"part {part}/{parts}: {len(todo)} markets to fetch ({len(done)} saved)")
    s = requests.Session()
    t0 = time.time()
    with gzip.open(price_file(part), "at") as fh:
        for i, (e, m) in enumerate(todo):
            d = date.fromisoformat(e["day"])
            a, b = at(d, -1, 16) - 4 * H, at(d, 0, 3) + H
            r = get(s, f"{CLOB}/prices-history", {"market": m["yes"], "startTs": a, "endTs": b, "fidelity": 60}, pause=0.12)
            hist = []
            if r is not None:
                try:
                    hist = [[int(x["t"]), float(x["p"])] for x in (r.json().get("history") or [])]
                except (ValueError, KeyError, TypeError):
                    hist = []
            fh.write(json.dumps(dict(id=m["id"], h=hist)) + "\n")
            if i % 1000 == 0:
                fh.flush()
                log(f"  part {part}: {i}/{len(todo)} ({time.time() - t0:.0f}s)")
    log(f"part {part} done ({time.time() - t0:.0f}s)")


# ---------------------------------------------------------------- run
def run():
    evs = events()
    hist = {}
    for fp in sorted(DATA.glob("prices_*.jsonl.gz")):
        with gzip.open(fp, "rt") as fh:
            for l in fh:
                try:
                    x = json.loads(l)
                except ValueError:
                    continue
                hist[x["id"]] = x["h"]
    sts = {st: Station(st) for st in sorted({e["station"] for e in evs}) if (WX / f"{st}_NBS.csv.gz").exists()}
    trades = {M: [] for M in (0.03, 0.05, 0.10)}
    t2c, brier, base_all, base_cheap = [], [], [], []
    agree, n_snap, n_mk = [], 0, 0
    for e in sorted(evs, key=lambda e: (e["day"], e["event"])):
        if e["station"] not in sts:
            continue
        S = sts[e["station"]]
        d = date.fromisoformat(e["day"])
        y = S.y.get(d)
        if y is not None:
            yes = [m for m in e["markets"] if m["result"] == "yes"]
            if len(yes) == 1:
                agree.append(int(yes[0]["lo"] <= y <= yes[0]["hi"]))
        models = {}
        for slot, (off, hr) in SLOTS.items():
            t = at(d, off, hr)
            x = S.fc(d, t)
            es = S.err(d, slot) if x is not None else []
            if x is not None and len(es) >= MIN_ERR:
                sd = float(np.std(es, ddof=1))
                models[slot] = (t, x + float(np.mean(es)), max(sd, 0.5))
        for m in e["markets"]:
            h = hist.get(m["id"])
            if not h:
                continue
            n_mk += 1
            won = m["result"] == "yes"
            cluster = e["day"]
            taken = {M: False for M in trades}
            taken2 = False
            for slot, (off, hr) in SLOTS.items():
                t = at(d, off, hr)
                pts = [p for tt, p in h if t - 3 * H <= tt <= t]
                if not pts:
                    continue
                pr = pts[-1]
                fy = lambda c: c + (fee_n(c) if m["fees"] else 0.0)
                cy, cn = entry(pr), entry(round(1 - pr, 4))
                if slot == "S1":
                    if cn == cn:
                        base_all.append(dict(pnl=(0.0 if won else 1.0) - fy(cn), won=not won, cluster=cluster))
                        if pr <= 0.10:
                            base_cheap.append(dict(pnl=(0.0 if won else 1.0) - fy(cn), won=not won, cluster=cluster))
                if slot not in models:
                    continue
                _, mu, sd = models[slot]
                p = p_bracket(mu, sd, m["lo"], m["hi"])
                n_snap += 1
                brier.append((cluster, (p - won) ** 2, (pr - won) ** 2))
                for M in trades:
                    if taken[M]:
                        continue
                    tr = None
                    if cy == cy and p - fy(cy) >= M:
                        tr = ("yes", cy, (1.0 if won else 0.0) - fy(cy), won)
                    elif cn == cn and (1 - p) - fy(cn) >= M:
                        tr = ("no", cn, (0.0 if won else 1.0) - fy(cn), not won)
                    if tr:
                        taken[M] = True
                        q = f"{d.year}Q{(d.month - 1) // 3 + 1}"
                        trades[M].append(dict(id=m["id"], city=e["city"], station=e["station"], side=tr[0], price=tr[1],
                                              p=round(p, 4), pnl=tr[2], won=tr[3], cluster=cluster, slot=slot,
                                              fees="fees" if m["fees"] else "nofee", quarter=q))
                if not taken2:
                    c2y, c2n = (pr + 0.02 if pr + 0.02 <= 0.99 else math.nan), (1 - pr + 0.02 if 1 - pr + 0.02 <= 0.99 else math.nan)
                    tr = None
                    if c2y == c2y and p - fy(c2y) >= M_TEST:
                        tr = (1.0 if won else 0.0) - fy(c2y)
                    elif c2n == c2n and (1 - p) - fy(c2n) >= M_TEST:
                        tr = (0.0 if won else 1.0) - fy(c2n)
                    if tr is not None:
                        taken2 = True
                        t2c.append(dict(pnl=tr, won=tr > 0, cluster=cluster))
    T = trades[M_TEST]
    ag = float(np.mean(agree)) if agree else math.nan
    res = dict(declared="2026-12-08", events=len(evs), stations=sorted(sts), markets_with_prices=n_mk,
               snapshots_with_model=n_snap, agreement=round(ag, 4), agreement_events=len(agree), test=block(T))
    res["pass"] = verdict(res["test"])
    res["valid"] = bool(ag >= 0.80)
    res["verdict"] = "INVALID" if not res["valid"] else ("PASS" if res["pass"] else "FAIL")
    res["context_M"] = {str(M): block(v) for M, v in trades.items()}
    res["cost_plus_2c"] = block(t2c)
    for key in ("slot", "side", "city", "fees", "quarter"):
        g = defaultdict(list)
        for t in T:
            g[t[key]].append(t)
        res[f"by_{key}"] = {k: block(v) for k, v in sorted(g.items())}
    g = defaultdict(list)
    for t in T:
        g[min(int(t["p"] * 10), 9) / 10].append(t)
    res["by_model_p"] = {str(k): block(v) for k, v in sorted(g.items())}
    if brier:
        b = np.array([(x[1], x[2]) for x in brier])
        byc = defaultdict(list)
        for c, bm, bk in brier:
            byc[c].append(bk - bm)
        gains = [float(np.mean(v)) for _, v in sorted(byc.items())]
        res["brier"] = {"snapshots": len(b), "model": round(float(b[:, 0].mean()), 4), "price": round(float(b[:, 1].mean()), 4),
                        "cluster_gain_mean": round(float(np.mean(gains)), 5), "cluster_gain_t": round(tstat(gains), 2),
                        "clusters_model_better": int(sum(x > 0 for x in gains)), "clusters": len(gains)}
    res["baseline_no_all_S1"] = block(base_all)
    res["baseline_no_le_10c_S1"] = block(base_cheap)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(res, indent=1, default=str))
    print(json.dumps({k: res[k] for k in ("events", "stations", "markets_with_prices", "snapshots_with_model", "agreement",
                                          "agreement_events", "test", "verdict", "context_M", "cost_plus_2c", "brier",
                                          "baseline_no_all_S1", "baseline_no_le_10c_S1") if k in res}, indent=1))
    for key in ("by_slot", "by_side", "by_fees", "by_quarter", "by_model_p", "by_city"):
        print(key, json.dumps(res[key]))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["list", "wx", "fetch", "run"])
    ap.add_argument("--part", default="0/1")
    a = ap.parse_args()
    if a.cmd == "list":
        list_markets()
    elif a.cmd == "wx":
        fetch_wx()
    elif a.cmd == "fetch":
        k, n = (int(v) for v in a.part.split("/"))
        fetch(k, n)
    else:
        run()


if __name__ == "__main__":
    main()
