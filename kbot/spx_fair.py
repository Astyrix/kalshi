"""S&P 500 bracket fair value: Kalshi KXINX quotes against a model priced from the index itself.

Declared 2026-12-07 (~12:55 UTC), before any model probability or trade result below was
computed. The KXINX hourly quotes (data/kalshi_daily/KXINX.jsonl.gz) were already used by
`kbot.daily_mass`, which only used the market's own quotes; the S&P level was never joined
to them. Nothing below is tuned on the Kalshi data.

Question: Kalshi's daily S&P 500 close brackets ("between X and Y at 4 pm", plus the two
tails) are quoted by market makers. Does a plain statistical price, from where the index is
now and how much it has been moving, find brackets cheap enough to buy after fees?

Data
* Kalshi: every KXINX market on an "H1600" event (4 pm close), Dec 2025 - Nov 13 2026;
  "H1300" half-day events (90 markets) are left out. Hourly candles [end ts, YES bid,
  YES ask, last, volume]; settled result; expiration_value (official close).
* Index: data/raw/histdata/SPXUSD_1m.parquet (minute bars, UTC, labelled by bar start;
  ends 2026-11-13, which ends the test). The level of this feed can differ from the cash
  index, so spot = feed price + the previous trading day's basis, basis = official close
  (Kalshi expiration_value) - feed close at 16:00 ET; with no previous Kalshi day, basis 0.
  Validity check, not a tuning step: median |feed close at 16:00 - official close| over
  the test days is printed; if it is above 5 points the feed is wrong (e.g. clock) and
  the test stops for a fix, rules unchanged.

Model (per day d, ET clock hour h in 10..15, i.e. candles ending 10:00 .. 15:00)
* S_h = feed close of the bar that ends at h:00 (bar starting h-1 min), plus basis;
  skipped when that bar is missing (no fill-forward beyond 5 minutes).
* sigma20(d) = stdev of the last 20 daily log returns of the feed's 16:00 closes, before d.
* For each of the previous 250 trading days d' with data: z = log(close(d') / S_h(d')) /
  sigma20(d'). Samples r_i = z_i * sigma20(d).
* P(close > K) = mean_i Phi((log(S_h / K) + r_i) / bw), bw = 0.25 * std(r_i).
  Bracket [lo, hi]: P(> lo) - P(> hi); tails: P(> floor) or 1 - P(> cap).

Rule (one trade per market, its first trigger, held to settlement)
* At each RTH candle (h = 10..15 ET) with a two-sided quote (not bid < 1c and ask > 99c):
  buy YES when p - entry(ask) - fee >= M; else buy NO when (1 - p) - entry(1 - bid) - fee >= M.
  entry() and fee are those of kbot.weather_mass: pay the ask + 1c (max 99c), Kalshi taker
  fee at 10 contracts. Profit per contract = payout - entry - fee.
* M = 5c is the test. M = 3c and 10c are printed for context only.

Verdict (M = 5c): PASS only if at least 100 trades on at least 40 event days, mean profit
per contract > 0, t >= 2 over event-day sums (one number per day: the sum over that day's
trades), and both halves (by date) > 0. Printed alongside, descriptive only: by side, by
strike type, by entry hour, by model-probability bucket; and the Brier score at 12:00 ET of
the model vs the Kalshi mid on the same markets.

  python -m kbot.spx_fair run          # writes reports/spx_fair.json

Correction: the header says ~12:55 UTC; the declaration was committed at 12:39 UTC
(f7770ae), before the run.

Result (2026-12-07, first and only run): FAIL. Feed check passed (239 days, median
|official - feed| 3.2 points). M = 5c: 860 trades on 224 days, -5.43c a contract, t -4.40,
both halves negative (-23.5, -23.2); YES -6.1c (402), NO -4.8c (458). M = 3c -4.1c (t -3.7),
M = 10c -4.7c (t -3.0). At 12:00 ET the Kalshi mid is better calibrated than the model
(Brier 0.0347 vs 0.0375, 4,880 markets). Kalshi's S&P brackets carry information a
spot-and-recent-volatility price does not (scheduled events, implied vol); where the
two disagree by 5c or more, Kalshi is usually right.
"""
from __future__ import annotations

import argparse
import gzip
import json
import math
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
from scipy.stats import norm

from .weather_mass import entry, fee_n
from .weather_study import ev_date

ET = ZoneInfo("America/New_York")
FEED = Path("trading-system/data/raw/histdata/SPXUSD_1m.parquet")
KX = Path("data/kalshi_daily/KXINX.jsonl.gz")
HOURS = range(10, 16)
LOOKBACK, VOLN, BW = 250, 20, 0.25
MARGINS = (0.03, 0.05, 0.10)


def feed_days():
    """day -> {'close': 16:00 close, h: close of the bar ending h:00} from the minute feed."""
    df = pd.read_parquet(FEED, columns=["close"])
    df = df[df.index >= "2024-06-01"]
    et = df.index.tz_convert(ET)
    end = et + pd.Timedelta(minutes=1)                  # bar end, ET
    df = df.assign(day=end.date, hm=end.hour * 60 + end.minute)
    want = {h * 60: h for h in HOURS} | {16 * 60: "close"}
    out = defaultdict(dict)
    for day, hm, px in zip(df["day"].values, df["hm"].values, df["close"].values):
        k = want.get(int(hm))
        if k is not None:
            out[day][k] = float(px)
    return {d: v for d, v in out.items() if "close" in v and d.weekday() < 5}


def load_kalshi():
    ms = []
    with gzip.open(KX, "rt") as fh:
        for l in fh:
            if l.strip():
                m = json.loads(l)
                if m["event"].endswith("H1600") and m["result"] in ("yes", "no") and m["candles"]:
                    ms.append(m)
    return ms


class Model:
    def __init__(self, fd):
        self.days = sorted(fd)
        self.fd = fd
        closes = np.array([fd[d]["close"] for d in self.days])
        lr = np.diff(np.log(closes))
        self.sig = {}                                     # day -> sigma20 from returns before it
        for i, d in enumerate(self.days):
            if i > VOLN:
                self.sig[d] = float(np.std(lr[i - 1 - VOLN:i - 1], ddof=1))
        self.idx = {d: i for i, d in enumerate(self.days)}
        self.cache = {}

    def samples(self, d, h):
        key = (d, h)
        if key in self.cache:
            return self.cache[key]
        i = self.idx.get(d)
        out = None
        if i is not None and d in self.sig:
            zs = []
            for dp in self.days[max(0, i - LOOKBACK):i]:
                v = self.fd[dp]
                if h in v and dp in self.sig and self.sig[dp] > 0:
                    zs.append(math.log(v["close"] / v[h]) / self.sig[dp])
            if len(zs) >= 100:
                r = np.array(zs) * self.sig[d]
                out = (r, BW * float(np.std(r)))
        self.cache[key] = out
        return out

    def p_above(self, s, k, d, h):
        smp = self.samples(d, h)
        if smp is None:
            return None
        r, bw = smp
        return float(np.mean(norm.cdf((math.log(s / k) + r) / bw)))


def p_market(model, m, s, d, h):
    st, fl, cp = m["strike_type"], m["floor"], m["cap"]
    if st == "greater":
        return model.p_above(s, fl, d, h)
    if st == "less":
        p = model.p_above(s, cp, d, h)
        return None if p is None else 1 - p
    a, b = model.p_above(s, fl, d, h), model.p_above(s, cp, d, h)
    return None if a is None or b is None else max(a - b, 0.0)


def tstat(x):
    x = np.asarray(x, float)
    if len(x) < 2 or x.std(ddof=1) == 0:
        return math.nan
    return float(x.mean() / (x.std(ddof=1) / math.sqrt(len(x))))


def block(trades):
    if not trades:
        return {"trades": 0}
    by_day = defaultdict(float)
    for t in trades:
        by_day[t["day"]] += t["pnl"]
    days = sorted(by_day)
    half = len(days) // 2
    h1 = sum(by_day[d] for d in days[:half])
    h2 = sum(by_day[d] for d in days[half:])
    pnl = [t["pnl"] for t in trades]
    return {"trades": len(trades), "days": len(days), "per_contract_c": round(100 * float(np.mean(pnl)), 3),
            "net_per_contract_sum": round(float(np.sum(pnl)), 2), "win_rate": round(float(np.mean([t["won"] for t in trades])), 3),
            "t_days": round(tstat([by_day[d] for d in days]), 2), "half1": round(h1, 2), "half2": round(h2, 2)}


def run():
    fd = feed_days()
    model = Model(fd)
    ms = load_kalshi()
    print(f"feed days {len(fd)} ({min(fd)} .. {max(fd)}); kalshi markets {len(ms)}", flush=True)

    # basis and validity check
    official = {}
    for m in ms:
        if m.get("expiration_value") is not None:
            official[ev_date(m["event"])] = float(m["expiration_value"])
    diffs = [official[d] - fd[d]["close"] for d in official if d in fd]
    med = float(np.median(np.abs(diffs))) if diffs else math.nan
    print(f"validity: {len(diffs)} days, median |official - feed close| {med:.2f} points", flush=True)
    basis, prev = {}, 0.0
    for d in model.days:
        basis[d] = prev
        if d in official:
            prev = official[d] - fd[d]["close"]

    trades = {M: [] for M in MARGINS}
    brier = []
    last_day = max(fd)
    for m in ms:
        d = ev_date(m["event"])
        if d > last_day or d not in fd:
            continue
        won = 1.0 if m["result"] == "yes" else 0.0
        done = {M: False for M in MARGINS}
        for c in m["candles"]:
            t, yb, ya = c[0], c[1], c[2]
            if yb is None or ya is None or ya < yb or t >= m["close_ts"]:
                continue
            if yb < 0.01 and ya > 0.99:
                continue
            te = datetime.fromtimestamp(t, timezone.utc).astimezone(ET)
            if te.date() != d or te.minute != 0 or te.hour not in HOURS:
                continue
            h = te.hour
            if h not in fd[d]:
                continue
            s = fd[d][h] + basis.get(d, 0.0)
            p = p_market(model, m, s, d, h)
            if p is None:
                continue
            if h == 12:
                brier.append(((p - won) ** 2, ((yb + ya) / 2 - won) ** 2))
            ey, en = entry(ya), entry(round(1 - yb, 4))
            for M in MARGINS:
                if done[M]:
                    continue
                side = None
                if not math.isnan(ey) and p - ey - fee_n(ey) >= M:
                    side, e, pay = "yes", ey, won
                elif not math.isnan(en) and (1 - p) - en - fee_n(en) >= M:
                    side, e, pay = "no", en, 1 - won
                if side:
                    done[M] = True
                    trades[M].append({"day": str(d), "ticker": m["ticker"], "side": side, "hour": h,
                                      "stype": m["strike_type"], "p": round(p, 4), "entry": e,
                                      "pnl": pay - e - fee_n(e), "won": pay})

    out = {"declared": "kbot/spx_fair.py docstring", "validity_median_abs_points": round(med, 2),
           "validity_days": len(diffs)}
    for M in MARGINS:
        tr = trades[M]
        res = {"all": block(tr)}
        for key, f in (("side", lambda t: t["side"]), ("stype", lambda t: t["stype"]),
                       ("hour", lambda t: t["hour"]),
                       ("p_bucket", lambda t: f"{min(int(t['p'] * 10), 9) / 10:.1f}")):
            g = defaultdict(list)
            for t in tr:
                g[f(t)].append(t)
            res["by_" + key] = {str(k): block(v) for k, v in sorted(g.items())}
        out[f"M{int(round(M * 100))}c"] = res
    a = out["M5c"]["all"]
    ok = (a.get("trades", 0) >= 100 and a.get("days", 0) >= 40 and a.get("per_contract_c", -1) > 0
          and a.get("t_days", 0) >= 2 and a.get("half1", -1) > 0 and a.get("half2", -1) > 0)
    out["verdict"] = "PASS" if ok and med <= 5 else ("INVALID FEED" if not med <= 5 else "FAIL")
    if brier:
        b = np.array(brier)
        out["brier_12et"] = {"n": len(b), "model": round(float(b[:, 0].mean()), 5),
                             "kalshi_mid": round(float(b[:, 1].mean()), 5)}
    Path("reports").mkdir(exist_ok=True)
    Path("reports/spx_fair.json").write_text(json.dumps(out, indent=1))
    for M in MARGINS:
        print(f"M={M:.2f}: {out[f'M{int(round(M * 100))}c']['all']}")
    print("by side (5c):", out["M5c"]["by_side"])
    print("brier 12 ET:", out.get("brier_12et"))
    print("verdict:", out["verdict"])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["run"])
    a = ap.parse_args()
    if a.cmd == "run":
        run()


if __name__ == "__main__":
    main()
