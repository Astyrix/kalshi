"""Locked baskets across Kalshi series that settle on the same number at the same moment.

Declared 2026-12-09 (time: the git commit that adds this file), before any scan was run.

Kalshi lists several series on one underlying: daily and weekly closes (S&P 500, Nasdaq-100,
gold, silver, copper, WTI, Brent, natural gas, FX pairs, gas and diesel), and parallel daily
series (range, above/below, up/down). On the day a weekly series closes (usually Friday),
its event and that day's daily event may settle on the same value at the same close time.
kbot.ladder_arb combines markets only within one event and kbot.struct_arb only fixed BTC,
ETH, SOL, S&P and Nasdaq range/above pairs; baskets ACROSS these series were never scanned.
The hourly BTC box (kbot.hourly_watch) found that such same-number pairs are occasionally
priced under $1 for a moment.

Scan (fixed now): every --every seconds, for each family below, read every open market of
every listed series; group markets by exact close_time; for each group holding markets of
two or more series, run struct_arb.solve (linear program over the merged markets' YES
regions, best bid/ask from the listing, sizes shown, Kalshi's taker fee per order) and
struct_arb.cheapest (cheapest basket paying $1 in every outcome). A solve result is a HIT
only if its basket uses two or more series (single-series baskets belong to ladder_arb).
Each hit is re-priced from the legs' order books (struct_arb.confirm). The first time a
family's series set shares a close time, one market's rules_primary per series is logged,
to check by hand that both settle on the same source and moment. Paper only: nothing is
sent. Logs: state/xseries_arb/scans.jsonl, hits.jsonl, rules.jsonl.

Verdict (fixed now), after at least 7 days including at least one Friday: a strategy only
if hits confirmed on the order books add up to at least $10 a day, counting only families
whose logged rules show the same settlement source and time. Otherwise reported as not
worth trading, with the distribution of the cheapest $1 basket per group.

  python -m kbot.xseries_arb --minutes 115 --every 120
  python -m kbot.xseries_arb --report
"""
from __future__ import annotations

import argparse
import json
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

from .ladder_arb import Client
from .struct_arb import cheapest, confirm, region, solve

STATE = Path("state/xseries_arb")
FAMILIES = {
    "SP500": ["KXINX", "KXINXAB", "KXINXZ", "KXINXDUD", "KXINXU", "KXINXW", "KXINXWD", "KXINXWUD"],
    "NDX": ["KXNASDAQ100", "KXNASDAQ100Z", "KXNASDAQDUD", "KXNDQDUD", "KXNASDAQ100U", "KXNASDAQ100W",
            "KXNASDAQ100WD", "KXNASDAQWUD"],
    "EURUSD": ["KXEURUSD", "KXEURUSDAD", "KXEURUSDD", "KXEURUSDUD", "KXEURUSDAW", "KXEURUSDW", "KXEUROIMF",
               "KXEURO", "KXFXEURO"],
    "USDJPY": ["KXUSDJPY", "KXUSDJPYAD", "KXUSDJPYD", "KXUSDJPYUD", "KXJPY", "KXUSDJPYAW", "KXUSDJPYW", "KXUSDJPYAH"],
    "GBPUSD": ["KXGBP", "KXGBPUSDAD", "KXGBPUSDD", "KXGBPUSDUD", "KXGBPUSDAW", "KXGPUSDW"],
    "GOLD": ["KXGOLD", "KXGOLDD", "KXGOLDW"],
    "SILVER": ["KXSILVERD", "KXSILVERW"],
    "COPPER": ["KXCOPPERD", "KXCOPPERW"],
    "WTI": ["KXWTI", "KXWTIW", "KXOILW"],
    "BRENT": ["KXBRENTD", "KXBRENTW"],
    "NATGAS": ["KXNATGASD", "KXNATGASW"],
    "TNOTE10": ["KXTNOTED", "KXTNOTEW", "KXNOTE10W", "KXUST10A"],
    "GAS": ["KXAAAGASD", "KXAAAGASW"],
    "DIESEL": ["KXDIESELD", "KXDIESELW", "KXDIESEL"],
    "FTSE": ["KXFTSED", "KXFTSEW"], "N225": ["KXN225D", "KXN225W"], "RUT": ["KXRUTD", "KXRUTW"],
    "HSI": ["KXHSID", "KXHSIW"], "KS200": ["KXKS200D", "KXKS200W"], "NIFTY": ["KXNIFTYD", "KXNIFTYW"],
    "SX5E": ["KXSX5ED", "KXSX5EW"], "IBOV": ["KXIBOVDAILY", "KXIBOVW"], "SHCOMP": ["KXSHCOMPD", "KXSHCOMPW"],
    "CORN": ["KXCORND", "KXCORNW"], "WHEAT": ["KXWHEATD", "KXWHEATW"], "SOY": ["KXSOYBEAND", "KXSOYBEANW"],
    "COFFEE": ["KXCOFFEED", "KXCOFFEEW", "KXCOFFEEW2"], "COCOA": ["KXCOCOAD", "KXCOCOAW"],
    "CATTLE": ["KXLCATTLED", "KXLCATTLEW"], "TTF": ["KXTTFD", "KXTTFW"],
    "AUDUSD": ["KXAUDUSDAD", "KXAUDUSDUD", "KXAUDUSDAW", "KXAUDUSDW"],
    "USDCAD": ["KXUSDCADAD", "KXUSDCADUD", "KXUSDCADAW", "KXUSDCADW"],
}


def log(s):
    print(f"{datetime.now(timezone.utc).isoformat(timespec='seconds')} {s}", flush=True)


def open_markets(cl, series):
    out, cur = [], None
    for _ in range(20):
        p = {"series_ticker": series, "status": "open", "limit": 1000}
        if cur:
            p["cursor"] = cur
        d = cl.get("markets", p) or {}
        out += d.get("markets") or []
        cur = d.get("cursor")
        if not cur:
            break
    return out


def ser(tk):
    return tk.split("-")[0]


def scan(cl, seen_rules):
    groups_n, near, hits, fams = 0, [], [], Counter()
    for fam, series in FAMILIES.items():
        byc = defaultdict(list)
        for s in series:
            for m in open_markets(cl, s):
                if m.get("status") in ("active", "open") and region(m):
                    byc[m.get("close_time")].append(m)
        for ct, ms in byc.items():
            ss = sorted({ser(m["ticker"]) for m in ms})
            if len(ss) < 2:
                continue
            groups_n += 1
            fams[fam] += 1
            key = fam + ":" + ",".join(ss)
            if key not in seen_rules:
                seen_rules.add(key)
                one = {}
                for m in ms:
                    one.setdefault(ser(m["ticker"]), m)
                with open(STATE / "rules.jsonl", "a") as fh:
                    fh.write(json.dumps(dict(family=fam, series=ss, close_time=ct, rules={
                        k: dict(ticker=v["ticker"], title=v.get("title"), rules=v.get("rules_primary"),
                                rules2=v.get("rules_secondary")) for k, v in one.items()})) + "\n")
            cc = cheapest(ms)
            if cc and cc[1] is not None:
                near.append(dict(family=fam, close_time=ct, series=ss, before_fees=cc[0], with_fees=cc[1]))
            r = solve(ms)
            if not r or len({ser(b["ticker"]) for b in r["basket"]}) < 2:
                continue
            r.update(family=fam, close_time=ct, series=ss, ts=datetime.now(timezone.utc).isoformat(timespec="seconds"))
            r["confirmed"] = confirm(cl, r) if r["legs"] <= 60 else None
            hits.append(r)
            c = r["confirmed"]
            log(f"HIT {fam} {ct} {ss}: +${r['edge_usd']:.2f} on ${r['cost_usd']:.2f} ({r['legs']} legs); "
                f"order books: {('+$%.2f on $%.2f' % (c['edge_usd'], c['cost_usd'])) if c else 'gone'}")
    return groups_n, near, hits, fams


def report():
    S = [json.loads(l) for l in open(STATE / "scans.jsonl")] if (STATE / "scans.jsonl").exists() else []
    H = [json.loads(l) for l in open(STATE / "hits.jsonl")] if (STATE / "hits.jsonl").exists() else []
    R = [json.loads(l) for l in open(STATE / "rules.jsonl")] if (STATE / "rules.jsonl").exists() else []
    if not S:
        print("no scans yet")
        return
    t0, t1 = S[0]["ts"], S[-1]["ts"]
    days = max((datetime.fromisoformat(t1) - datetime.fromisoformat(t0)).total_seconds() / 86400, 1e-9)
    conf = [h for h in H if h.get("confirmed") and h["confirmed"]["edge_usd"] > 0]
    by = defaultdict(lambda: [0, 0.0])
    for h in conf:
        by[h["family"]][0] += 1
        by[h["family"]][1] += h["confirmed"]["edge_usd"]
    print(f"{len(S)} scans {t0} .. {t1} ({days:.2f} days); groups sharing a close time: {sum(s['groups'] for s in S)}")
    print(f"hits {len(H)}, confirmed on the books {len(conf)}, ${sum(v[1] for v in by.values()):.2f} "
          f"(${sum(v[1] for v in by.values()) / days:.2f} a day)")
    for fam, (n, usd) in sorted(by.items(), key=lambda x: -x[1][1]):
        print(f"  {fam}: {n} confirmed, ${usd:.2f}")
    w = sorted(x["with_fees"] for s in S for x in s.get("near", []))
    if w:
        print(f"cheapest $1 basket with fees over {len(w)} group-scans: min {w[0]:.4f}, 1st pct {w[len(w) // 100]:.4f}, "
              f"median {w[len(w) // 2]:.4f}, under $1: {sum(x < 1 for x in w)}")
    print(f"rule sets logged: {len(R)} (check by hand: state/xseries_arb/rules.jsonl)")
    for r in R:
        print(f"  {r['family']} {r['series']} first shared close {r['close_time']}")


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--minutes", type=float, default=115)
    ap.add_argument("--every", type=float, default=120)
    ap.add_argument("--gap", type=float, default=0.3)
    ap.add_argument("--report", action="store_true")
    a = ap.parse_args(argv)
    STATE.mkdir(parents=True, exist_ok=True)
    if a.report:
        report()
        return
    seen = set()
    if (STATE / "rules.jsonl").exists():
        for l in open(STATE / "rules.jsonl"):
            try:
                r = json.loads(l)
                seen.add(r["family"] + ":" + ",".join(r["series"]))
            except (ValueError, KeyError):
                pass
    cl = Client(a.gap)
    t_end = time.time() + a.minutes * 60
    while True:
        t0 = time.time()
        try:
            g, near, hits, fams = scan(cl, seen)
        except Exception as e:                      # keep recording through API errors
            log(f"scan error: {e!r}")
            g, near, hits, fams = 0, [], [], Counter()
        s = dict(ts=datetime.now(timezone.utc).isoformat(timespec="seconds"), groups=g, hits=len(hits),
                 confirmed=sum(1 for h in hits if h.get("confirmed") and h["confirmed"]["edge_usd"] > 0),
                 families=dict(fams), near=near, secs=round(time.time() - t0))
        with open(STATE / "scans.jsonl", "a") as fh:
            fh.write(json.dumps(s) + "\n")
        with open(STATE / "hits.jsonl", "a") as fh:
            for h in hits:
                fh.write(json.dumps(h) + "\n")
        log(f"scan groups={g} hits={len(hits)} confirmed={s['confirmed']} families={dict(fams)} secs={s['secs']}")
        if time.time() + a.every > t_end:
            break
        time.sleep(max(0, a.every - (time.time() - t0)))


if __name__ == "__main__":
    main()
