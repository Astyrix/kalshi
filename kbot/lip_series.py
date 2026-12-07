"""Deep resting orders beyond YouTube: do fills eat the liquidity reward in the other big-reward series?

Declared 2026-12-07 10:40 UTC, before any trade or result of these markets was
downloaded or looked at for this question.

Why: `lip_deep` passed for YouTube-views markets (fills cost 9.7% of the reward)
and variants B and F quote them on paper. Most of the reward on offer now is in
other series: in the Dec 7 09:33 UTC census the top non-YouTube series carry
about $15k a day of modeled reward for us. Whether 1c bids there survive their
fills is untested. Several of these settle on a news event (an award
announcement, a weekly ship count, a CPI print), so the sweep at the end could
cost much more than in YouTube markets.

Universe (fixed now): the 30 series with the most modeled reward for us
(`ours_per_day`) in that census, YouTube-views series excluded (already
tested), minus KXCPIYOY (its fee type charges makers, and the paper bot skips
such series). The 29 series and their census reward shares are frozen in
SERIES below. Markets: every market of these series with at least one finished
(paid_out) liquidity program in data/lip/past_programs.json.gz that settled yes
or no, excluding markets whose trades kbot.lip_hist fetched (they fed the
markout test). No cap. Any series whose fee type turns out to charge makers is
dropped and reported. Known prior contact: `kalshi_rt` used Rotten Tomatoes
(KXRT) prices for a taker test of score drift; it never looked at fills of
resting orders or at rewards.

Method (identical to `lip_deep`, imported from it): quoting windows (a program
period counts if at its start the market closes more than 6 h later and it
lasts at least 2 h; we quote from its start to its end or the close); a YES bid
at P and a NO bid at P of Target Size each, a side stops at 2 x Target filled;
fill models "queue-first" (every taker contract at or through our price fills
us) and "through-only"; fill P&L 1 - P if the market settled on our side, else
-P; reward = period_reward x our quoting share of the period. Trades from
`markets/trades`, plus `historical/trades` for anything before Kalshi's archive
cutoff, merged as in `lip_deep`. Market metadata from `markets`, and from
`historical/markets` for tickers `markets` does not return.

Reward share: s = min(0.5, the series' census share), where census share =
sum(ours_per_day) / sum(reward_per_day) over its census markets (frozen below).
This is the modeled share at today's books, capped at the 0.5 `lip_deep` assumed.

Pre-declared outputs (reports/lip_series.json), per series and pooled, for P =
1c, 2c, 3c x both fill models: markets, events, markets with fills, contracts
filled, fill P&L, reward, break-even share (= -fill P&L / reward), net at s,
t over events, halves, the 10 largest event losses.

Verdict rule (fixed now), on P = 1c, queue-first, net per event = s x reward +
fill P&L:
* per series: PASS if the series has at least 10 events, the net sums > 0,
  t >= 2 over events, and both halves (events split at the series' median
  event close) are > 0; otherwise FAIL, or "too few events" under 10;
* pooled: the same rule over the events of all 29 series together (each event
  at its own series' s), halves split at the pooled median close.
Consequence (fixed now): if any series passes, a forward paper variant G quotes
only the passing series (top 100 markets by modeled reward), alongside B-F.
Series that fail are reported as places NOT to rest deep orders.

Correction, then a second test (declared 2026-12-07 10:45 UTC, after the run
above and before any number of the second test was computed). The header said
10:40; the declaration commit 0c7b6ef was made at 10:08 UTC. The run gave
pooled PASS and 16 series PASS, but the rule credits a 1c bid with the census
share s, which the census computes for an order AT the Reference Price. Kalshi
scores a bid DF^N x size with DF 0.5 per tick below that price, so a 1c bid in
a market trading at 30c earns about nothing. The fill cost is small by
construction (a 1c bid loses at most 1c a contract). So the first verdict does
NOT support quoting these series; it only says 1c fills are cheap. The same
simplification sits in `lip_deep` (0.5 share for 1c bids), where it mattered
less because the YouTube books were mostly at 1c then.

Second test, `touch` (rules fixed now): what the paper bot does, quoting at the
touch. Same universe, windows, s and data as above (already downloaded for the
first test; nothing of this question was computed). Per market and side, every
maker contract traded on that side in the windows fills us, first come first
served, until 2 x Target (queue-first: we are always at the front, the most
fills, conservative): YES bid filled by NO takers at the trade's YES price yp,
P&L (1 if yes) - yp; NO bid filled by YES takers at 1 - yp, P&L (1 if no) -
(1 - yp). Once a side reaches 2 x Target it stops quoting, and stops earning:
reward per side = s x 0.5 x the window reward x the part of the window before
that side's cap was reached. Net per event = reward (both sides) + fill P&L.
Verdict rule: as above (per series and pooled; at least 10 events, net > 0,
t >= 2 over events, both halves > 0). Consequence: variant G (forward paper on
the passing series) only if the series passes THIS test. Also reported,
descriptive: maker settlement P&L per contract on each series' windows.

Results (2026-12-07; reports/lip_series.json, reports/lip_series_touch.json):
* `run` (first test, void as explained above): pooled PASS, fills -$15.4k
  against $1.45M of window reward (1.1%), net at s +$396k, t 14.2.
* `touch` (second test): pooled FAIL. 464 events, 8.87M contracts filled,
  fill P&L -$252k, reward credited $214k (the caps cut it from $1.45M), net
  -$38.5k, t -2.13, halves -$42.3k / +$3.8k; makers' settlement P&L -0.88c a
  contract. Only KXGRAMMY passes (29 events, +$2.6k, t 2.64, halves +$1.8k /
  +$0.8k, makers +5.8c a contract), 1 of 17 series with 10+ events. Worst:
  KXRT -$20.4k (t -1.95), KXCRITICSCHOICENOM -$13.1k, KXTRUMPACT -$12.9k.
  Consequence applied: variant G (lip.py) quotes KXGRAMMY on paper.
  Deviation: none in the rules; "events" in the first run's printed brief
  were market counts (the JSON has the right fields).

Third test, `touch-yt` (declared 2026-12-07 11:10 UTC, before it was computed):
the `touch` rules on the YouTube-views markets of `lip_deep` (its universe, its
downloaded trades and archive backfill), since variants B and F also quote at
the touch. Share s = min(0.5, census share) with the same Dec 7 09:33 census:
KXYTVIEWSW 0.816 -> 0.5, KXYTVIEWSHIGH 0.555 -> 0.5, series not in the census
(KXYTVIEWSD, KXYTVIEWS) 0.5. Verdict rule as `touch`, pooled over YouTube
events (and per series, reported). It changes nothing in B or F (declared
forward tests); it says whether their quoting has history on its side.
Result (reports/lip_series_touch_yt.json): FAIL, narrowly. 204 events, 4.18M
contracts filled, fill P&L -$102.6k, reward credited $123.1k (of $274.6k in
the windows), net +$20.5k, t 1.92 (rule needs 2), halves +$6.0k / +$14.5k;
makers -2.1c a contract. KXYTVIEWSW +$11.1k (t 1.21), KXYTVIEWSHIGH +$9.4k
(t 1.75). At the touch the YouTube edge rests on winning about half the
reward; at 1c (lip_deep) it does not.

File note (2026-12-07): the fee types moved from data/lip/series_fees.json, which
lip.py uses as its own dict cache and which this module's meta step had
overwritten, to data/lip/series_fee_types.json (same 29 values, copied over).
No result changes.

  python -m kbot.lip_series meta         # market metadata (one stream)
  python -m kbot.lip_series fetch         # live trades      (stream 1)
  python -m kbot.lip_series backfill      # archived trades  (stream 2, can run beside fetch)
  python -m kbot.lip_series run
  python -m kbot.lip_series touch
  python -m kbot.lip_series touch-yt
"""
from __future__ import annotations

import argparse
import gzip
import json
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

from .all_mass import Slow
from .lip_deep import simulate, tstat, windows
from .lip_hist import cutoff, merge, programs, read_trades as hist_trades, trades, trades_archived, ts
from .weather_data import f

DATA = Path("data/lip")
META = DATA / "series_meta.json"
FEES = DATA / "series_fee_types.json"   # own file: lip.py keeps a dict cache in series_fees.json
OUT = Path("reports/lip_series.json")
SERIES = {  # series: census share (sum ours_per_day / sum reward_per_day, census 2026-12-07 09:33 UTC)
    "KXRT": 0.219, "KXGGNOM": 0.619, "KXHORMUZWEEKLY": 0.286, "KXCRITICSCHOICENOM": 0.703, "KXEOWEEK": 0.471,
    "KXBABELMANDEBWEEKLY": 0.228, "KXSUEZWEEKLY": 0.223, "KXTRUMPPHOTO": 0.434, "KXCPICOREYOY": 0.494,
    "KXRIDEARRAY": 0.665, "KXDELIVARRAY": 0.603, "KXHORMUZMAX": 0.243, "KXAIAPPARRAY": 0.570,
    "KXOPENSOURCESHARE": 0.445, "KXTRUTHSOCIAL": 0.460, "KXHORMUZPEAK": 0.172, "KXHEISMANFINALIST": 0.548,
    "KXGRAMMY": 0.112, "KXPANAMAWEEKLY": 0.128, "KXSTREAMARRAY": 0.717, "KXGPTAPP": 0.638, "KXDASHAPP": 0.675,
    "KXDISNEYAPP": 0.685, "KXTRUMPACT": 0.327, "KXTOURCANCEL": 0.531, "KXUST10AD": 0.438, "KXACTBLUETOP": 0.437,
    "KXNFLNEXTCOACHOUT": 0.477, "KXTRUMPADMINLEAVE": 0.372,
}
PRICES = (0.01, 0.02, 0.03)
MIN_EVENTS = 10
D = 86400


def log(s):
    print(f"{datetime.now(timezone.utc).isoformat(timespec='seconds')} {s}", flush=True)


def universe():
    seen = {r["market"] for r in hist_trades()}
    by_m = defaultdict(list)
    for p in programs():
        if p["series_ticker"] in SERIES and p.get("_status") == "paid_out" and p["market_ticker"] not in seen:
            by_m[p["market_ticker"]].append(p)
    return by_m, len(seen)


def _meta_rows(d):
    out = {}
    for m in (d or {}).get("markets") or []:
        out[m["ticker"]] = dict(result=m.get("result"), status=m.get("status"), close_ts=ts(m["close_time"]),
                                event=m["event_ticker"])
    return out


def meta(gap):
    cl = Slow(gap)
    by_m, n_seen = universe()
    log(f"{len(by_m)} markets with paid-out programs in {len(SERIES)} series, excluding {n_seen} lip_hist markets")
    have = json.loads(META.read_text()) if META.exists() else {}
    todo = [t for t in by_m if t not in have]
    for path in ("markets", "historical/markets"):
        for i in range(0, len(todo), 100):
            have.update(_meta_rows(cl.get(path, {"tickers": ",".join(todo[i:i + 100]), "limit": 100})))
        META.write_text(json.dumps(have))
        todo = [t for t in by_m if t not in have]
        log(f"after {path}: meta {len(have)}, missing {len(todo)}")
    fees = {}
    for s in SERIES:
        d = (cl.get(f"series/{s}", {}) or {}).get("series") or {}
        fees[s] = d.get("fee_type")
    FEES.write_text(json.dumps(fees))
    log(f"fee types {fees}")


def chosen():
    by_m, _ = universe()
    mt = json.loads(META.read_text())
    fees = json.loads(FEES.read_text())
    ok = {s for s in SERIES if "maker" not in str(fees.get(s))}
    out = {}
    for t, ps in by_m.items():
        m = mt.get(t)
        if m and m["result"] in ("yes", "no") and ps[0]["series_ticker"] in ok:
            ws = windows(ps, m["close_ts"])
            if ws:
                out[t] = (ps[0]["series_ticker"], m, ws)
    return out


def read_lines(pattern):
    out = defaultdict(list)
    for fp in sorted(DATA.glob(pattern)):
        try:
            with gzip.open(fp, "rt") as fh:
                for line in fh:
                    try:
                        r = json.loads(line)
                    except ValueError:
                        break
                    out[r["market"]] += r["trades"]  # creates the key even when empty, marking the market done
        except (EOFError, OSError):
            continue
    return out


def _row(x):
    return [x.get("taker_side"), f(x.get("yes_price_dollars")), f(x.get("count_fp")) or 0.0, ts(x["created_time"])]


def _pull(gap, pattern, name, getter, span):
    cl = Slow(gap)
    ch = chosen()
    done = set(read_lines(pattern))
    todo = []
    for t, (s, m, ws) in ch.items():
        if t in done:
            continue
        ab = span(cl, ws)
        if ab:
            todo.append((t, *ab))
    log(f"{name}: {len(ch)} markets in the universe, {len(todo)} to fetch")
    with gzip.open(DATA / pattern.replace("*", str(int(time.time()))), "wt") as fh:
        for i, (t, a, b) in enumerate(todo):
            fh.write(json.dumps(dict(market=t, trades=[_row(x) for x in getter(cl, t, a, b)])) + "\n")
            if (i + 1) % 100 == 0:
                fh.flush()
                log(f"{name} {i + 1}/{len(todo)}")
    log(f"{name} done")


def fetch(gap):
    _pull(gap, "series_trades_*.jsonl.gz", "trades", trades,
          lambda cl, ws: (min(w[0] for w in ws), max(w[1] for w in ws)))


def backfill(gap):
    cut = {}

    def span(cl, ws):
        if "c" not in cut:
            cut["c"] = cutoff(cl)
        a = min(w[0] for w in ws)
        return (a, min(cut["c"] + D, max(w[1] for w in ws))) if a < cut["c"] else None

    _pull(gap, "series_backfill_*.jsonl.gz", "backfill", trades_archived, span)


def block(rows, med):
    """Stats over events for one set of market rows; rows carry their own share s."""
    res = {}
    for P in PRICES:
        for model in ("queue", "through"):
            ev = defaultdict(lambda: dict(rew=0.0, pnl=0.0, s=0.0, close=0.0))
            nf, q = 0, 0.0
            for x in rows:
                pnl, filled = simulate(x["tr"], x["ws"], x["result"], P, model)
                e = ev[x["event"]]
                e["rew"] += x["reward"]
                e["pnl"] += pnl
                e["s"] = x["s"]
                e["close"] = max(e["close"], x["close"])
                nf += filled > 0
                q += filled
            rew = sum(e["rew"] for e in ev.values())
            pnl = sum(e["pnl"] for e in ev.values())
            net = {k: e["s"] * e["rew"] + e["pnl"] for k, e in ev.items()}
            h1 = [v for k, v in net.items() if ev[k]["close"] < med]
            h2 = [v for k, v in net.items() if ev[k]["close"] >= med]
            t = tstat(list(net.values()))
            worst = sorted(((k, round(e["pnl"], 2), round(e["rew"], 2)) for k, e in ev.items()), key=lambda z: z[1])[:10]
            res[f"{int(round(P * 100))}c_{model}"] = dict(
                events=len(ev), markets_with_fills=nf, contracts_filled=round(q), fill_pnl_usd=round(pnl, 2),
                reward_usd=round(rew, 2), breakeven_share=round(-pnl / rew, 4) if rew else None,
                net_at_s_usd=round(sum(net.values()), 2), t_events=t and round(t, 2),
                half1=dict(events=len(h1), net=round(sum(h1), 2)), half2=dict(events=len(h2), net=round(sum(h2), 2)),
                worst_events=worst)
    v = res["1c_queue"]
    if v["events"] < MIN_EVENTS:
        verdict = "too few events"
    elif v["net_at_s_usd"] > 0 and (v["t_events"] or 0) >= 2 and v["half1"]["net"] > 0 and v["half2"]["net"] > 0:
        verdict = "PASS"
    else:
        verdict = "FAIL"
    return res, verdict


def median_close(rows):
    closes = sorted({x["event"]: x["close"] for x in rows}.values())
    return closes[len(closes) // 2] if closes else 0


def run():
    ch = chosen()
    live, bf = read_lines("series_trades_*.jsonl.gz"), read_lines("series_backfill_*.jsonl.gz")
    rows = []
    for t, (s, m, ws) in ch.items():
        if t not in live:
            continue
        rows.append(dict(market=t, series=s, s=min(0.5, SERIES[s]), event=m["event"], close=m["close_ts"],
                         result=m["result"], ws=ws, tr=merge(live[t], bf.get(t, [])), reward=sum(w[2] for w in ws)))
    fees = json.loads(FEES.read_text())
    out = dict(declared="2026-12-07", fee_types=fees, universe_markets=len(ch), markets=len(rows),
               missing_trades=len(ch) - len(rows), archived_trades_merged=sum(len(v) for v in bf.values()),
               reward_usd=round(sum(x["reward"] for x in rows), 2), series={})
    by_s = defaultdict(list)
    for x in rows:
        by_s[x["series"]].append(x)
    for s in SERIES:
        if s not in by_s:
            out["series"][s] = dict(verdict="no markets", share=min(0.5, SERIES[s]))
            continue
        res, verdict = block(by_s[s], median_close(by_s[s]))
        out["series"][s] = dict(verdict=verdict, share=min(0.5, SERIES[s]), markets=len(by_s[s]), variants=res)
    res, verdict = block(rows, median_close(rows))
    out["pooled"] = dict(verdict=verdict, variants=res)
    out["passing_series"] = [s for s, v in out["series"].items() if v["verdict"] == "PASS"]
    OUT.write_text(json.dumps(out, indent=1))
    brief = {s: (v["verdict"], v.get("markets"), v.get("variants", {}).get("1c_queue", {}).get("breakeven_share"),
                 v.get("variants", {}).get("1c_queue", {}).get("net_at_s_usd"),
                 v.get("variants", {}).get("1c_queue", {}).get("t_events")) for s, v in out["series"].items()}
    print(json.dumps(dict(pooled=(verdict, res["1c_queue"]), series=brief, passing=out["passing_series"]), indent=1))


TOUCH_OUT = Path("reports/lip_series_touch.json")


def sim_touch(tr, ws, result):
    """Queue-first fills at the touch on both sides, capped at 2 x Target per side; reward stops at the cap."""
    pnl, filled, rew, mk = 0.0, 0.0, 0.0, [0.0, 0.0]
    cap = 2 * max(w[3] for w in ws)
    for side in ("yes", "no"):
        got, t_cap = 0.0, None
        for tk_side, yp, q, t in tr:
            if yp is None or not any(a <= t < b for a, b, _, _ in ws):
                continue
            if (side == "yes" and tk_side == "no") or (side == "no" and tk_side == "yes"):
                px = yp if side == "yes" else 1 - yp
                per = (1.0 if result == side else 0.0) - px
                mk[0] += per * q
                mk[1] += q
                if got < cap:
                    x = min(q, cap - got)
                    got += x
                    pnl += x * per
                    if got >= cap - 1e-9:
                        t_cap = t
        for a, b, rw, _ in ws:
            end = b if t_cap is None else min(b, max(a, t_cap))
            rew += 0.5 * rw * (end - a) / (b - a)
        filled += got
    return pnl, filled, rew, mk


def touch_block(rows, med):
    ev = defaultdict(lambda: dict(rew=0.0, pnl=0.0, close=0.0, raw=0.0))
    nf, q, mk = 0, 0.0, [0.0, 0.0]
    for x in rows:
        pnl, filled, rew, m = sim_touch(x["tr"], x["ws"], x["result"])
        e = ev[x["event"]]
        e["rew"] += x["s"] * rew
        e["raw"] += x["reward"]
        e["pnl"] += pnl
        e["close"] = max(e["close"], x["close"])
        nf += filled > 0
        q += filled
        mk[0] += m[0]
        mk[1] += m[1]
    net = {k: e["rew"] + e["pnl"] for k, e in ev.items()}
    h1 = [v for k, v in net.items() if ev[k]["close"] < med]
    h2 = [v for k, v in net.items() if ev[k]["close"] >= med]
    t = tstat(list(net.values()))
    out = dict(events=len(ev), markets_with_fills=nf, contracts_filled=round(q),
               fill_pnl_usd=round(sum(e["pnl"] for e in ev.values()), 2),
               reward_credited_usd=round(sum(e["rew"] for e in ev.values()), 2),
               window_reward_usd=round(sum(e["raw"] for e in ev.values()), 2),
               net_usd=round(sum(net.values()), 2), t_events=t and round(t, 2),
               half1=dict(events=len(h1), net=round(sum(h1), 2)), half2=dict(events=len(h2), net=round(sum(h2), 2)),
               maker_pnl_per_contract_c=round(100 * mk[0] / mk[1], 3) if mk[1] else None, maker_contracts=round(mk[1]),
               worst_events=sorted(((k, round(e["pnl"], 2), round(e["rew"], 2)) for k, e in ev.items()),
                                   key=lambda z: z[1])[:10])
    if out["events"] < MIN_EVENTS:
        out["verdict"] = "too few events"
    elif out["net_usd"] > 0 and (t or 0) >= 2 and out["half1"]["net"] > 0 and out["half2"]["net"] > 0:
        out["verdict"] = "PASS"
    else:
        out["verdict"] = "FAIL"
    return out


def touch():
    ch = chosen()
    live, bf = read_lines("series_trades_*.jsonl.gz"), read_lines("series_backfill_*.jsonl.gz")
    rows = []
    for t, (s, m, ws) in ch.items():
        if t in live:
            rows.append(dict(market=t, series=s, s=min(0.5, SERIES[s]), event=m["event"], close=m["close_ts"],
                             result=m["result"], ws=ws, tr=merge(live[t], bf.get(t, [])),
                             reward=sum(w[2] for w in ws)))
    by_s = defaultdict(list)
    for x in rows:
        by_s[x["series"]].append(x)
    out = dict(declared="2026-12-07 10:45 UTC", markets=len(rows), series={})
    for s in SERIES:
        out["series"][s] = touch_block(by_s[s], median_close(by_s[s])) if s in by_s else dict(verdict="no markets")
    out["pooled"] = touch_block(rows, median_close(rows))
    out["passing_series"] = [s for s, v in out["series"].items() if v["verdict"] == "PASS"]
    TOUCH_OUT.write_text(json.dumps(out, indent=1))
    keys = ("verdict", "events", "net_usd", "t_events", "fill_pnl_usd", "reward_credited_usd", "maker_pnl_per_contract_c")
    print(json.dumps(dict(pooled={k: out["pooled"][k] for k in keys + ("half1", "half2")},
                          series={s: [v.get(k) for k in keys] for s, v in out["series"].items()},
                          passing=out["passing_series"]), indent=1))


YT_SHARE = {"KXYTVIEWSW": 0.5, "KXYTVIEWSHIGH": 0.5, "KXYTVIEWSD": 0.5, "KXYTVIEWS": 0.5}


def touch_yt():
    from . import lip_deep as ld
    by_m, _ = ld.universe()
    mt = json.loads(ld.META.read_text())
    bf = ld.read_backfill()
    rows = []
    for r in ld.read_deep():
        t = r["market"]
        m = mt[t]
        ws = ld.windows(by_m[t], m["close_ts"])
        if ws:
            s = by_m[t][0]["series_ticker"]
            rows.append(dict(market=t, series=s, s=YT_SHARE[s], event=m["event"], close=m["close_ts"], result=m["result"],
                             ws=ws, tr=merge(r["trades"], bf.get(t, [])), reward=sum(w[2] for w in ws)))
    by_s = defaultdict(list)
    for x in rows:
        by_s[x["series"]].append(x)
    out = dict(declared="2026-12-07 11:10 UTC", markets=len(rows),
               series={s: touch_block(v, median_close(v)) for s, v in by_s.items()},
               pooled=touch_block(rows, median_close(rows)))
    Path("reports/lip_series_touch_yt.json").write_text(json.dumps(out, indent=1))
    keys = ("verdict", "events", "net_usd", "t_events", "fill_pnl_usd", "reward_credited_usd", "window_reward_usd",
            "contracts_filled", "maker_pnl_per_contract_c", "half1", "half2")
    print(json.dumps(dict(pooled={k: out["pooled"][k] for k in keys},
                          series={s: [v.get(k) for k in keys] for s, v in out["series"].items()}), indent=1))


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["meta", "fetch", "backfill", "run", "touch", "touch-yt"])
    ap.add_argument("--gap", type=float, default=0.3)
    a = ap.parse_args(argv)
    {"meta": meta, "fetch": fetch, "backfill": backfill, "touch": lambda g: touch(), "touch-yt": lambda g: touch_yt()}.get(a.cmd, lambda g: run())(a.gap)


if __name__ == "__main__":
    main()
