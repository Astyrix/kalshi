"""Forward paper test of the cheap-combo quoter (kbot.mve_cheap) with live leg prices.

Declared 2026-12-08 (time: the git commit that adds this file), after mve_cheap's
result (PASS narrowly, 16:20 UTC) and before this recorder ever ran. Paper only: no
order is sent, no quote is posted; it watches Kalshi's public trade feed.

Why: mve_cheap passed (+$2,844 over 35 days, t 2.48, 2 hits against 6.5 expected,
P 0.042) on hourly leg prices up to 3 h old, with the profit concentrated in 10 of 301
combos. This test reprices each sampled trade from leg quotes read seconds after the
trade, on combos that did not exist when the rule was set.

Sampling (fixed): every 60 s, read one page of the public trade feed (markets/trades,
limit 1000: the last few seconds of all Kalshi trades). Candidates: taker-YES trades of
KXMVE* combos with a YES price under 5c, not seen before. Keep at most 10 per minute:
those with the smallest sha1("mve_live:" + trade_id). For them, read the combo records
and then their legs (markets?tickers=..., batched) at once.

Rule (as mve_quote / mve_cheap, unchanged): leg mid = (yes_bid + yes_ask) / 2, needing
yes_ask > yes_bid (a 0 bid is allowed); a NO leg uses 1 - mid; fair = product of leg
mids; quote q = ceil(fair x 1.25 to the cent), clipped to [0.01, 0.99]. A trade at
price p for n contracts is won in full when q < p, half when q = p; we sell YES at q;
hold to settlement: pnl = won x (q - y), y = 1 if the combo settles YES. Books:
"independent" (no two legs from the same game: event ticker after the first '-') is
the test; "same_game" is reported. Trades whose legs lack a two-sided quote are logged
as skipped.

Verdict, declared: read on the trades of the first 21 close dates (UTC) that have any
settled won trade, independent book. PASS only if mean P&L per close date > 0, t >= 2
over dates, both halves (by date) > 0, at least 300 won trades, and the hit test of
mve_cheap (P(at most k YES among won trades | each hits with prob. q) < 0.05). Interim
reports (any time) are descriptive only. Reported alongside: the same with each trade
capped at 1,000 contracts (big fills dominated mve_cheap), 0-2c and 2-5c separately,
the delay from trade to leg read, and same_game.

Before the commit, three samples were read to check the code (one showed combos missing
from the batch read, hence the single-market fallback); nothing was stored and no outcome
was looked at.

Files: state/mve_live/trades.jsonl (one record per sampled trade, appended),
state/mve_live/settled.json (combo ticker -> result), summary in state/mve_live/summary.json.

  python -m kbot.mve_live run --minutes 115
  python -m kbot.mve_live report
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

from .kalshi_nothing import Quick, log
from .mve_cheap import hits_p
from .mve_quote import game, tstat

STATE = Path("state/mve_live")
TRADES = STATE / "trades.jsonl"
SETTLED = STATE / "settled.json"
SUMMARY = STATE / "summary.json"
K = 10
M = 0.25
CHEAP = 0.05
CAP = 1000
FIRST_DATES = 21


def f(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def ts(s):
    return datetime.fromisoformat(str(s).replace("Z", "+00:00")).timestamp()


def key(tid):
    return int(hashlib.sha1(("mve_live:" + tid).encode()).hexdigest()[:15], 16)


def batch(cl, tickers):
    out = {}
    tickers = sorted(set(tickers))
    for i in range(0, len(tickers), 100):
        r = cl.get("markets", {"tickers": ",".join(tickers[i:i + 100]), "limit": 100}) or {}
        for m in r.get("markets") or []:
            out[m["ticker"]] = m
    return out


def mid(m, side):
    b, a = f(m.get("yes_bid_dollars")), f(m.get("yes_ask_dollars"))
    if b is None or a is None or not a > b:
        return None
    x = (b + a) / 2
    return x if side == "yes" else 1 - x


def load_seen():
    seen = set()
    if TRADES.exists():
        for line in TRADES.read_text().splitlines():
            try:
                seen.add(json.loads(line)["id"])
            except (ValueError, KeyError):
                pass
    return seen


def sample(cl, seen):
    T = (cl.get("markets/trades", {"limit": 1000}) or {}).get("trades") or []
    cand = [t for t in T if t.get("ticker", "").startswith("KXMVE") and t.get("taker_side") == "yes"
            and (f(t.get("yes_price_dollars")) or 1) < CHEAP and t.get("trade_id") not in seen]
    cand = sorted(cand, key=lambda t: key(t["trade_id"]))[:K]
    if not cand:
        return [], len(T)
    combos = batch(cl, [t["ticker"] for t in cand])
    for tk in {t["ticker"] for t in cand}:     # the batch read sometimes omits a combo: read it alone
        if not (combos.get(tk) or {}).get("mve_selected_legs"):
            m = (cl.get(f"markets/{tk}", {}) or {}).get("market")
            if m:
                combos[tk] = m
    legs = batch(cl, [lg["market_ticker"] for c in combos.values() for lg in (c.get("mve_selected_legs") or [])])
    tread = time.time()
    out = []
    for t in cand:
        c = combos.get(t["ticker"]) or {}
        L = c.get("mve_selected_legs") or []
        p, n = f(t.get("yes_price_dollars")), f(t.get("count_fp")) or 0.0
        rec = dict(id=t["trade_id"], t=t["created_time"], ticker=t["ticker"], p=p, n=n, close=c.get("close_time"),
                   legs=len(L), read=datetime.fromtimestamp(tread, timezone.utc).isoformat(timespec="seconds"))
        rec["delay_s"] = round(tread - ts(t["created_time"]), 1)
        ms = [mid(legs.get(lg["market_ticker"]) or {}, lg.get("side")) for lg in L]
        if not L or any(v is None for v in ms):
            rec["skip"] = "no leg quote" if L else "no legs"
            out.append(rec)
            continue
        gs = [game(lg.get("event_ticker")) for lg in L]
        fair = math.prod(ms)
        q = min(0.99, max(0.01, math.ceil(round(fair * (1 + M) * 100, 6)) / 100))
        w = n if q < p - 1e-9 else (n / 2 if abs(q - p) < 1e-9 else 0.0)
        rec.update(book="independent" if len(set(gs)) == len(gs) else "same_game", fair=round(fair, 6), q=q, won=w)
        out.append(rec)
    return out, len(T)


def settle(cl, recs, done):
    now = time.time()
    due = sorted({r["ticker"] for r in recs if r.get("won") and r["ticker"] not in done and r.get("close")
                  and ts(r["close"]) < now})
    for tk, m in batch(cl, due).items():
        if m.get("result") in ("yes", "no"):
            done[tk] = m["result"]
        elif m.get("status") in ("finalized", "settled") and m.get("result") not in (None, ""):
            done[tk] = "void:" + str(m.get("result"))
    return done


def read_recs():
    if not TRADES.exists():
        return []
    out = []
    for line in TRADES.read_text().splitlines():
        try:
            out.append(json.loads(line))
        except ValueError:
            pass
    return out


def summ(rows):
    by = defaultdict(float)
    for r in rows:
        by[r["date"]] += r["pnl"]
    ds = sorted(by)
    v = [by[d] for d in ds]
    if not v:
        return dict(won_trades=0)
    h = len(v) // 2
    won = [r for r in rows if r["won"] > 0]
    k, p, e = hits_p([dict(q=r["q"], y=r["y"]) for r in won]) if won else (0, 1.0, 0)
    return dict(won_trades=len(won), won_contracts=round(sum(r["won"] for r in rows)), premium=round(sum(r["won"] * r["q"] for r in rows), 2),
                pnl=round(sum(v), 2), dates=len(v), first_date=ds[0], last_date=ds[-1], mean_per_date=round(sum(v) / len(v), 2),
                t_dates=tstat(v), half1=round(sum(v[:h]), 2), half2=round(sum(v[h:]), 2), hits=k, expected_hits=e, p_hits=p)


def report(write=True):
    recs = read_recs()
    done = json.loads(SETTLED.read_text()) if SETTLED.exists() else {}
    sampled = len(recs)
    skipped = sum(1 for r in recs if r.get("skip"))
    rows = defaultdict(list)
    for r in recs:
        res = done.get(r["ticker"])
        if not r.get("won") or res not in ("yes", "no"):
            continue
        y = 1.0 if res == "yes" else 0.0
        base = dict(date=r["close"][:10], q=r["q"], y=y, p=r["p"])
        rows[r["book"]].append(dict(base, won=r["won"], pnl=r["won"] * (r["q"] - y)))
        if r["book"] == "independent":
            wc = min(r["won"], CAP)
            rows["capped"].append(dict(base, won=wc, pnl=wc * (r["q"] - y)))
            rows["0_2c" if r["p"] < 0.02 else "2_5c"].append(dict(base, won=r["won"], pnl=r["won"] * (r["q"] - y)))
    ind = rows["independent"]
    first = sorted({r["date"] for r in ind})[:FIRST_DATES]
    test = summ([r for r in ind if r["date"] in set(first)])
    complete = len(first) >= FIRST_DATES
    verdict = None
    if complete:
        verdict = "PASS" if (test["won_trades"] >= 300 and test["mean_per_date"] > 0 and (test["t_dates"] or 0) >= 2
                             and test["half1"] > 0 and test["half2"] > 0 and test["p_hits"] < 0.05) else "FAIL"
    dl = sorted(r["delay_s"] for r in recs if r.get("delay_s") is not None)
    out = dict(updated=datetime.now(timezone.utc).isoformat(timespec="seconds"), sampled=sampled, skipped=skipped,
               won_unsettled=sum(1 for r in recs if r.get("won") and done.get(r["ticker"]) is None),
               delay_median_s=dl[len(dl) // 2] if dl else None,
               test_first_21_dates=test, verdict=verdict or f"pending ({len(first)} of {FIRST_DATES} dates)",
               independent_all=summ(ind), capped_1000=summ(rows["capped"]), p_0_2c=summ(rows["0_2c"]),
               p_2_5c=summ(rows["2_5c"]), same_game=summ(rows["same_game"]))
    if write:
        SUMMARY.write_text(json.dumps(out, indent=1))
    return out


def run(minutes):
    STATE.mkdir(parents=True, exist_ok=True)
    cl = Quick(0.3)
    seen = load_seen()
    done = json.loads(SETTLED.read_text()) if SETTLED.exists() else {}
    end = time.time() + minutes * 60
    n_cycles = 0
    while time.time() < end:
        t0 = time.time()
        try:
            recs, nfeed = sample(cl, seen)
            with TRADES.open("a") as fh:
                for r in recs:
                    fh.write(json.dumps(r) + "\n")
                    seen.add(r["id"])
            n_cycles += 1
            if n_cycles % 10 == 0:
                done = settle(cl, read_recs(), done)
                SETTLED.write_text(json.dumps(done))
                s = report()
                log(f"summary {json.dumps({k: s[k] for k in ('sampled', 'skipped', 'won_unsettled', 'delay_median_s', 'verdict')})} "
                    f"independent {json.dumps(s['independent_all'])}")
        except Exception as e:
            log(f"cycle error: {e!r}")
        time.sleep(max(1.0, 60 - (time.time() - t0)))
    done = settle(cl, read_recs(), done)
    SETTLED.write_text(json.dumps(done))
    log(f"final {json.dumps(report())}")


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["run", "report"])
    ap.add_argument("--minutes", type=float, default=115)
    a = ap.parse_args(argv)
    if a.cmd == "run":
        run(a.minutes)
    else:
        print(json.dumps(report(write=False), indent=1))


if __name__ == "__main__":
    main()
