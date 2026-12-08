"""One scoreboard for every forward paper test (reads state files, writes nothing).

Liquidity-reward variants (kbot.lip): modeled reward, settled inventory P&L, open
inventory marked at the mid, and the net of the first two (settled only) and of all
three (with the mark, which overstates thin books: see README, variant B). Deadline-NO
(kbot.deadline_paper): settled and open, marked at the NO bid. 95-99c tests: the
loss-count check of kbot.losscount.

  python -m kbot.board
"""
from __future__ import annotations

import json
from pathlib import Path

from .losscount import TESTS, check

LIP = {"B top-20 YouTube (Dec 5)": "state/lip_paper", "C long-dated (Dec 5)": "state/lip_long",
       "E deadline NO side (Dec 6)": "state/lip_deadline", "F top-100 YouTube (Dec 6)": "state/lip_youtube",
       "G Grammys (Dec 7)": "state/lip_grammy"}


def read(p):
    try:
        return json.loads(Path(p).read_text())
    except (OSError, ValueError):
        return None


def main():
    print("Liquidity rewards (modeled reward, not received)")
    print(f"  {'variant':28} {'reward':>9} {'settled inv':>11} {'open cost':>10} {'open mark':>10} {'net settled':>11} {'net w/ mark':>11}")
    for name, d in LIP.items():
        s = read(Path(d) / "summary.json")
        if not s:
            print(f"  {name:28} no state")
            continue
        r, inv, oc, om = s["rewards_usd"], s["settled_inventory_pnl_usd"], s["open_inventory_cost_usd"], s["open_inventory_marked_pnl_usd"]
        print(f"  {name:28} {r:9.2f} {inv:11.2f} {oc:10.2f} {om:10.2f} {r + inv:11.2f} {r + inv + om:11.2f}")
    s = read("state/deadline_paper/summary.json")
    if s:
        print("Deadline NO (marked at the NO bid)")
        for k in "ABCD":
            v = s.get(k) or {}
            print(f"  {k}: {v.get('trades', 0)} trades, {v.get('settled', 0)} settled ({v.get('yes_came_true', 0)} YES), "
                  f"settled ${v.get('settled_usd', 0):.2f}, open ${v.get('open_cost_usd', 0):.0f} marked ${v.get('open_marked_at_no_bid_usd', 0):.2f}")
    s = read("state/mve_live/summary.json")
    if s:
        i = s.get("independent_all") or {}
        print(f"Cheap-combo quoter, live legs (mve_live): {s.get('sampled')} sampled, {s.get('verdict')}; independent: "
              f"{i.get('won_trades', 0)} won settled, P&L ${i.get('pnl', 0)}, {i.get('hits', 0)} hits vs {i.get('expected_hits', 0)} expected")
    print("95-99c tests (loss count)")
    for name, fp in TESTS.items():
        T = read(fp)
        if T is None:
            print(f"  {name}: no state")
            continue
        T = list(T.values()) if isinstance(T, dict) else T
        print(f"  {name}: {json.dumps(check(T))}")


if __name__ == "__main__":
    main()
