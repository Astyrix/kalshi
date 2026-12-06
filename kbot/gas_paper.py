"""Forward paper test: the side priced 95-99c in Kalshi's daily AAA gas markets.

Declared 2026-12-06, after kbot.gas_momentum T3 passed on unseen Aug-Oct 15
ladders (+0.57c a contract at the ask, t 2.34 by event, 2.03 by date, 18
losses in 2,234). Nothing here is tuned on live data.

Once a day, at the first cycle between 22:00 and 23:00 UTC, for every open
market whose event date is tomorrow (UTC):
* book L: the US ladder KXAAAGASD (the state ladders ended Nov 14), the rule
  that passed;
* book C: the state change buckets KXAAAGASCD<ST>, the same rule; it was only
  seen in the T1/T2 holdout (+1.1c), never tested on unseen data, so it is
  kept apart;
* take the best bid and ask from the order book; if the favorite's mid
  (YES if mid >= 50c, else NO) is 95-99c and that side is offered, paper buy
  100 at its ask, with Kalshi's taker fee; log how many contracts sit at that
  ask (what a real order could take);
* settle from Kalshi's result after the close.

Paper only: no orders are sent. State in state/gas_paper/.

  python -m kbot.gas_paper --minutes 115
"""
from __future__ import annotations

import argparse
import json
import re
import time
from datetime import datetime, timezone
from pathlib import Path

from .kalshi_nothing import Quick, log, ts
from .strategy import taker_fee

STATE = Path("state/gas_paper")
QTY = 100
CHANGE = re.compile(r"^KXAAAGASCD[A-Z]{2}$")
MON = {m: i + 1 for i, m in enumerate(["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"])}
EV = re.compile(r"-(\d\d)([A-Z]{3})(\d\d)$")


def edate(event):
    m = EV.search(event or "")
    if not m or m.group(2) not in MON:
        return None
    return datetime(2000 + int(m.group(1)), MON[m.group(2)], int(m.group(3)), tzinfo=timezone.utc).date()


def load():
    STATE.mkdir(parents=True, exist_ok=True)
    p = STATE / "trades.json"
    return json.loads(p.read_text()) if p.exists() else {}


def save(st):
    (STATE / "trades.json").write_text(json.dumps(st, indent=1))
    out = dict(updated=datetime.now(timezone.utc).isoformat(timespec="seconds"))
    for b in ("L", "C"):
        tr = [t for t in st.values() if t["book"] == b]
        done = [t for t in tr if t.get("pnl") is not None]
        out[b] = dict(trades=len(tr), settled=len(done), losses=sum(t["pnl"] < 0 for t in done),
                      net_usd_100=round(sum(t["pnl"] for t in done) * QTY, 2),
                      net_usd_at_depth=round(sum(t["pnl"] * min(QTY, t["depth"]) for t in done), 2),
                      per_contract_c=round(sum(t["pnl"] for t in done) / len(done) * 100, 3) if done else None,
                      median_depth=sorted(t["depth"] for t in tr)[len(tr) // 2] if tr else None)
    (STATE / "summary.json").write_text(json.dumps(out, indent=1))
    return out


def book(cl, tk):
    d = cl.get(f"markets/{tk}/orderbook", {}) or {}
    o = d.get("orderbook_fp") or d.get("orderbook") or {}
    yes = [(float(p), float(q)) for p, q in (o.get("yes_dollars") or o.get("yes") or [])]
    no = [(float(p), float(q)) for p, q in (o.get("no_dollars") or o.get("no") or [])]
    if yes and yes[0][0] > 1.5:   # cents
        yes = [(p / 100, q) for p, q in yes]
        no = [(p / 100, q) for p, q in no]
    yb = max(yes) if yes else None
    nb = max(no) if no else None
    return yb, nb


def enter(cl, st):
    tnow = time.time()
    tomorrow = datetime.fromtimestamp(tnow + 86400, timezone.utc).date()
    ss = sorted(s["ticker"] for s in (cl.get("series", {}) or {}).get("series") or [] if s["ticker"] == "KXAAAGASD" or CHANGE.match(s["ticker"]))
    n = 0
    for s in ss:
        d = cl.get("markets", {"series_ticker": s, "status": "open", "limit": 200}) or {}
        for m in d.get("markets") or []:
            if m["ticker"] in st or edate(m["event_ticker"]) != tomorrow:
                continue
            yb, nb = book(cl, m["ticker"])
            if yb is None or nb is None:
                continue
            bid, ask = yb[0], 1 - nb[0]
            mid = (bid + ask) / 2
            side = "yes" if mid >= 0.5 else "no"
            if not 0.95 <= max(mid, 1 - mid) <= 0.99:
                continue
            px, depth = (ask, nb[1]) if side == "yes" else (1 - bid, yb[1])
            if px > 0.99:
                continue
            st[m["ticker"]] = dict(ticker=m["ticker"], series=s, book="L" if s == "KXAAAGASD" else "C", side=side,
                                   entered=int(tnow), price=round(px, 4), fee=taker_fee(px, QTY), depth=depth,
                                   mid=round(mid, 4), close_ts=ts(m["close_time"]), result=None, pnl=None)
            n += 1
            log(f"PAPER BUY {QTY} {side.upper()} {m['ticker']} at {px:.2f} ({depth:.0f} offered)")
    log(f"entry pass: {n} new, {len(ss)} series")


def settle(cl, st):
    tnow = time.time()
    for tk, t in st.items():
        if t["pnl"] is None and t["close_ts"] and t["close_ts"] < tnow:
            m = (cl.get(f"markets/{tk}", {}) or {}).get("market") or {}
            if m.get("result") in ("yes", "no"):
                t["result"] = m["result"]
                t["pnl"] = round((1.0 if m["result"] == t["side"] else 0.0) - t["price"] - t["fee"], 4)
                log(f"SETTLED {tk}: {m['result']}, {t['pnl'] * 100:+.2f}c/contract")


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--minutes", type=float, default=115)
    ap.add_argument("--every", type=float, default=5)
    a = ap.parse_args(argv)
    cl = Quick(0.3)
    end = time.time() + a.minutes * 60
    st = load()
    done_day = None
    while time.time() < end:
        now = datetime.now(timezone.utc)
        if now.hour == 22 and done_day != now.date():
            enter(cl, st)
            done_day = now.date()
        settle(cl, st)
        log("summary " + json.dumps(save(st)))
        time.sleep(max(5.0, min(a.every * 60, end - time.time())))


if __name__ == "__main__":
    main()
