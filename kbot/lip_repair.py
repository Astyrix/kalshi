"""One-off repair of LIP paper state after the re-pick overwrite bug (fixed in kbot.lip.pick).

Bug: when a market's reward program ended and Kalshi started a new program on the same
market, `pick` quoted it again and replaced its record, erasing the old record's modeled
reward and its filled inventory. Hit: B (state/lip_paper, 3 records, Dec 9 05:58 UTC),
C (state/lip_long, 1 record, Dec 7 05:38 UTC), G (state/lip_grammy, 93 records, Dec 9
05:57-05:58 UTC). E and F never re-picked a market.

Repair, from each run's own log (every fill is logged with side, size and price):
* each erased record's fills (the FILL lines of that ticker between its earlier QUOTE and
  the re-pick) become an archived record in state["past"] (inactive, held to settlement,
  settled and marked like any other record);
* the erased reward, which the log does not give per market, is added once as
  state["reward_adjust"]: the reward total of the last summary before the re-pick minus
  that of the first summary after it, plus the reward the other records earned between
  the two summaries (estimated as the mean of the two neighbouring 15-minute increments).
  For G every old record had stopped earning at 05:00, so its estimate needs no accrual
  term beyond the 3 minutes of the new records.

  python -m kbot.lip_repair            # print what would change
  python -m kbot.lip_repair --apply    # write it (only while no lip process runs on that state)
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from datetime import datetime
from pathlib import Path

LOGDIR = Path("/tmp/claude-0/-home-user/8534985f-4662-579d-8d25-87a9b875cb01/scratchpad")
VARIANTS = {"B": ("lip_paper.txt", "state/lip_paper"), "C": ("lip_long.txt", "state/lip_long"),
            "G": ("lip_grammy.txt", "state/lip_grammy")}
RX_Q = re.compile(r"^(\S+) QUOTE (\S+) ")
RX_F = re.compile(r"^(\S+) FILL (\S+) (YES|NO) bid (\S+) @ (\S+) \(position")
RX_S = re.compile(r"^(\S+) summary (\{.*\})\s*$")


def parse(path):
    quotes, fills, summ = [], defaultdict(list), []
    for line in open(path, errors="replace"):
        if m := RX_Q.match(line):
            quotes.append((m.group(1), m.group(2)))
        elif m := RX_F.match(line):
            fills[m.group(2)].append((m.group(1), m.group(3).lower(), float(m.group(4)), float(m.group(5))))
        elif m := RX_S.match(line):
            try:
                summ.append((m.group(1), json.loads(m.group(2))["rewards_usd"]))
            except (ValueError, KeyError):
                pass
    return quotes, fills, summ


def plan(name):
    logf, sdir = VARIANTS[name]
    quotes, fills, summ = parse(LOGDIR / logf)
    st = json.loads((Path(sdir) / "state.json").read_text())
    seen, repicks = {}, []
    for t, tk in quotes:
        if tk in seen:
            repicks.append((tk, seen[tk], t))
        seen[tk] = t
    past = {}
    for tk, t0, t1 in repicks:
        fs = [x for x in fills.get(tk, []) if t0 <= x[0] < t1]
        cur = st["markets"].get(tk) or {}
        rec = dict(active=False, ticker=tk, series=cur.get("series"), title=cur.get("title"), yes_sub=cur.get("yes_sub"),
                   target=cur.get("target"), df=cur.get("df"), per_s=0.0, prog_end=None, close_ts=cur.get("close_ts"),
                   ranges=cur.get("ranges"), picked=t0, census_ours_per_day=None, census_capital=None, reward=0.0,
                   reads=0, snap_sum=0.0, reconstructed=f"from log, erased by re-pick at {t1}",
                   sides={s: dict(filled=sum(q for _, sd, q, _ in fs if sd == s),
                                  cost=round(sum(q * p for _, sd, q, p in fs if sd == s), 6), order=None) for s in ("yes", "no")})
        past[tk] = rec
    # erased reward: summaries around each re-pick time (re-picks of one variant fall in one minute)
    adj, notes = 0.0, []
    sec = lambda t: datetime.fromisoformat(t).timestamp()
    for i in sorted({max(k for k, (t, _) in enumerate(summ) if sec(t) < sec(t1)) for _, _, t1 in repicks}):
        (ta, ra), (tb, rb) = summ[i], summ[i + 1]
        rates = [(summ[k + 1][1] - summ[k][1]) / (sec(summ[k + 1][0]) - sec(summ[k][0]))
                 for k in (i - 1, i + 1) if 0 <= k and k + 1 < len(summ) and sec(summ[k + 1][0]) > sec(summ[k][0])]
        acc = (sum(rates) / len(rates) if rates else 0.0) * (sec(tb) - sec(ta))
        e = ra - rb + acc
        adj += e
        notes.append(f"re-pick between summaries {ta} ({ra:.2f}) and {tb} ({rb:.2f}): others' accrual ~{acc:.2f}, erased ~{e:.2f}")
    return st, past, adj, notes, repicks


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--only", default="BCG")
    a = ap.parse_args(argv)
    for name in a.only:
        st, past, adj, notes, repicks = plan(name)
        if st.get("repaired"):
            print(f"{name}: already repaired ({st['repaired']})")
            continue
        cost = sum(r["sides"][s]["cost"] for r in past.values() for s in ("yes", "no"))
        withf = {tk: r for tk, r in past.items() if r["sides"]["yes"]["filled"] or r["sides"]["no"]["filled"]}
        print(f"{name}: {len(repicks)} re-picks, {len(withf)} with fills, inventory cost ${cost:.2f}, reward adjust ${adj:.2f}")
        for n in notes:
            print("   ", n)
        for tk, r in withf.items():
            print(f"    {tk}: YES {r['sides']['yes']['filled']:.0f} (${r['sides']['yes']['cost']:.2f}), "
                  f"NO {r['sides']['no']['filled']:.0f} (${r['sides']['no']['cost']:.2f})")
        if a.apply:
            pst = st.setdefault("past", {})
            for tk, r in past.items():
                k = 1 + sum(1 for x in pst if x.rsplit("#", 1)[0] == tk)
                pst[f"{tk}#{k}"] = r
            st["reward_adjust"] = round(st.get("reward_adjust", 0.0) + adj, 2)
            st["repaired"] = "kbot.lip_repair: " + "; ".join(notes)
            (Path(VARIANTS[name][1]) / "state.json").write_text(json.dumps(st, indent=1))
            print(f"    written {VARIANTS[name][1]}/state.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
