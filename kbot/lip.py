"""Kalshi liquidity-incentive capture: census and forward paper test.

Declared 2026-12-05, before any census or paper result was looked at.

Kalshi pays a reward pool per market ("Liquidity Incentive Program", rules in
the exchange notice "Liquidity Incentive Program - July 30, 2026 Modification",
in force until Jan 1 2027 unless renewed). The live programs come from the
public endpoint `incentive_programs`: market, start, end, period_reward (in
1/10,000 of a dollar), target_size_fp, discount_factor_bps. Every program live
on Dec 5 2026 has Target Size 1,000 and Discount Factor 0.5. Scoring, from the
notice:
* once a second, at a random time, the book is read; per side (YES bids, and NO
  bids = YES asks), walk down from the best bid adding whole price levels until
  the size reaches the Target Size; the Reference Price is the first level
  where the running size reaches 1/5 of the Target Size; if the side never
  reaches the Target Size the snapshot is excluded (both sides must reach it);
* each qualifying bid scores DF^N x size, N = ticks below the Reference Price
  (0 at or above it); a user's snapshot score is their share of the YES-side
  total plus their share of the NO-side total (so it is at most 2);
* payout = the user's share of all snapshot scores x reward x (non-excluded /
  all snapshots) = the average over ALL snapshots of (snapshot score / 2) x reward;
  under $1 is not paid. Eligible: all members except customers of an IB/FCM.

The question: does the reward a resting order earns beat what it loses to the
traders who fill it (adverse selection)? Paper only: nothing is sent.

A. `census` (descriptive, one pass over every live program's book): per
   market, whether the book now meets the Target Size on both sides, the
   current qualifying score per side, and for a hypothetical order of Target
   Size contracts on EACH side, placed at that side's Reference Price (or, if
   the side has under 1/5 of the Target Size, at its lowest bid, or 1c with no
   bids): our snapshot score, the reward per day it would earn if the book
   stayed as it is, the capital (size x price on both sides), and how far the
   placement is below the best bid. Output reports/lip_census.json.
   Ticks come from each market's price_ranges.

B. `paper` (forward test; the rules below are fixed now and not tuned later):
   * every 2-hour run starts a census (in a thread, quoting goes on); the quoted set is the 20 markets
     with the highest census reward per day per dollar of capital, among
     markets whose series has no maker fee (fee_type without "maker"), that
     close more than 6 hours later and whose live program has at least 2 hours
     left; markets already quoted stay quoted while their program is live;
   * every 60 s, per quoted market and side: read the book and the trades since
     the last read; our resting order is Target Size contracts at the side's
     Reference Price computed WITHOUT our order; if that price changed, the
     order is cancelled and re-placed at the back of the new level's queue;
   * fills from the tape, our order at the back of its level's queue: a trade
     through our price (YES bid p filled by a NO taker at YES price < p; NO bid
     q filled by a YES taker at YES price > 1 - q) fills the rest of our order;
     a trade at our price first uses up the size that was ahead of us when we
     joined, then fills us; fills are at our limit price, no maker fee;
   * filled contracts are held to settlement; a side stops quoting once its
     filled position reaches 2 x Target Size;
   * reward credited per 60 s read: (our snapshot score / 2) x reward per
     second x 60, with our order added to the book read (our order counts
     toward the Target Size, so a thin book becomes non-excluded);
   * report: rewards, settled inventory P&L, open inventory at the last mid,
     capital, per market and in total. Success needs rewards + inventory P&L
     > 0 over at least 14 days and at least 30 settled markets with fills.
E. (added 2026-12-06, before any E result) the same paper rules on deadline
   markets only, NO side only: markets whose yes_sub_title kalshi_nothing
   reads as "Before <date>" at least 7 days ahead, YES mid 2-60c in the
   census, quoting a NO bid at the NO side's Reference Price and never a YES
   bid (so at most half the snapshot score). It joins the long-dated reward
   result (lip_markout) with the deadline-NO edge (kalshi_nothing): fills are
   NO contracts, the side history says is overpriced least. Census read from
   the shared census file. `--deadline-only --sides no --state state/lip_deadline`.
F. (added 2026-12-06, before any F result) variant B's rules on YouTube-views
   markets only (series KXYTVIEWS*), the top 100 by census ours/day per
   dollar instead of the top 20, both sides, from the shared census file.
   Asks whether B's reward share holds further down the list, where the
   books are deeper and the capital per market larger (the census models
   $1,020/day on $22k for the top 100 vs $214/day on $500 for the top 20).
   `--series-prefix KXYTVIEWS --max-markets 100 --state state/lip_youtube`.
G. (added 2026-12-07, before any G result) variant F's rules on the Grammy
   series only (KXGRAMMY, the one series that passed `lip_series touch`:
   29 events, net +$2.6k, t 2.64, both halves up; 1 pass among 17 scored
   series, so it may be chance), top 100 by census ours/day per dollar, both
   sides. These markets settle after the ceremony (Feb 2027), so like C the
   test reads rewards and inventory marked at the mid. Success: rewards +
   marked inventory > 0 after 14 days with fills in at least 10 markets.
   `--series-prefix KXGRAMMY --max-markets 100 --state state/lip_grammy`.
H. (added 2026-12-09 10:16 UTC, before any H result) cheap side only, every series:
   the Dec 9 census has no market where both sides sit at 3c or less, but 1,833
   markets where one side's Reference Price is 1-3c, half of whose pools is
   $16.8k/day. B's quoting, fill and reward rules, except that a market is
   quoted only on its sides whose census placement price is at most 3c
   (`--max-ref 0.03`); at each read a side whose placement has risen above 3c is
   cancelled and earns nothing until it comes back. Top 100 by census reward on
   those sides per dollar ((reward/day x share / 2) / (price x Target Size)),
   both sides allowed when both are cheap. Fills are long shots bought at 1-3c
   (makers buying under 20c gained in lip_hist; takers selling them are mostly
   buying the 97-99c favourite). Settled inventory P&L counts as it settles;
   open inventory is marked at our side's best bid when only one side is
   quoted (the other side's book is not kept), as in E. Success: rewards + settled + marked
   inventory P&L > 0 after 14 days, fills in at least 20 markets, and still > 0
   without the best market. `--max-ref 0.03 --max-markets 100 --state state/lip_cheap`.
   Known limits: one read a minute stands in for one a second; a real 1,000-lot
   at the reference price would change other traders' behaviour; queue
   position is approximate.

C. `paper --state state/lip_long --min-close-days 30 --census-file reports/lip_census.json`
   (declared 2026-12-05 after the long-dated markout test, kbot.lip_markout, passed;
   rules fixed now): the same quoting, fill and reward rules as B, but only markets
   that close more than 30 days later; no census of its own (it reads the file the
   B run writes, whenever that file changes); 20 markets by census reward per day
   per dollar of capital. These markets will not settle during the test, so
   inventory is marked at the mid of the last book read (YES best bid and 1 - NO
   best bid). Success needs rewards + marked inventory P&L > 0 after at least 14
   days with fills in at least 10 markets, and still > 0 without the best market.

Deviation (2026-12-07 22:50 UTC): every census from 11:02 to 22:35 UTC on Dec 7
failed (TypeError) because lip_series had overwritten the shared fee cache
data/lip/series_fees.json with bare fee-type strings. B quoted its existing set and
C, E, F and G read the 09:33 census until a manual census at ~22:50. Fixed in code
only (lip_series now writes series_fee_types.json; Fees.get refetches any non-dict
entry); no rule changed.

Fix (found 2026-12-09 ~10:25 UTC, while declaring H): Kalshi excludes a snapshot
unless BOTH sides reach the Target Size, but paper_cycle only checked the sides we
quote. That overstates rewards when a side we do not quote (E's YES side, H's
expensive side) or a side that stopped quoting after a 2 x Target fill is thinner
than 1,000 contracts. From 10:23 UTC every read checks both sides (with our orders
where we have them) and credits nothing when either falls short; each variant gets
it at its next restart (H restarted from empty state, having run 6 minutes; H's
picks also require the side it does not quote to meet the Target Size now, in
the census). Size of the error at the fix, one book read per active market: B 0
of 20 markets excluded, C 0 of 20, F 1 of 100 ($3 of its $325 active reward), G
0 of 100, E 1 of 20 ($2 of $135). Sides stopped at 2 x Target: B 3, C 9, F 1,
E 4. Past rewards are not recomputed (the books of past reads were not kept).

Bug fix (found 2026-12-09 ~06:55 UTC, while checking daily reward totals): when a
market's program ended and Kalshi started a new program on the same market, `pick`
quoted it again and REPLACED its record, erasing that record's modeled reward and its
filled inventory from the books. Hit: B (3 records, Dec 9 05:58 UTC: ~$95 of reward,
$244 of inventory: 403 YES @ 55c, 50 YES @ 45c), C (1 record, Dec 7 05:38: ~$16,
1,000 NO @ 51c), G (93 records, Dec 9 05:57-05:58: ~$263, 5,060 NO costing $3,075);
E and F never re-picked a market. Fixed: `pick` now moves the old record to
state["past"], which `settle` and `report` include (marked at the live record's last
book). The erased records were rebuilt from each run's log by kbot.lip_repair (fills
exactly; the reward, not logged per market, as one estimated adjustment) and written
while those runs were stopped. No quoting, fill or reward rule changed.

  python -m kbot.lip census
  python -m kbot.lip paper --minutes 115
  python -m kbot.lip paper --minutes 115 --state state/lip_long --min-close-days 30 --census-file reports/lip_census.json
"""
from __future__ import annotations

import argparse
import gzip
import json
import math
import threading
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

from .all_mass import Slow
from .weather_data import f

DATA = Path("data/lip")
STATE = Path("state/lip_paper")
REPORT = Path("reports/lip_census.json")
EPS = 1e-9


def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def ts(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()


# ---------------------------------------------------------------- programs, markets
def live_programs(cl, tnow):
    out, cursor = [], None
    while True:
        p = {"status": "active", "limit": 1000}
        if cursor:
            p["cursor"] = cursor
        d = cl.get("incentive_programs", p) or {}
        out += d.get("incentive_programs") or []
        cursor = d.get("next_cursor") or d.get("cursor")
        if not cursor or not d.get("incentive_programs"):
            break
    live = [o for o in out if o.get("incentive_type") == "liquidity" and ts(o["start_date"]) <= tnow < ts(o["end_date"])]
    by_m = defaultdict(list)
    for o in live:
        by_m[o["market_ticker"]].append(dict(
            id=o["id"], series=o["series_ticker"], event=o["event_ticker"], start=ts(o["start_date"]), end=ts(o["end_date"]),
            reward=o["period_reward"] / 1e4, per_s=o["period_reward"] / 1e4 / (ts(o["end_date"]) - ts(o["start_date"])),
            target=float(o["target_size_fp"]), df=o["discount_factor_bps"] / 1e4, kind=o.get("incentive_description")))
    return len(out), by_m


def market_info(cl, tickers):
    info = {}
    tickers = list(tickers)
    for i in range(0, len(tickers), 100):
        d = cl.get("markets", {"tickers": ",".join(tickers[i:i + 100]), "limit": 100}) or {}
        for m in d.get("markets") or []:
            info[m["ticker"]] = dict(status=m.get("status"), close_ts=ts(m["close_time"]), ranges=m.get("price_ranges") or
                                     [dict(start="0", end="1", step="0.01")], title=m.get("title"),
                                     yes_sub=m.get("yes_sub_title"), vol24=f(m.get("volume_24h_fp")) or 0.0,
                                     oi=f(m.get("open_interest_fp")) or 0.0)
    return info


class Fees:
    def __init__(self, cl):
        self.cl, self.p = cl, DATA / "series_fees.json"
        self.c = json.loads(self.p.read_text()) if self.p.exists() else {}

    def get(self, s):
        if not isinstance(self.c.get(s), dict):    # missing, or a bare fee-type string left by an old lip_series run
            d = (self.cl.get(f"series/{s}", {}) or {}).get("series") or {}
            self.c[s] = dict(fee_type=d.get("fee_type"), mult=d.get("fee_multiplier"), category=d.get("category"))
            DATA.mkdir(parents=True, exist_ok=True)
            self.p.write_text(json.dumps(self.c))
        return self.c[s]


def ticks_between(hi, lo, ranges):
    """Number of price ticks from lo up to hi (hi >= lo), using the market's price_ranges."""
    if hi <= lo + EPS:
        return 0
    n = 0.0
    for r in ranges:
        a, b, st = float(r["start"]), float(r["end"]), float(r["step"])
        x, y = max(a, lo), min(b, hi)
        if y > x + EPS:
            n += (y - x) / st
    return int(round(n))


# ---------------------------------------------------------------- scoring
def side_levels(book, side):
    """Bids on one side as [(price, size)] best first. side 'yes' -> YES bids; 'no' -> NO bids."""
    o = book.get("orderbook_fp") or book.get("orderbook") or {}
    lv = o.get(f"{side}_dollars") or []
    return sorted(((float(p), float(q)) for p, q in lv if float(q) > 0), key=lambda x: -x[0])


def score_side(levels, target, df, ranges, ours=None):
    """Kalshi's per-side qualifying walk. levels best first; ours = (price, size) added at the back of its level.
    Returns dict(ok, ref, total, our_score)."""
    lv = defaultdict(float)
    for p, q in levels:
        lv[round(p, 4)] += q
    if ours:
        lv[round(ours[0], 4)] += ours[1]
    run, ref, qual = 0.0, None, []
    for p in sorted(lv, reverse=True):
        run += lv[p]
        qual.append(p)
        if ref is None and run >= target / 5 - EPS:
            ref = p
        if run >= target - EPS:
            break
    else:
        return dict(ok=False, ref=ref, total=0.0, our_score=0.0)
    w = {p: df ** ticks_between(ref, p, ranges) for p in qual}
    total = sum(lv[p] * w[p] for p in qual)
    mine = ours[1] * w[round(ours[0], 4)] if ours and round(ours[0], 4) in w else 0.0
    return dict(ok=True, ref=ref, total=total, our_score=mine)


def placement(levels, target):
    """Reference price of the book without us; if the side has under 1/5 target, its lowest bid; 1c if empty."""
    run = 0.0
    for p, q in levels:
        run += q
        if run >= target / 5 - EPS:
            return p
    return levels[-1][0] if levels else 0.01


def evaluate(book, prog, ranges):
    target, df = prog["target"], prog["df"]
    out = dict()
    snap = 0.0
    cap = 0.0
    for side in ("yes", "no"):
        lv = side_levels(book, side)
        base = score_side(lv, target, df, ranges)
        px = placement(lv, target)
        with_us = score_side(lv, target, df, ranges, ours=(px, target))
        share = with_us["our_score"] / with_us["total"] if with_us["ok"] and with_us["total"] > 0 else 0.0
        snap += share
        cap += target * px
        out[side] = dict(best=lv[0][0] if lv else None, depth=sum(q for _, q in lv), ok_now=base["ok"], ref_now=base["ref"],
                         score_now=round(base["total"], 2), place=px, below_best_c=round(100 * ((lv[0][0] if lv else px) - px), 2),
                         share=round(share, 4))
    best_y, best_n = out["yes"]["best"], out["no"]["best"]
    out.update(snap=round(snap, 4), capital=round(cap, 2), crossed=(best_y is not None and best_n is not None and best_y + best_n >= 1),
               spread_c=None if best_y is None or best_n is None else round(100 * (1 - best_n - best_y), 2))
    return out


# ---------------------------------------------------------------- census
def census(cl, log, write=True):
    tnow = time.time()
    n_all, by_m = live_programs(cl, tnow)
    info = market_info(cl, by_m)
    fees = Fees(cl)
    rows = []
    for i, (tk, progs) in enumerate(sorted(by_m.items())):
        mi = info.get(tk)
        if not mi or mi["status"] not in ("active", "open"):
            continue
        book = cl.get(f"markets/{tk}/orderbook", {}) or {}
        per_s = sum(p["per_s"] for p in progs)
        pr = max(progs, key=lambda p: p["per_s"])
        ev = evaluate(book, pr, mi["ranges"])
        fe = fees.get(pr["series"])
        rows.append(dict(ticker=tk, series=pr["series"], title=mi["title"], yes_sub=mi["yes_sub"], category=fe["category"],
                         fee_type=fe["fee_type"], programs=len(progs), kind=pr["kind"], reward_per_day=round(per_s * 86400, 2),
                         prog_end=max(p["end"] for p in progs), close_ts=mi["close_ts"], target=pr["target"], df=pr["df"],
                         vol24=mi["vol24"], oi=mi["oi"],
                         ours_per_day=round(ev["snap"] / 2 * per_s * 86400, 2), **ev))
        if (i + 1) % 500 == 0:
            log(f"census: {i + 1}/{len(by_m)} books")
    if write:
        REPORT.parent.mkdir(parents=True, exist_ok=True)
        REPORT.write_text(json.dumps(dict(ts=int(tnow), programs_listed=n_all, live_markets=len(by_m), rows=rows)))
        DATA.mkdir(parents=True, exist_ok=True)
        with gzip.open(DATA / f"census_{int(tnow)}.json.gz", "wt") as fh:
            json.dump(rows, fh)
    return rows


def summarize(rows):
    both_ok = sum(1 for r in rows if r["yes"]["ok_now"] and r["no"]["ok_now"])
    tot = sum(r["reward_per_day"] for r in rows)
    paid_now = sum(r["reward_per_day"] for r in rows if r["yes"]["ok_now"] and r["no"]["ok_now"])
    ours = sum(r["ours_per_day"] for r in rows)
    cap = sum(r["capital"] for r in rows)
    return dict(markets=len(rows), reward_per_day=round(tot), markets_paying_now=both_ok, reward_paying_now=round(paid_now),
                ours_if_book_static_per_day=round(ours), capital_all=round(cap))


# ---------------------------------------------------------------- paper
MIN_CLOSE_S = 6 * 3600                         # variant C raises this to 30 days


DEADLINE_ONLY = False
SIDES = ("yes", "no")
SERIES_PREFIX = ""
MAX_MARKETS = 20
MAX_REF = None                                 # variant H: quote only sides placed at or below this price


def cheap_sides(r):
    ss = [s for s in SIDES if (r.get(s) or {}).get("place") is not None and r[s]["place"] <= MAX_REF + EPS]
    # a side we do not quote must reach the Target Size by itself, or every snapshot is excluded
    if any(not (r.get(o) or {}).get("ok_now") for o in ("yes", "no") if o not in ss):
        return []
    return ss


def rank_value(r):
    if MAX_REF is None:
        return r["ours_per_day"] / r["capital"]
    ss = cheap_sides(r)
    ours = sum(r["reward_per_day"] * r[s]["share"] / 2 for s in ss)
    cap = sum(r[s]["place"] * r["target"] for s in ss)
    return ours / cap if cap > 0 else 0.0


def deadline_ok(r, tnow):
    from .kalshi_nothing import deadline
    dl = deadline(r.get("yes_sub") or "")
    if not dl or dl < tnow + 7 * 86400:
        return False
    yb, nb = (r.get("yes") or {}).get("best"), (r.get("no") or {}).get("best")
    if yb is None or nb is None:
        return False
    mid = (yb + 1 - nb) / 2
    return 0.02 <= mid <= 0.60


def eligible(r, tnow):
    return ("maker" not in str(r.get("fee_type") or "")) and r["close_ts"] > tnow + MIN_CLOSE_S and r["prog_end"] > tnow + 2 * 3600 \
        and r["capital"] > 0 and not r["crossed"] and (not DEADLINE_ONLY or deadline_ok(r, tnow)) \
        and str(r.get("series") or "").startswith(SERIES_PREFIX) and (MAX_REF is None or bool(cheap_sides(r)))


def load_state():
    STATE.mkdir(parents=True, exist_ok=True)
    p = STATE / "state.json"
    return json.loads(p.read_text()) if p.exists() else dict(markets={}, started=now_iso())


def save_state(st):
    (STATE / "state.json").write_text(json.dumps(st, indent=1))


def fills_from_trades(order, trades, side):
    """Apply trades (oldest first) to our resting order. Returns contracts filled."""
    p, filled = order["price"], 0.0
    for t in trades:
        yp, n, tk = f(t.get("yes_price_dollars")), f(t.get("count_fp")) or 0.0, t.get("taker_side")
        if yp is None or n <= 0 or order["left"] <= 0:
            continue
        if side == "yes" and tk == "no":
            px = yp                            # taker sold YES into the YES bids at yp
        elif side == "no" and tk == "yes":
            px = round(1 - yp, 4)              # taker bought YES = sold NO into the NO bids at 1 - yp
        else:
            continue
        if px < p - EPS:                       # traded through our level: the rest of our order fills
            q = order["left"]
        elif abs(px - p) < EPS:
            order["ahead"] -= n
            q = min(order["left"], max(0.0, -order["ahead"]))
            order["ahead"] = max(0.0, order["ahead"])
        else:
            continue
        order["left"] -= q
        filled += q
    return filled


def paper_cycle(cl, st, info_cache, log):
    tnow = time.time()
    for tk, mk in st["markets"].items():
        if not mk.get("active"):
            continue
        if mk["prog_end"] <= tnow or mk["close_ts"] <= tnow:
            mk["active"] = False
            continue
        book = cl.get(f"markets/{tk}/orderbook", {}) or {}
        since = int(mk.get("last_read", tnow - 60))
        tr = (cl.get("markets/trades", {"ticker": tk, "min_ts": since, "limit": 1000}) or {}).get("trades") or []
        tr = sorted(tr, key=lambda t: t.get("created_time", ""))
        ranges = mk["ranges"]
        snap = 0.0
        for side in (mk.get("quote_sides") or SIDES):
            sd = mk["sides"][side]
            o = sd.get("order")
            if o:
                q = fills_from_trades(o, tr, side)
                if q > 0:
                    sd["filled"] += q
                    sd["cost"] += q * o["price"]
                    log(f"FILL {tk} {side.upper()} bid {q:.0f} @ {o['price']:.3f} (position {sd['filled']:.0f})")
            lv = side_levels(book, side)
            if sd["filled"] >= 2 * mk["target"] - EPS:
                sd["order"] = None
                continue
            px = placement(lv, mk["target"])
            size = mk["target"]
            if MAX_REF is not None and px > MAX_REF + EPS:    # variant H: the side is no longer cheap
                sd["order"] = None
                sd["last_best"] = lv[0][0] if lv else None
                continue
            if not o or abs(o["price"] - px) > EPS or o["left"] <= 0:
                ahead = sum(q for p, q in lv if abs(p - px) < EPS)
                sd["order"] = o = dict(price=px, left=size, ahead=ahead, placed=int(tnow))
                sd["replaced"] = sd.get("replaced", 0) + 1
            # book as Kalshi sees it with our remaining order added
            sc = score_side(lv, mk["target"], mk["df"], ranges, ours=(o["price"], o["left"]) if o["left"] > 0 else None)
            snap += sc["our_score"] / sc["total"] if sc["ok"] and sc["total"] > 0 else 0.0
            sd["last_best"] = lv[0][0] if lv else None
        # Kalshi excludes a snapshot unless BOTH sides reach the Target Size (fix of 2026-12-09, see docstring)
        both_ok = True
        for side in ("yes", "no"):
            o = mk["sides"][side].get("order") if side in (mk.get("quote_sides") or SIDES) else None
            ours = (o["price"], o["left"]) if o and o["left"] > 0 else None
            if not score_side(side_levels(book, side), mk["target"], mk["df"], ranges, ours=ours)["ok"]:
                both_ok = False
        if not both_ok:
            snap = 0.0
            mk["excluded"] = mk.get("excluded", 0) + 1
        dt = min(120.0, tnow - mk.get("last_read", tnow - 60))
        mk["reward"] += snap / 2 * mk["per_s"] * dt
        mk["reads"] += 1
        mk["snap_sum"] += snap
        mk["last_read"] = tnow


def records(st):
    """(market ticker, record) for current records and archived ones (see pick)."""
    out = list(st["markets"].items())
    out += [(mk.get("ticker") or key.rsplit("#", 1)[0], mk) for key, mk in st.get("past", {}).items()]
    return out


def settle(cl, st, log):
    for tk, mk in records(st):
        if mk.get("result") or mk["close_ts"] > time.time():
            continue
        if not any(mk["sides"][s]["filled"] for s in ("yes", "no")):
            if not mk.get("active"):
                mk["result"] = "no_fills"
            continue
        m = (cl.get(f"markets/{tk}", {}) or {}).get("market") or {}
        if m.get("result") in ("yes", "no"):
            mk["result"] = m["result"]
            y, n = mk["sides"]["yes"], mk["sides"]["no"]
            mk["inv_pnl"] = round((y["filled"] if m["result"] == "yes" else 0) + (n["filled"] if m["result"] == "no" else 0)
                                  - y["cost"] - n["cost"], 2)
            log(f"SETTLED {tk}: {m['result']}; inventory {mk['inv_pnl']:+.2f}, rewards {mk['reward']:+.2f}")


def report(st):
    ms = [mk for _, mk in records(st)]
    rew = sum(m["reward"] for m in ms) + st.get("reward_adjust", 0.0)
    settled = [m for m in ms if m.get("inv_pnl") is not None]
    inv = sum(m["inv_pnl"] for m in settled)
    open_cost = sum(m["sides"][s]["cost"] for m in ms if m.get("inv_pnl") is None for s in ("yes", "no"))
    mtm = 0.0                                  # open inventory at the mid of the last book read
    for tk, m in records(st):
        if m.get("inv_pnl") is not None:
            continue
        y, n = m["sides"]["yes"], m["sides"]["no"]
        if not (y["filled"] or n["filled"]):
            continue
        cur = st["markets"].get(tk) if not m.get("active") else None   # an archived record: the live record's last book
        src = cur if cur is not None and cur is not m else m
        yb, nb = src["sides"]["yes"].get("last_best"), src["sides"]["no"].get("last_best")
        mid = (yb + 1 - nb) / 2 if yb is not None and nb is not None else (yb if nb is None else 1 - nb)
        if mid is not None:
            mtm += y["filled"] * mid + n["filled"] * (1 - mid) - y["cost"] - n["cost"]
    summ = dict(updated=now_iso(), started=st.get("started"), markets=len(st["markets"]),
                active=sum(1 for m in ms if m.get("active")), rewards_usd=round(rew, 2),
                settled_with_fills=len(settled), settled_inventory_pnl_usd=round(inv, 2),
                open_inventory_cost_usd=round(open_cost, 2), open_inventory_marked_pnl_usd=round(mtm, 2),
                fills=sum(1 for m in ms for s in ("yes", "no") if m["sides"][s]["filled"] > 0),
                archived=len(st.get("past", {})), reward_adjust_usd=round(st.get("reward_adjust", 0.0), 2))
    (STATE / "summary.json").write_text(json.dumps(summ, indent=1))
    return summ


def pick(cl, st, rows, log):
    tnow = time.time()
    log(f"census: {json.dumps(summarize(rows))}")
    active = [tk for tk, m in st["markets"].items() if m.get("active")]
    cand = sorted((r for r in rows if eligible(r, tnow) and r["ticker"] not in active),
                  key=lambda r: -rank_value(r))
    for r in cand[:max(0, MAX_MARKETS - len(active))]:
        mi = (cl.get(f"markets/{r['ticker']}", {}) or {}).get("market") or {}
        old = st["markets"].get(r["ticker"])
        if old is not None:                    # a new program on a market quoted before: keep the old record
            past = st.setdefault("past", {})
            k = 1 + sum(1 for x in past if x.rsplit("#", 1)[0] == r["ticker"])
            old.update(active=False, ticker=r["ticker"])
            past[f"{r['ticker']}#{k}"] = old
            log(f"ARCHIVE {r['ticker']} as #{k}: reward {old['reward']:+.2f}, "
                f"filled {old['sides']['yes']['filled']:.0f} YES / {old['sides']['no']['filled']:.0f} NO")
        st["markets"][r["ticker"]] = dict(
            active=True, series=r["series"], title=r["title"], yes_sub=r["yes_sub"], target=r["target"], df=r["df"],
            per_s=r["reward_per_day"] / 86400, prog_end=r["prog_end"], close_ts=r["close_ts"],
            ranges=mi.get("price_ranges") or [dict(start="0", end="1", step="0.01")], picked=now_iso(),
            census_ours_per_day=r["ours_per_day"], census_capital=r["capital"], reward=0.0, reads=0, snap_sum=0.0,
            sides={s: dict(filled=0.0, cost=0.0, order=None) for s in ("yes", "no")})
        if MAX_REF is not None:
            st["markets"][r["ticker"]]["quote_sides"] = cheap_sides(r)
        log(f"QUOTE {r['ticker']} ({r['title']} / {r['yes_sub']}): reward ${r['reward_per_day']:.0f}/day, "
            f"census ours ${r['ours_per_day']:.2f}/day on ${r['capital']:.0f}")


def main(argv=None):
    global STATE, MIN_CLOSE_S, DEADLINE_ONLY, SIDES, SERIES_PREFIX, MAX_MARKETS, MAX_REF
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["census", "paper"])
    ap.add_argument("--minutes", type=float, default=115)
    ap.add_argument("--gap", type=float, default=0.25)
    ap.add_argument("--state", default=str(STATE))
    ap.add_argument("--min-close-days", type=float, default=None)
    ap.add_argument("--census-file", default=None, help="read this census instead of running one (variant C)")
    ap.add_argument("--deadline-only", action="store_true", help="variant E: 'Before <date>' markets, YES mid 2-60c")
    ap.add_argument("--sides", default="yes,no", help="sides to quote, e.g. 'no' (variant E)")
    ap.add_argument("--series-prefix", default="", help="only series starting with this (variant F: KXYTVIEWS)")
    ap.add_argument("--max-markets", type=int, default=20, help="markets quoted at once (variant F: 100)")
    ap.add_argument("--max-ref", type=float, default=None, help="variant H: quote only sides placed at or below this")
    a = ap.parse_args(argv)
    STATE = Path(a.state)
    DEADLINE_ONLY = a.deadline_only
    SIDES = tuple(x for x in a.sides.split(",") if x in ("yes", "no"))
    SERIES_PREFIX, MAX_MARKETS, MAX_REF = a.series_prefix, a.max_markets, a.max_ref
    if a.min_close_days is not None:
        MIN_CLOSE_S = a.min_close_days * 86400
    log = lambda s: print(f"{now_iso()} {s}", flush=True)
    cl = Slow(a.gap)
    if a.cmd == "census":
        rows = census(cl, log)
        log(json.dumps(summarize(rows)))
        return
    st = load_state()
    end = time.time() + a.minutes * 60
    box = {}                                   # the census runs in a thread on its own client; quoting goes on meanwhile
    def run_census():
        try:
            box["rows"] = census(Slow(a.gap), log)
        except Exception as e:                    # quoting goes on with the markets already picked
            log(f"census error: {e!r}")
    seen_mtime = [0.0]
    def read_census():                         # variant C: someone else's census file, read when it changes
        try:
            mt = Path(a.census_file).stat().st_mtime
            if mt > seen_mtime[0]:
                box["rows"] = json.loads(Path(a.census_file).read_text())["rows"]
                seen_mtime[0] = mt
        except (OSError, ValueError, KeyError) as e:
            log(f"census file not read: {e!r}")
    if a.census_file:
        read_census()
    else:
        threading.Thread(target=run_census, daemon=True).start()
    while time.time() < end:
        t0 = time.time()
        if a.census_file:
            read_census()
        if "rows" in box:
            pick(cl, st, box.pop("rows"), log)
        try:
            paper_cycle(cl, st, {}, log)
            settle(cl, st, log)
        except Exception as e:
            log(f"cycle error: {e!r}")
        save_state(st)
        summ = report(st)
        if int(t0) % 900 < 60:
            log(f"summary {json.dumps(summ)}")
        time.sleep(max(1.0, 60 - (time.time() - t0)))
    log(f"summary {json.dumps(report(st))}")


if __name__ == "__main__":
    main()
