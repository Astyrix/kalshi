"""Are NEW weather markets mispriced? Polymarket's US lowest-temperature brackets, first 90 days.

Declared 2026-12-08 (committed 06:13 UTC, 6b3da58), before any price of these markets was downloaded. Seen
before declaring: kbot.rain_day and kbot.poly_temp (both FAIL overall, both profitable in their
first months and losing later), and a count of Polymarket's US "Lowest temperature in <city>
on <date>?" events by station and first date (663 events, 12 stations; NYC from Apr 16 2026,
Miami Apr 23, most others Aug 21, Denver Oct 23). No price, outcome or forecast of a
lowest-temperature market has been looked at.

Hypothesis (from those two tests, so it needs fresh data): a weather market is mispriced
against a plain forecast model for its first months, before forecast-model traders arrive.
Lowest-temperature markets are a newer product than the highs, launched city by city.

Same method as kbot.poly_temp, with these changes only:
* Events titled "Lowest temperature in ..."; brackets as poly_temp parses them.
* y(D) = floor(min tmpf over local clock day D + 0.5), all routine and special reports.
* Forecast: NBS TXN at ftime 12Z of day D (the overnight minimum), same run rule
  (runtime <= t - 3 h), same snapshots (S1 = D-1 16:00 UTC, S2 = D 03:00 UTC), same rolling
  past-only error model (days D-121 .. D-2, at least 60), same costs (price + 1c, plus
  Kalshi's fee as a stand-in where feesEnabled), M = 5c, one trade per market.
* Station data: kbot.poly_temp's files (data/poly_temp/wx), which cover these dates.

Test: trades on events whose day D is within 90 days of the station's first lowest-
temperature event in this listing (D - first_D < 90). PASS only if at least 100 trades in at
least 30 day clusters, mean > 0, t >= 2 over day sums, both halves (date order) > 0.
Context only: trades after the first 90 days; all trades; M = 3c / 10c; Brier vs price.
Validity: y(D) in the resolved bracket in at least 80% of events, else INVALID.

Result (2026-12-08 ~06:28 UTC, first and only run): FAIL by the declared rule, and the profit
it does show is not real. 659 events (7,249 brackets), 12 stations; validity 97.6% of 656
events. First 90 days: 2,898 trades in 134 days, +15.2c a contract, t 5.84, but halves -9.0 /
+448.1 (needs both > 0). Later: +8.8c. All of the profit is in the ten cities launched Aug 21
(each +16 to +22c, NO side 89% wins); NYC -2.2c and Miami +0.7c.
Check made after the run (not a rule change): at S1 the history prices of an event's 11
mutually exclusive brackets add up to a median of 2.6-3.4 in those ten cities, against 1.02
(NYC) and 1.05 (Miami). Those are not prices anyone could trade at (they come from empty or
one-sided books), so a NO "bought" at them is fiction. The same check on kbot.poly_temp: the
median sum was 1.11-1.26 in 2025 (9-22% of events above 1.5) and 1.02-1.03 from 2026, so its
2025 profit is also unreliable. Where prices were coherent the model did not beat them. No
forward test; prices-history alone cannot test thin Polymarket markets.

  python -m kbot.poly_low list
  python -m kbot.poly_low fetch --part 0/2   # and --part 1/2
  python -m kbot.poly_low run                # writes reports/poly_low.json
"""
from __future__ import annotations

import argparse
import csv
import gzip
import json
import math
import time
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import requests

from . import poly_temp as pt
from .crypto_touch import block, tstat, verdict
from .weather_data import f
from .weather_mass import entry, fee_n

DATA = Path("data/poly_low")
OUT = Path("reports/poly_low.json")
FIRST_DAYS = 90
H, D = pt.H, pt.D


def log(s):
    pt.log(s)


def list_markets():
    DATA.mkdir(parents=True, exist_ok=True)
    s = requests.Session()
    p = {"tag_slug": "weather", "closed": "true", "limit": 100, "order": "endDate", "ascending": "false"}
    evs, n, seen = [], defaultdict(int), set()
    while True:
        r = pt.get(s, f"{pt.GAMMA}/events/keyset", p, pause=0.1)
        if r is None:
            raise RuntimeError("listing failed")
        d = r.json()
        page = d.get("events") or []
        for e in page:
            t = e.get("title") or ""
            if not t.startswith("Lowest temperature in ") or e["id"] in seen:
                continue
            seen.add(e["id"])
            st = pt.station_of(e.get("description") or ((e.get("markets") or [{}])[0].get("description")))
            if not st or st not in pt.TZ:
                n["not_us"] += 1
                continue
            day = pt.day_of(t, e.get("eventDate") or e.get("endDate") or e.get("startDate"))
            if not day:
                n["no_day"] += 1
                continue
            ms = []
            for m in e.get("markets") or []:
                b, op = pt.bracket(m.get("question")), m.get("outcomePrices")
                if not b:
                    n["bracket_unparsed"] += 1
                    continue
                if op not in ('["1", "0"]', '["0", "1"]'):
                    n["not_resolved_0_1"] += 1
                    continue
                try:
                    tok, outs = json.loads(m.get("clobTokenIds") or "[]"), json.loads(m.get("outcomes") or "[]")
                except ValueError:
                    continue
                if len(tok) != 2 or outs[:1] != ["Yes"]:
                    continue
                ms.append(dict(id=m["id"], q=m.get("question"), lo=b[0], hi=b[1], yes=tok[0],
                               result="yes" if op == '["1", "0"]' else "no", fees=bool(m.get("feesEnabled"))))
            if ms:
                evs.append(dict(event=e["id"], title=t, station=st, day=day.isoformat(), city=t[22:].split(" on ")[0], markets=ms))
        if not d.get("next_cursor") or not page:
            break
        p["after_cursor"] = d["next_cursor"]
    with gzip.open(DATA / "markets.jsonl.gz", "wt") as fh:
        for e in evs:
            fh.write(json.dumps(e) + "\n")
    log(f"{len(evs)} US low events, {sum(len(e['markets']) for e in evs)} markets; counts {dict(n)}")


def events():
    with gzip.open(DATA / "markets.jsonl.gz", "rt") as fh:
        return [json.loads(l) for l in fh]


class LowStation(pt.Station):
    def __init__(self, st):
        super().__init__(st)
        mn = {}
        with gzip.open(pt.WX / f"{st}_asos.csv.gz", "rt") as fh:
            for r in csv.DictReader(fh):
                v = f(r.get("tmpf"))
                if v is None:
                    continue
                t = datetime.strptime(r["valid"], "%Y-%m-%d %H:%M").replace(tzinfo=timezone.utc)
                d = t.astimezone(self.tz).date()
                mn[d] = min(mn.get(d, 999.0), v)
        self.y = {d: math.floor(v + 0.5) for d, v in mn.items()}

    def fc(self, d, t):
        i = int(np.searchsorted(self.rts, t - pt.RUN_LAG, side="right")) - 1
        if i < 0 or t - int(self.rts[i]) > 2 * D:
            return None
        return self.txn[int(self.rts[i])].get(pt.at(d, 0, 12))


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
    with gzip.open(DATA / f"prices_{part}.jsonl.gz", "at") as fh:
        for i, (e, m) in enumerate(todo):
            d = date.fromisoformat(e["day"])
            a, b = pt.at(d, -1, 16) - 4 * H, pt.at(d, 0, 3) + H
            r = pt.get(s, f"{pt.CLOB}/prices-history", {"market": m["yes"], "startTs": a, "endTs": b, "fidelity": 60}, pause=0.12)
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
    sts = {st: LowStation(st) for st in sorted({e["station"] for e in evs}) if (pt.WX / f"{st}_NBS.csv.gz").exists()}
    first = {}
    for e in evs:
        first[e["station"]] = min(first.get(e["station"], e["day"]), e["day"])
    trades = {M: [] for M in (0.03, 0.05, 0.10)}
    brier, agree, n_snap = [], [], 0
    for e in sorted(evs, key=lambda e: (e["day"], e["event"])):
        if e["station"] not in sts:
            continue
        S = sts[e["station"]]
        d = date.fromisoformat(e["day"])
        age = (d - date.fromisoformat(first[e["station"]])).days
        phase = "first90" if age < FIRST_DAYS else "later"
        y = S.y.get(d)
        yes = [m for m in e["markets"] if m["result"] == "yes"]
        if y is not None and len(yes) == 1:
            agree.append(int(yes[0]["lo"] <= y <= yes[0]["hi"]))
        models = {}
        for slot, (off, hr) in pt.SLOTS.items():
            t = pt.at(d, off, hr)
            x = S.fc(d, t)
            es = S.err(d, slot) if x is not None else []
            if x is not None and len(es) >= pt.MIN_ERR:
                models[slot] = (x + float(np.mean(es)), max(float(np.std(es, ddof=1)), 0.5))
        for m in e["markets"]:
            h = hist.get(m["id"])
            if not h:
                continue
            won = m["result"] == "yes"
            taken = {M: False for M in trades}
            for slot, (off, hr) in pt.SLOTS.items():
                if slot not in models:
                    continue
                t = pt.at(d, off, hr)
                pts = [p for tt, p in h if t - 3 * H <= tt <= t]
                if not pts:
                    continue
                pr = pts[-1]
                fy = lambda c: c + (fee_n(c) if m["fees"] else 0.0)
                cy, cn = entry(pr), entry(round(1 - pr, 4))
                mu, sd = models[slot]
                p = pt.p_bracket(mu, sd, m["lo"], m["hi"])
                n_snap += 1
                brier.append((phase, e["day"], (p - won) ** 2, (pr - won) ** 2))
                for M in trades:
                    if taken[M]:
                        continue
                    tr = None
                    if cy == cy and p - fy(cy) >= M:
                        tr = ("yes", (1.0 if won else 0.0) - fy(cy), won)
                    elif cn == cn and (1 - p) - fy(cn) >= M:
                        tr = ("no", (0.0 if won else 1.0) - fy(cn), not won)
                    if tr:
                        taken[M] = True
                        trades[M].append(dict(side=tr[0], pnl=tr[1], won=tr[2], cluster=e["day"], slot=slot, phase=phase,
                                              city=e["city"], fees="fees" if m["fees"] else "nofee", p=round(p, 4)))
    T = [t for t in trades[pt.M_TEST] if t["phase"] == "first90"]
    ag = float(np.mean(agree)) if agree else math.nan
    res = dict(declared="2026-12-08", events=len(evs), first_day=first, snapshots_with_model=n_snap,
               agreement=round(ag, 4), agreement_events=len(agree), test_first90=block(T))
    res["pass"] = verdict(res["test_first90"])
    res["valid"] = bool(ag >= 0.80)
    res["verdict"] = "INVALID" if not res["valid"] else ("PASS" if res["pass"] else "FAIL")
    res["later"] = block([t for t in trades[pt.M_TEST] if t["phase"] == "later"])
    res["all"] = block(trades[pt.M_TEST])
    res["context_M_first90"] = {str(M): block([t for t in v if t["phase"] == "first90"]) for M, v in trades.items()}
    for key in ("city", "side", "slot", "fees"):
        g = defaultdict(list)
        for t in T:
            g[t[key]].append(t)
        res[f"first90_by_{key}"] = {k: block(v) for k, v in sorted(g.items())}
    for ph in ("first90", "later"):
        b = [x for x in brier if x[0] == ph]
        if b:
            byc = defaultdict(list)
            for _, c, bm, bk in b:
                byc[c].append(bk - bm)
            gains = [float(np.mean(v)) for _, v in sorted(byc.items())]
            res[f"brier_{ph}"] = {"snapshots": len(b), "model": round(float(np.mean([x[2] for x in b])), 4),
                                  "price": round(float(np.mean([x[3] for x in b])), 4),
                                  "cluster_gain_t": round(tstat(gains), 2), "clusters": len(gains)}
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(res, indent=1, default=str))
    print(json.dumps(res, indent=1, default=str))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["list", "fetch", "run"])
    ap.add_argument("--part", default="0/1")
    a = ap.parse_args()
    if a.cmd == "list":
        list_markets()
    elif a.cmd == "fetch":
        k, n = (int(v) for v in a.part.split("/"))
        fetch(k, n)
    else:
        run()


if __name__ == "__main__":
    main()
