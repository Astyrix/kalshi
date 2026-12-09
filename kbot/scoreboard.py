"""One table of every forward paper test, read from the state summaries (nothing is fetched).

  python -m kbot.scoreboard            # table
  python -m kbot.scoreboard --json     # the same rows as JSON

Columns: test, started, open positions or markets, settled P&L, open P&L marked at the
book (bid or mid, as each test defines it), liquidity rewards credited, and their total.
The numbers are paper P&L under each test's own declared rules; see each module.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

S = Path("state")


def rd(p):
    try:
        return json.loads((S / p).read_text())
    except (OSError, ValueError):
        return None


def rows():
    out = []

    def add(name, started, n, settled, marked, rewards=0.0, note=""):
        out.append(dict(test=name, started=(started or "")[:10], n=n, settled_usd=round(settled, 2),
                        marked_usd=round(marked, 2), rewards_usd=round(rewards, 2),
                        total_usd=round(settled + marked + rewards, 2), note=note))

    for key, name in (("lip_youtube", "LIP F YouTube 1c"), ("lip_paper", "LIP B top-20"), ("lip_long", "LIP C long-dated"),
                      ("lip_deadline", "LIP E deadline NO"), ("lip_grammy", "LIP G Grammys"), ("lip_cheap", "LIP H cheap side")):
        s = rd(f"{key}/summary.json")
        if s:
            add(name, s.get("started"), s.get("active", 0), s.get("settled_inventory_pnl_usd", 0.0),
                s.get("open_inventory_marked_pnl_usd", 0.0), s.get("rewards_usd", 0.0) + s.get("reward_adjust_usd", 0.0),
                f"{s.get('fills', 0)} sides filled")
    s = rd("deadline_paper/summary.json")
    if s:
        for b in ("A", "B", "C", "D"):
            x = s.get(b) or {}
            add(f"Deadline-NO book {b}", None, x.get("open", 0), x.get("settled_usd", 0.0),
                x.get("open_marked_at_no_bid_usd", 0.0), 0.0, f"{x.get('trades', 0)} trades, {x.get('yes_came_true', 0)} YES")
    for key, name in (("weather_paper", "Weather tail-NO"), ("daily_paper", "Gold/oil tail-NO"), ("all_paper", "All-category rules")):
        s = rd(f"{key}/summary.json")
        if s:
            add(name, None, s.get("open", 0), s.get("net_usd", 0.0), 0.0, 0.0,
                f"{s.get('settled', 0)} settled, {s.get('losses', 0)} losses")
    s = rd("gas_paper/summary.json")
    if s:
        for b in ("L", "C"):
            x = s.get(b) or {}
            add(f"Gas 95-99c book {b}", None, x.get("trades", 0) - x.get("settled", 0), x.get("net_usd_100", 0.0), 0.0, 0.0,
                f"{x.get('settled', 0)} settled, {x.get('losses', 0)} losses")
    s = rd("mve_live/summary.json")
    if s:
        sg = s.get("same_game") or {}
        add("Cheap combos (same game)", None, s.get("won_unsettled", 0), sg.get("pnl", 0.0), 0.0, 0.0, s.get("verdict", ""))
    for p, name in (("paper-summary.json", "BTC 15m trader (25c cap)"), ("any-price/paper-summary.json", "BTC 15m trader (no cap)")):
        s = rd(p)
        if s and isinstance(s.get("trades"), list):
            pnl = sum(t.get("pnl_usd", 0.0) or 0.0 for t in s["trades"] if t.get("event") == "PAPER_EXIT")
            add(name, None, 0, pnl, 0.0, 0.0, f"{sum(1 for t in s['trades'] if t.get('event') == 'PAPER_EXIT')} exits")
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(prog="kbot.scoreboard")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    R = rows()
    if a.json:
        print(json.dumps(R, indent=1))
        return
    print(f"{'test':28} {'started':10} {'open':>5} {'settled':>9} {'marked':>9} {'rewards':>9} {'total':>9}  note")
    for r in R:
        print(f"{r['test']:28} {r['started']:10} {r['n']:>5} {r['settled_usd']:>9.2f} {r['marked_usd']:>9.2f} "
              f"{r['rewards_usd']:>9.2f} {r['total_usd']:>9.2f}  {r['note']}")


if __name__ == "__main__":
    main()
