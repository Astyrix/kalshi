"""Out-of-sample test of the frozen weather tail-NO rules on 11 new cities.

Declared 2026-12-04, before any of these cities' data was downloaded or
looked at. The 14 rules in kbot/weather_rules.json were found on the 11
original cities (kbot.weather_data.CITIES). Here they are applied unchanged
to 11 other US cities whose daily-high markets Kalshi also lists:

* per city, forecast bias and spread scale fitted on Dec-May days only (the
  frozen method, kbot.weather_mass.calibrate);
* one trade per market: the first hourly quote at which any of the 14 rules
  fires and NO is offered below $1; buy NO at ask + 1c (at most 99c), hold to
  settlement, Kalshi taker fee;
* all periods pooled (Dec 2025 - Dec 2026), t over event days.

Pass: mean profit per contract above 0 with one-sided p < 0.05. Reported with
the loss rate (break-even is about 1 loss in 110 trades at 99c), and by city
and period.

  python -m kbot.weather_xtest fetch-wx          # NBS + ASOS (IEM) into data/weather_new/wx
  python -m kbot.weather_xtest fetch-markets     # Kalshi markets + hourly candles into data/weather_new
  python -m kbot.weather_xtest run
"""
from __future__ import annotations

import argparse
import json
import math
from datetime import date
from pathlib import Path

import numpy as np

NEW_CITIES = {
    "KXHIGHTDAL": ("KDFW", 32.8998, -97.0403, "America/Chicago"),
    "KXHIGHTHOU": ("KHOU", 29.6454, -95.2789, "America/Chicago"),
    "KXHIGHTLV": ("KLAS", 36.0840, -115.1537, "America/Los_Angeles"),
    "KXHIGHTMIN": ("KMSP", 44.8848, -93.2223, "America/Chicago"),
    "KXHIGHTNOLA": ("KMSY", 29.9934, -90.2580, "America/Chicago"),
    "KXHIGHTOKC": ("KOKC", 35.3931, -97.6007, "America/Chicago"),
    "KXHIGHTPHX": ("KPHX", 33.4342, -112.0116, "America/Phoenix"),
    "KXHIGHTSATX": ("KSAT", 29.5337, -98.4698, "America/Chicago"),
    "KXHIGHTEWR": ("KEWR", 40.6895, -74.1745, "America/New_York"),
    "KXHIGHTSAN": ("KSAN", 32.7338, -117.1933, "America/Los_Angeles"),
    "KXHIGHTSEA": ("KSEA", 47.4502, -122.3088, "America/Los_Angeles"),
}
DATA = "data/weather_new"
CACHE = "data/processed/weather_new_rows.npz"


def fetch_wx():
    from . import weather_wx
    weather_wx.fetch(NEW_CITIES, "2025-11-01", date.today().isoformat(), f"{DATA}/wx")


def fetch_markets(series=None):
    from . import weather_data
    weather_data.main(["--since", "2025-12-01", "--series", series or ",".join(NEW_CITIES), "--out", DATA])


def fires(X, names, rules):
    """Rows where any frozen rule's box holds (bins from the frozen raw edges)."""
    any_ = np.zeros(len(X), bool)
    for r in rules["rules"]:
        m = np.ones(len(X), bool)
        for c, lo, hi in zip(r["cols"], r["lo"], r["hi"]):
            v = X[:, names.index(c)]
            b = np.searchsorted(np.array(rules["edges"][c]), v, side="right")
            m &= ~np.isnan(v) & (b >= lo) & (b <= hi)
        any_ |= m
    return any_


def run():
    from .weather_mass import NAMES, TNAMES, build
    from .weather_study import CAL_END, VAL_END
    rules = json.loads(Path(__file__).with_name("weather_rules.json").read_text())
    p = Path(CACHE)
    if p.exists():
        z = np.load(p)
        X, Y, W, T, S, C, K = (z[k] for k in "XYWTSCK")
    else:
        parts = []
        for ci, (series, v) in enumerate(NEW_CITIES.items()):   # one city at a time, to keep its index
            xs = build(DATA, {series: v})
            if len(xs[3]):
                parts.append(xs + (np.full(len(xs[3]), ci),))
        X, Y, W, T, S, C, K = (np.concatenate([q[i] for q in parts]) for i in range(7))
        W = W + K * 10 ** 6                                      # market ids unique across cities
        p.parent.mkdir(parents=True, exist_ok=True)
        np.savez_compressed(p, X=X, Y=Y, W=W, T=T, S=S, C=C, K=K)
    o = np.argsort(T, kind="stable")
    X, Y, W, T, S, C, K = X[o], Y[o], W[o], T[o], S[o], C[o], K[o]
    j = TNAMES.index("no_hold")
    rr = np.flatnonzero(fires(X, NAMES, rules) & ~np.isnan(Y[:, j]))
    _, fi = np.unique(W[rr], return_index=True)
    rr = rr[np.sort(fi)]
    days = np.array([date.fromordinal(int(c)) for c in C[rr]])
    per = np.where(days < CAL_END, "Dec-May", np.where(days < VAL_END, "Jun-Aug", "Sep-Dec"))

    def stats(sel):
        r = rr[sel]
        if len(r) == 0:
            return None
        pnl = Y[r, j]
        _, inv = np.unique(C[r], return_inverse=True)
        pd = np.bincount(inv, weights=pnl)
        sd = pd.std(ddof=1) if len(pd) > 1 else 0.0
        t = float(pd.mean() / (sd / math.sqrt(len(pd)))) if sd > 0 else (math.inf if pd.mean() > 0 else 0.0)
        pval = 0.5 * math.erfc(t / math.sqrt(2)) if math.isfinite(t) else 0.0
        return dict(trades=len(r), losses=int((pnl < 0).sum()), loss_rate=round(float((pnl < 0).mean()), 4),
                    per_contract_c=round(float(pnl.mean()) * 100, 3), net_usd_10=round(float(pnl.sum()) * 10, 2),
                    days=len(pd), t_days=round(t, 2), p_one_sided=round(pval, 5))

    out = {"all": stats(np.ones(len(rr), bool))}
    out["passes"] = bool(out["all"] and out["all"]["per_contract_c"] > 0 and out["all"]["p_one_sided"] < 0.05)
    out["cities_with_rows"] = [s for i, s in enumerate(NEW_CITIES) if (K == i).any()]
    for pp in ("Dec-May", "Jun-Aug", "Sep-Dec"):
        out[pp] = stats(per == pp)
    out["by_city"] = {s: stats(K[rr] == i) for i, s in enumerate(NEW_CITIES) if (K[rr] == i).any()}
    print(json.dumps(out, indent=1))
    Path("reports").mkdir(exist_ok=True)
    Path("reports/weather_xtest.json").write_text(json.dumps(out, indent=1))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["fetch-wx", "fetch-markets", "run"])
    ap.add_argument("--series")
    a = ap.parse_args()
    {"fetch-wx": fetch_wx, "fetch-markets": lambda: fetch_markets(a.series), "run": run}[a.cmd]()
