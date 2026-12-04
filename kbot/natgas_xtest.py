"""Natural-gas test of the "scheduled news makes tails underpriced" story.

Declared 2026-12-04, before any natural-gas data was downloaded or looked at.

On gold, silver and oil ladders, NO on far rungs (YES under 3.5c) lost money
for events settling Wednesday-Friday and did better on Monday/Tuesday. The
story offered: big scheduled US releases land late in the week, the far tails
are priced alike every day, so they are too cheap on release days. Natural
gas has its own weekly release, the EIA storage report on Thursday mornings.
If the story is right, natural gas should show it on Thursdays specifically.

Test on Kalshi's daily natural-gas "above X" ladders (KXNATGASD), hourly
quotes, since the series began; same trade as kbot.ladder_xtest (NO at the
first hourly quote with YES mid under 3.5c and NO offered below $1, ask + 1c,
held, taker fee, one trade per market, t over event days):
* Primary: on Thursday events the trade loses (mean per contract below 0,
  one-sided p < 0.05).
* Also reported: every other weekday pooled, and each weekday alone.

  python -m kbot.natgas_xtest fetch
  python -m kbot.natgas_xtest run
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

from . import ladder_xtest as lx

SERIES = ["KXNATGASD"]
DATA = "data/natgas"


def run():
    lx.SERIES, lx.DATA = SERIES, DATA
    rr, names = lx.rows()
    i_mb, i_dow = names.index("mass_beyond"), names.index("dow")
    rr.sort(key=lambda r: r[3])

    def first(cond):
        seen, out = set(), []
        for r in rr:
            if r[1] in seen or r[5] != r[5] or not cond(r[4]):
                continue
            seen.add(r[1])
            out.append(r)
        return out

    thu = first(lambda x: x[i_mb] < 0.035 and x[i_dow] == 3)
    out = {"thursday": lx.stats(thu)}
    st = out["thursday"]
    p_lose = None
    if st and math.isfinite(st["t_days"]):
        p_lose = round(0.5 * math.erfc(-st["t_days"] / math.sqrt(2)), 5)    # one-sided, mean < 0
    out["p_one_sided_loses"] = p_lose
    out["passes"] = bool(st and st["per_contract_c"] < 0 and p_lose is not None and p_lose < 0.05)
    out["other_days"] = lx.stats(first(lambda x: x[i_mb] < 0.035 and x[i_dow] != 3))
    out["by_weekday"] = {d: lx.stats(first(lambda x, k=k: x[i_mb] < 0.035 and x[i_dow] == k))
                         for k, d in enumerate(["Mon", "Tue", "Wed", "Thu", "Fri"])}
    print(json.dumps(out, indent=1))
    Path("reports").mkdir(exist_ok=True)
    Path("reports/natgas_xtest.json").write_text(json.dumps(out, indent=1))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["fetch", "run"])
    a = ap.parse_args()
    if a.cmd == "fetch":
        lx.DATA = DATA
        from . import weather_data
        weather_data.main(["--since", "2025-12-01", "--series", ",".join(SERIES), "--out", DATA])
    else:
        run()
