"""Far-tail NO on Polymarket questions that are NOT deadline questions.

Declared 2026-12-05 ~20:15 UTC, after kbot/poly_nothing.py's run and before
any price of these markets was downloaded or any of their outcomes looked at
(only their count was taken from the listing that poly_nothing downloaded).

Lead being tested: in poly_nothing's run, outside its declared test, NO on
deadline questions priced YES 2-5c won (288 trades, 1 came true, +1.9c a
contract, t 5.4). The same tail-NO pattern shows up in our weather and gold
rules, but failed on Kalshi daily index/FX ladders and on older Kalshi
politics markets. This asks whether far tails are overpriced on Polymarket
beyond deadline questions, on markets that lead never touched.

Universe (blind to prices and outcomes): poly_nothing's listing (endDate
2024-01-15 to 2026-11-15, closed), outcomes ["Yes", "No"], no
sportsMarketType, volumeNum >= $10,000, question NOT matching poly_nothing's
DEADLINE, and not its PATH words (asset-price questions, kept apart and
reported only); open on at least one entry date (as below). Sample: whole
events taken in order of SHA-1 of the event id until 8,000 markets.

Entry, trade, costs: exactly poly_nothing (1st of each month 00:00 UTC,
2024-02-01 to 2026-11-01; open 2+ days, endDate 7+ days ahead; YES price =
last prices-history point in the 48 h before; first snapshot in the band;
NO bought at 1 - p + 1c; no fee; held to resolution; 1 contract a trade).

Test, once: band 2c <= p < 5c. Profit summed per event (many longshots of
one event, e.g. every candidate in a race, move together). PASS if the mean
per event is above 0, t over events >= 2, and both halves (trades before and
from the median entry date) are positive.

Reported, not part of the verdict: c = 2c; Kalshi's fee; bands 5-10c and
10-20c; the PATH group's 2-5c band (asset prices, also sampled, at most 2,000
markets); by year; t over months; largest losses.

  python -m kbot.poly_tail fetch
  python -m kbot.poly_tail run
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import time
from datetime import datetime, timezone
from pathlib import Path

from .poly_nothing import CLOB, DEADLINE, MIN_VOL, PATH, entries, jl, listed, log, pget, snaps, stats, ts

DATA = Path("data/poly_tail")
REPORT = Path("reports/poly_tail.json")
N_OTHER, N_PATH = 8000, 2000


def universe():
    S = snaps()
    groups, seen = {"other": {}, "path": {}}, set()
    for m in listed():
        if m["id"] in seen:
            continue
        seen.add(m["id"])
        if jl(m["outcomes"]) != ["Yes", "No"] or m.get("sportsMarketType") or (m.get("volumeNum") or 0) < MIN_VOL:
            continue
        q = m.get("question") or ""
        if DEADLINE.search(q) or len(jl(m["clobTokenIds"])) != 2:
            continue
        s0, c0, e0 = ts(m.get("startDate")), ts(m.get("closedTime")), ts(m.get("endDate"))
        if not (s0 and c0 and e0) or not any(s0 + 2 * 86400 <= d < c0 and e0 - d >= 7 * 86400 for d in S):
            continue
        m["group"] = "path" if PATH.search(q) else "other"
        groups[m["group"]].setdefault(str(m.get("event") or m["id"]), []).append(m)
    out = []
    for g, cap in (("other", N_OTHER), ("path", N_PATH)):
        n = 0
        for ev in sorted(groups[g], key=lambda e: hashlib.sha1(e.encode()).hexdigest()):
            if n >= cap:
                break
            out += groups[g][ev]
            n += len(groups[g][ev])
    return out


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


def fetch():
    DATA.mkdir(parents=True, exist_ok=True)
    U = universe()
    S = snaps()
    done = set(read_prices())
    log(f"{len(U)} markets sampled, {len(done)} already fetched")
    with gzip.open(DATA / f"prices_{int(time.time())}.jsonl.gz", "wt") as fh:
        for i, m in enumerate(U):
            if m["id"] in done:
                continue
            s0, c0, e0 = ts(m["startDate"]), ts(m["closedTime"]), ts(m["endDate"])
            want = [d for d in S if s0 + 2 * 86400 <= d < c0 and e0 - d >= 7 * 86400]
            hist = []
            a, b = int(want[0] - 3 * 86400), int(want[-1] + 3600)
            for lo in range(a, b, 90 * 86400):
                h = pget(f"{CLOB}/prices-history", {"market": jl(m["clobTokenIds"])[0], "startTs": lo,
                                                    "endTs": min(b, lo + 90 * 86400), "fidelity": 180})
                hist += [[x["t"], x["p"]] for x in (h or {}).get("history") or []]
                time.sleep(0.12)
            fh.write(json.dumps({"id": m["id"], "hist": hist}) + "\n")
            if (i + 1) % 250 == 0:
                fh.flush()
                log(f"prices {i + 1}/{len(U)}")
    log("fetch done")


def run():
    U = universe()
    H = read_prices()
    oth = [m for m in U if m["group"] == "other"]
    pth = [m for m in U if m["group"] == "path"]
    E = entries(oth, H, (0.02, 0.0499))
    main = stats(E, 0.01)
    ok = bool(main.get("trades")) and main["mean_per_event"] > 0 and (main["t_events"] or 0) >= 2 and main["half1"] > 0 and main["half2"] > 0
    rep = dict(declared="kbot/poly_tail.py docstring", sampled=dict(other=len(oth), path=len(pth)),
               with_prices=sum(1 for m in U if H.get(m["id"])), primary=main, PASS=ok,
               reported=dict(cost_2c=stats(E, 0.02), kalshi_fee=stats(E, 0.01, fee=True),
                             band_5_10c=stats(entries(oth, H, (0.05, 0.0999)), 0.01),
                             band_10_20c=stats(entries(oth, H, (0.10, 0.20)), 0.01),
                             path_2_5c=stats(entries(pth, H, (0.02, 0.0499)), 0.01)),
               biggest_losses=[{"q": e["q"], "p": round(e["p"], 3), "event": e["event"]} for e in E if e["no"] < 0.5][:20])
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(rep, indent=1, default=str))
    print(json.dumps(rep, indent=1, default=str))


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["fetch", "run"])
    a = ap.parse_args(argv)
    {"fetch": fetch, "run": run}[a.cmd]()


if __name__ == "__main__":
    main()
