"""Transfer test of the gold Monday/Tuesday tail-NO on independent daily ladders.

Declared 2026-12-04, before any of these series' data was downloaded or
looked at. The daily mass search (kbot/daily_rules.json) found one trade on
gold "above X" ladders: buy NO on a far rung whose YES trades under 3.5c, for
events settling on a Monday or Tuesday. Post-hoc, the same trade lost on
Wednesday-Friday gold events. The economic story offered (big scheduled US
releases fall mostly Wednesday-Friday, while tails are priced alike every
day) is untested. If it is right, the trade should work on other ladders too.

Test, on ladders the search never saw (silver, copper, Brent, GBP/USD,
USD/JPY, AUD/USD, USD/CAD "above X" daily markets, hourly quotes, since the
series began):
* buy NO on an "above X" rung at the first hourly quote where its YES mid is
  under 3.5c and NO is offered below $1, for events settling Monday or
  Tuesday; NO at ask + 1c (at most 99c), held to settlement, Kalshi taker fee;
  one trade per market; t over event days.
* Pass: mean profit per contract above 0 with one-sided p < 0.05, all series
  pooled.
* Also reported, not part of the pass: the same trade on Wednesday-Friday
  events (the story predicts it does worse), the subset with 34+ quoted rungs
  (the second frozen rule), and each series alone.

  python -m kbot.ladder_xtest fetch --series KXSILVERD,KXCOPPERD
  python -m kbot.ladder_xtest run
"""
from __future__ import annotations

import argparse
import gzip
import json
import math
from datetime import date
from pathlib import Path

import numpy as np

SERIES = ["KXSILVERD", "KXCOPPERD", "KXBRENTD", "KXGBPUSDAD", "KXUSDJPYAD", "KXAUDUSDAD", "KXUSDCADAD"]
DATA = "data/ladders"


def fetch(series):
    from . import weather_data
    weather_data.main(["--since", "2025-12-01", "--series", series or ",".join(SERIES), "--out", DATA])


def rows():
    from .daily_mass import NAMES, event_quotes, market_rows
    from .weather_study import ev_date
    out = []                                  # (series idx, market id, event day ordinal, x, no_hold)
    mid = 0
    for si, s in enumerate(SERIES):
        p = Path(DATA) / f"{s}.jsonl.gz"
        if not p.exists():
            continue
        ms = []
        try:
            with gzip.open(p, "rt") as fh:
                for l in fh:
                    if l.strip():
                        ms.append(json.loads(l))
        except (EOFError, OSError, ValueError):
            pass
        evq = event_quotes(ms)
        for m in ms:
            if m["strike_type"] != "greater" or m["result"] not in ("yes", "no") or not m["candles"]:
                continue
            mid += 1
            d = ev_date(m["event"])
            for t, x, ys in market_rows(m, evq[m["event"]], si, 1.0 if m["result"] == "yes" else 0.0):
                out.append((si, mid, d.toordinal(), t, x, ys[1]))
        print(f"{s}: {mid} markets so far, {len(out)} rows", flush=True)
    return out, NAMES


def stats(r):
    if not r:
        return None
    pnl = np.array([x[5] for x in r])
    days = np.array([x[2] for x in r])
    _, inv = np.unique(days, return_inverse=True)
    pd = np.bincount(inv, weights=pnl)
    sd = pd.std(ddof=1) if len(pd) > 1 else 0.0
    t = float(pd.mean() / (sd / math.sqrt(len(pd)))) if sd > 0 else (math.inf if pd.mean() > 0 else 0.0)
    pval = 0.5 * math.erfc(t / math.sqrt(2)) if math.isfinite(t) else 0.0
    return dict(trades=len(r), losses=int((pnl < 0).sum()), loss_rate=round(float((pnl < 0).mean()), 4),
                per_contract_c=round(float(pnl.mean()) * 100, 3), net_usd_10=round(float(pnl.sum()) * 10, 2),
                days=len(pd), t_days=round(t, 2), p_one_sided=round(pval, 5))


def run():
    rr, names = rows()
    i_mb, i_dow, i_nb = names.index("mass_beyond"), names.index("dow"), names.index("n_brackets")
    rr.sort(key=lambda r: r[3])

    def first(cond):
        seen, out = set(), []
        for r in rr:
            if r[1] in seen or r[5] != r[5] or not cond(r[4]):
                continue
            seen.add(r[1])
            out.append(r)
        return out

    montue = first(lambda x: x[i_mb] < 0.035 and x[i_dow] < 1.5)
    later = first(lambda x: x[i_mb] < 0.035 and x[i_dow] >= 1.5)
    rung34 = first(lambda x: x[i_mb] < 0.035 and x[i_dow] < 1.5 and x[i_nb] >= 34)
    out = {"mon_tue": stats(montue)}
    out["passes"] = bool(out["mon_tue"] and out["mon_tue"]["per_contract_c"] > 0 and out["mon_tue"]["p_one_sided"] < 0.05)
    out["wed_fri"] = stats(later)
    out["mon_tue_34_rungs"] = stats(rung34)
    out["by_series_mon_tue"] = {s: stats([r for r in montue if r[0] == i]) for i, s in enumerate(SERIES)
                                if any(r[0] == i for r in montue)}
    out["by_series_wed_fri"] = {s: stats([r for r in later if r[0] == i]) for i, s in enumerate(SERIES)
                                if any(r[0] == i for r in later)}
    out["first_day"] = date.fromordinal(min(r[2] for r in rr)).isoformat() if rr else None
    print(json.dumps(out, indent=1))
    Path("reports").mkdir(exist_ok=True)
    Path("reports/ladder_xtest.json").write_text(json.dumps(out, indent=1))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["fetch", "run"])
    ap.add_argument("--series")
    a = ap.parse_args()
    fetch(a.series) if a.cmd == "fetch" else run()
