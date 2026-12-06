"""Forward paper test: NO on Kalshi "Before <date>" deadline markets.

Rules frozen 2026-12-05 from kbot/kalshi_nothing.py, which passed both of its
declared tests on Kalshi history (Aug 2024 - Nov 2026): 1,198 trades on 710
events with YES mid 5-40c, YES came true 10.5% of the time against 19.9%
priced, +5.6c a contract after the NO ask and fee, t 4.55 over events; and
689 trades at YES 2-5c, 0.29% came true against 3.49% priced, +1.1c, t 4.85.
Nothing here is tuned on live data.

The backtest entered on the 1st of each month (so a market's entry could not
depend on its outcome). Live, entry is simply the first scan that sees the
market qualify, every 2 hours:
* market open, yes_sub_title "Before <date>" that kalshi_nothing.deadline
  parses, deadline at least 7 days away, opened at least 2 days ago, series
  frequency one_off / custom / annual / quarterly, no multivariate combos;
* YES bid and ask both quoted, 0 < ask - bid <= 10c;
* book A: mid 5-40c; book B: mid 2c to under 5c;
* paper buy 10 NO at the order book's NO ask (1 - best YES bid) plus
  Kalshi's taker fee on 10, once per market; log the depth at that price;
* settle from Kalshi's result (1 if NO).
Also kept: the NO bid of each open position at each scan, for a mark.

Book C, added 2026-12-05 ~23:30 UTC as a separate forward test (books A and
B unchanged): mid above 40c up to 60c. In kalshi_nothing's history this band
was reported only, not tested (+7.5c a contract, t 2.25); C tests it on live
markets with the same entry, size and costs.

Book D, added 2026-12-06 ~05:00 UTC, a forward test of the one non-deadline
pattern that survived kbot/snap_mass.py's holdout (Holm): NO at YES mid 2c to
under 5c on markets that are NOT deadline questions (subtitle not starting
"Before"), in events of at most 5 markets, open at least 60 days, with
latest_expiration_time at least 7 days ahead, series frequency as above.
Same size and costs. In history this part had 139 trades, 0 losses, +1.2c
a contract; it is data-mined, so only a forward test can say more.

Paper only: no orders are sent. State in state/deadline_paper/.

  python -m kbot.deadline_paper --minutes 115
"""
from __future__ import annotations

import argparse
import json
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

from .all_mass import Slow
from .basket_arb import open_events
from .kalshi_nothing import FREQ, deadline
from .strategy import taker_fee
from .weather_data import f

STATE = Path("state/deadline_paper")
QTY = 10
BOOKS = {"A": (0.05, 0.40), "B": (0.02, 0.0499), "C": (0.4001, 0.60), "D": (0.02, 0.0499)}
DEADLINE_BOOKS = ("A", "B", "C")


def log(s):
    print(f"{datetime.now(timezone.utc).isoformat(timespec='seconds')} {s}", flush=True)


def tsz(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp() if s else None


def load():
    STATE.mkdir(parents=True, exist_ok=True)
    p = STATE / "trades.json"
    return json.loads(p.read_text()) if p.exists() else {}


def save(st):
    (STATE / "trades.json").write_text(json.dumps(st, indent=1))
    out = dict(updated=datetime.now(timezone.utc).isoformat(timespec="seconds"))
    for b in BOOKS:
        tr = [t for t in st.values() if t["book"] == b]
        done = [t for t in tr if t.get("pnl") is not None]
        op = [t for t in tr if t.get("pnl") is None]
        mark = [(t["no_bid"] - t["price"] - t["fee"]) for t in op if t.get("no_bid") is not None]
        out[b] = dict(trades=len(tr), settled=len(done), yes_came_true=sum(1 for t in done if t["result"] == "yes"),
                      settled_usd=round(sum(t["pnl"] for t in done) * QTY, 2),
                      open=len(op), open_cost_usd=round(sum(t["price"] + t["fee"] for t in op) * QTY, 2),
                      open_marked_at_no_bid_usd=round(sum(mark) * QTY, 2), open_with_mark=len(mark))
    (STATE / "summary.json").write_text(json.dumps(out, indent=1))
    return out


class Freq:
    def __init__(self, cl):
        self.cl, self.p = cl, STATE / "series_freq.json"
        self.c = json.loads(self.p.read_text()) if self.p.exists() else {}

    def get(self, s):
        if s not in self.c:
            d = self.cl.get(f"series/{s}", {}) or {}
            self.c[s] = (d.get("series") or {}).get("frequency")
            self.p.write_text(json.dumps(self.c))
        return self.c[s]


def book_of(p):
    for b in DEADLINE_BOOKS:
        lo, hi = BOOKS[b]
        if lo <= p <= hi:
            return b
    return None


def in_book(bk, p):
    lo, hi = BOOKS[bk]
    return lo <= p <= hi


def cycle(cl, fq, st):
    now = time.time()
    evs = open_events(cl)
    live, cand = {}, []
    for e in evs:
        if e["event_ticker"].startswith("KXMVE"):
            continue
        for m in e.get("markets") or []:
            if m.get("status") not in ("active", "open"):
                continue
            live[m["ticker"]] = m
            if m["ticker"] in st:
                continue
            sub = m.get("yes_sub_title") or ""
            dl = deadline(sub)
            o = tsz(m.get("open_time"))
            b, a = f(m.get("yes_bid_dollars")), f(m.get("yes_ask_dollars"))
            if not o or not b or not a or not 0 < a - b <= 0.10:
                continue
            if dl:
                if dl - now < 7 * 86400 or o > now - 2 * 86400:
                    continue
                bk = book_of((a + b) / 2)
            else:                                   # book D: not a deadline question
                lat = tsz(m.get("latest_expiration_time"))
                if (sub.lower().startswith("before") or not lat or lat - now < 7 * 86400 or o > now - 60 * 86400
                        or len(e.get("markets") or []) > 5 or not in_book("D", (a + b) / 2)):
                    continue
                bk = "D"
            if bk:
                cand.append((e, m, bk))
    entered = 0
    for e, m, bk in cand:
        if fq.get(e["series_ticker"]) not in FREQ:
            continue
        ob = cl.get(f"markets/{m['ticker']}/orderbook", {}) or {}
        o = ob.get("orderbook_fp") or ob.get("orderbook") or {}
        yes = [(float(p), float(q)) for p, q in (o.get("yes_dollars") or o.get("yes") or [])]
        no = [(float(p), float(q)) for p, q in (o.get("no_dollars") or o.get("no") or [])]
        if not yes or not no:
            continue
        ybid, depth = yes[-1]
        yask = round(1 - no[-1][0], 4)
        if not 0 < yask - ybid <= 0.10 or not in_book(bk, (yask + ybid) / 2):      # re-check on the book itself
            continue
        px = round(1 - ybid, 4)
        st[m["ticker"]] = dict(ticker=m["ticker"], event=e["event_ticker"], series=e["series_ticker"],
                               category=e.get("category"), book=bk, sub=m.get("yes_sub_title"), entered=int(now),
                               mid=round((yask + ybid) / 2, 4), price=px, fee=taker_fee(px, QTY), depth=depth,
                               deadline=deadline(m.get("yes_sub_title") or ""), result=None, pnl=None, no_bid=None)
        entered += 1
    for tk, t in st.items():                       # mark open positions, settle the ones no longer listed open
        if t["pnl"] is not None:
            continue
        m = live.get(tk)
        if m:
            yb = f(m.get("yes_ask_dollars"))
            t["no_bid"] = round(1 - yb, 4) if yb else None
            continue
        mm = (cl.get(f"markets/{tk}", {}) or {}).get("market") or {}
        if mm.get("result") in ("yes", "no"):
            t["result"] = mm["result"]
            t["pnl"] = round((1.0 if mm["result"] == "no" else 0.0) - t["price"] - t["fee"], 4)
            log(f"SETTLED {tk} ({t['book']}): {mm['result']}, {t['pnl'] * 100:+.1f}c/contract")
    log(f"cycle: {len(evs)} events, {len(cand)} candidates, {entered} entered")


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--minutes", type=float, default=115)
    ap.add_argument("--every", type=float, default=120)
    a = ap.parse_args(argv)
    cl = Slow(0.4)
    fq = Freq(cl)
    st = load()
    end = time.time() + a.minutes * 60
    while True:
        t0 = time.time()
        try:
            cycle(cl, fq, st)
        except Exception as e:
            log(f"cycle error: {e!r}")
        log(f"summary {json.dumps(save(st))}")
        if t0 + a.every * 60 > end:
            break
        time.sleep(max(0, a.every * 60 - (time.time() - t0)))


if __name__ == "__main__":
    main()
