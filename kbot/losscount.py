"""Loss-count check for the forward paper tests that buy sides priced 95-99c.

For a bet bought at c (price + fee per contract) that pays 1, the market is break-even
when the loss rate is q* = 1 - c. With n settled trades, k losses, and q* averaged over
the trades, P(at most k losses | q*) says how often a market with no edge would look at
least this good. Small values (under 0.05) are evidence of an edge; "no losses yet" on a
few dozen trades is not (see kbot.slow_index). Reads the forward tests' state files;
prints only, writes nothing.

  python -m kbot.losscount
"""
from __future__ import annotations

import json
import math
from pathlib import Path

TESTS = {"weather tail-NO": "state/weather_paper/trades.json", "gold/oil tail-NO": "state/daily_paper/trades.json",
         "all-category tail-NO": "state/all_paper/trades.json", "gas 95-99c": "state/gas_paper/trades.json"}


def lost(x):
    side = x.get("side", "no")
    return x["result"] != side


def check(T):
    s = [x for x in T if x.get("result") in ("yes", "no")]
    if not s:
        return dict(settled=0)
    n, k = len(s), sum(lost(x) for x in s)
    q = sum(1 - x["price"] - x["fee"] for x in s) / n
    p = sum(math.comb(n, i) * q ** i * (1 - q) ** (n - i) for i in range(k + 1))
    # trades needed for "0 losses" alone to reach p < 0.05 at this break-even rate
    need = math.ceil(math.log(0.05) / math.log(1 - q)) if 0 < q < 1 else None
    return dict(settled=n, losses=k, breakeven_loss_rate=round(q, 4), expected_losses_at_breakeven=round(n * q, 2),
                p_at_most_k=round(p, 3), pnl_per_contract_c=round(100 * sum(x["pnl"] for x in s) / n, 2),
                trades_needed_if_no_losses=need)


def main():
    for name, fp in TESTS.items():
        p = Path(fp)
        if not p.exists():
            print(name, "no state")
            continue
        T = json.loads(p.read_text())
        T = list(T.values()) if isinstance(T, dict) else T
        print(name, json.dumps(check(T)))


if __name__ == "__main__":
    main()
