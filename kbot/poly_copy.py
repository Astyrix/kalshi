"""Does a Polymarket wallet's past profit predict its next trades? (copy-trading test)

Declared 2026-12-06, before any wallet history for it was downloaded.

poly_whales picked wallets from today's leaderboard, so their winning is partly
how they were chosen. This test picks wallets with information available on
2026-09-01 only, then copies what they bought after that date.

Universe
  * Wallets that traded during the formation period (see the deviation
    below), deduplicated, then the first N_WAL wallets by SHA-1 of the
    address.
  * Each wallet's trades from 2026-06-01 to 2026-11-01 (data-api v2 /trades
    with start/end). A wallet with CAP_W or more trades in that span is a bot
    or market maker nobody can copy by hand: excluded, and counted.
  * Markets whose title reads "Up or Down" (short crypto rounds, fees, speed)
    are left out of both periods.
  * Outcome of a market: gamma /markets (closed=true); resolved means final
    outcome prices are exactly 0 and 1. Resolution time: closedTime, else
    endDate.

Formation (2026-06-01 .. 2026-09-01), scored only on markets resolved before
2026-09-01:
  * per market, net = sum over buys size*(payoff - price) + sum over sells
    size*(price - payoff), payoff 1 if that outcome won (this is the cash a
    wallet made, splits and merges included, if held to resolution).
  * eligible: at least 10 such markets.
  * score T = mean(net per market) / standard error; score D = sum of net.

Selections (fixed on 2026-09-01):
  S1 top 10% of eligible wallets by T (T > 0)
  S2 top 10% of eligible wallets by D (D > 0), what a leaderboard shows

Holdout (trades 2026-09-01 .. 2026-11-01, markets resolved by the download):
  * Copy rule: the first BUY of each (wallet, market, outcome) in the holdout,
    bought at the wallet's price + 1c (skip if that is above 99c), $1 a copy,
    held to resolution: profit = payoff / (price + 0.01) - 1. No fee
    (Polymarket charged no fee on these market types in the period, apart
    from the excluded crypto rounds); slippage 2c and 3c reported too.
  * Profit clustered by market (sum of the copies in it); PASS = mean > 0,
    t >= 2, September and October halves both positive. Holm over S1, S2.
  * Reported, not tested: deciles of T against holdout profit, bottom 10%,
    all eligible wallets, Spearman of formation vs holdout edge per wallet,
    sports vs other, holdout copies dropped because the market has not
    resolved, per-copy break-even slippage.

Deviation, 2026-12-06, before any result: the declared wallet source does
not work. The public tape ignores start/end (every window returned today's
trades), so it would have picked wallets active today, which favors wallets
that did well in the holdout. Wallets come instead from formation-period
markets: gamma markets closed, with endDate 2026-06-15 .. 2026-09-01, $10k+
volume, not "Up or Down"; the first N_MK of them by SHA-1 of the condition
id; their trades (data-api by condition_id, up to 3,000 each) with timestamp
in the formation period; every wallet in those trades. The download of the
first sample was stopped and deleted unread.

Usage: python -m kbot.poly_copy wallets | fetch --part 0/2 | markets | run
"""
import argparse
import gzip
import hashlib
import json
import math
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

import requests

from .poly_whales import Api, kind, log

DATA = Path("data/poly_copy")
REPORT = Path("reports/poly_copy.json")
GAMMA = "https://gamma-api.polymarket.com/markets"
F0, H0, H1 = (int(datetime(*d, tzinfo=timezone.utc).timestamp()) for d in ((2026, 6, 1), (2026, 9, 1), (2026, 11, 1)))
N_MK, N_WAL, CAP_W, MIN_MK, SLIP = 800, 4000, 6000, 10, 0.01


def h(x):
    return hashlib.sha1(str(x).encode()).hexdigest()


def wallets():
    DATA.mkdir(parents=True, exist_ok=True)
    api = Api()
    s = requests.Session()
    s.headers["user-agent"] = "kbot-research/0.1"
    mk, capped_days = {}, []
    for day in range((H0 - int(datetime(2026, 6, 15, tzinfo=timezone.utc).timestamp())) // 86400):
        a = datetime.fromtimestamp(H0 - (day + 1) * 86400, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        b = datetime.fromtimestamp(H0 - day * 86400, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        off = 0
        while True:                                  # gamma refuses offsets past 2,000: one day at a time
            r = s.get(GAMMA, params={"closed": "true", "end_date_min": a, "end_date_max": b,
                                     "volume_num_min": 10000, "limit": 100, "offset": off}, timeout=60)
            ms = r.json() if r.status_code == 200 else []
            if r.status_code == 422:
                capped_days.append(a[:10])
            for m in ms:
                if m.get("conditionId") and kind(m.get("question")) != "crypto_updown":
                    mk[m["conditionId"]] = m.get("question")
            if not ms:
                break
            off += len(ms)
            time.sleep(0.1)
    log(f"days that hit gamma's offset cap: {capped_days}")
    pick_m = sorted(mk, key=h)[:N_MK]
    log(f"{len(mk)} formation markets, {len(pick_m)} sampled")
    seen = set()
    for i, cid in enumerate(pick_m):
        for tr in api.pages("trades", {"condition_id": cid}, 3000):
            if F0 <= tr["timestamp"] < H0:
                seen.add(tr["proxy_wallet"].lower())
        if (i + 1) % 100 == 0:
            log(f"markets {i + 1}/{len(pick_m)}, {len(seen)} wallets")
    pick = sorted(seen, key=h)[:N_WAL]
    (DATA / "wallets.json").write_text(json.dumps(dict(markets=len(mk), sampled_markets=len(pick_m), seen=len(seen), wallets=pick)))
    log(f"{len(seen)} formation wallets, {len(pick)} picked")


def read_trades():
    out = {}
    for fp in sorted(DATA.glob("trades_*.jsonl.gz")):
        try:
            for line in gzip.open(fp, "rt"):
                x = json.loads(line)
                out[x["wallet"]] = x
        except (EOFError, OSError, ValueError):
            pass
    return out


def fetch(part, parts):
    api = Api(gap=0.1)
    ws = json.loads((DATA / "wallets.json").read_text())["wallets"]
    done = set(read_trades())
    todo = [w for w in ws[part::parts] if w not in done]
    log(f"fetch part {part}/{parts}: {len(todo)} wallets")
    with gzip.open(DATA / f"trades_{int(time.time())}_{part}.jsonl.gz", "wt") as fh:
        for i, w in enumerate(todo):
            tr = api.pages("trades", {"user": w, "start": F0, "end": H1}, CAP_W)
            fh.write(json.dumps(dict(wallet=w, capped=len(tr) >= CAP_W, trades=[
                [t["side"], t["outcome"], float(t["price"]), float(t["size"]), t["timestamp"], t.get("title"), t.get("condition_id")]
                for t in tr])) + "\n")
            if (i + 1) % 50 == 0:
                fh.flush()
                log(f"part {part}: wallets {i + 1}/{len(todo)}")
    log(f"fetch part {part} done")


def tsz(x):
    if not x:
        return None
    x = x.replace(" ", "T")
    x = x[:-3] + "+00:00" if x.endswith("+00") else x.replace("Z", "+00:00")
    try:
        return datetime.fromisoformat(x).timestamp()
    except ValueError:
        return None


def markets():
    T = read_trades()
    cids = sorted({t[6] for x in T.values() if not x["capped"] for t in x["trades"] if t[6] and kind(t[5]) != "crypto_updown"})
    fp = DATA / "markets.json.gz"
    M = json.load(gzip.open(fp, "rt")) if fp.exists() else {}
    asked = set(M.get("_asked", []))
    todo = [c for c in cids if c not in asked]
    log(f"{len(cids)} markets, {len(todo)} to look up")
    s = requests.Session()
    s.headers["user-agent"] = "kbot-research/0.1"
    for i in range(0, len(todo), 40):
        chunk = todo[i:i + 40]
        for a in range(5):
            try:
                r = s.get(GAMMA, params=[("condition_ids", c) for c in chunk] + [("closed", "true"), ("limit", 100)], timeout=60)
                if r.status_code == 200:
                    break
            except Exception:
                pass
            time.sleep(2 + 2 * a)
        else:
            continue
        for m in r.json():
            outs, prs = json.loads(m.get("outcomes") or "[]"), json.loads(m.get("outcomePrices") or "[]")
            M[m["conditionId"]] = dict(outs=outs, prs=[float(p) for p in prs], t=tsz(m.get("closedTime")) or tsz(m.get("endDate")))
        asked |= set(chunk)
        time.sleep(0.12)
        if (i // 40 + 1) % 250 == 0:
            M["_asked"] = sorted(asked)
            json.dump(M, gzip.open(fp, "wt"))
            log(f"markets {i + 40}/{len(todo)}")
    M["_asked"] = sorted(asked)
    json.dump(M, gzip.open(fp, "wt"))
    log(f"markets done: {sum(1 for k in M if k != '_asked')} closed")


def payoff(M, cid, out):
    m = M.get(cid)
    if not m or out not in m["outs"] or sorted(m["prs"]) != [0.0, 1.0]:
        return None, None
    return m["prs"][m["outs"].index(out)], m["t"]


def tstat(xs):
    n = len(xs)
    if n < 2:
        return 0.0
    mu = sum(xs) / n
    sd = math.sqrt(sum((x - mu) ** 2 for x in xs) / (n - 1))
    return mu / (sd / math.sqrt(n)) if sd > 0 else 0.0


def holm(ps):
    order = sorted(range(len(ps)), key=lambda i: ps[i])
    adj, run = [0.0] * len(ps), 0.0
    for k, i in enumerate(order):
        run = max(run, min(1.0, (len(ps) - k) * ps[i]))
        adj[i] = run
    return adj


def pval(t):
    return 0.5 * math.erfc(t / math.sqrt(2))


def run():
    T = read_trades()
    M = json.load(gzip.open(DATA / "markets.json.gz", "rt"))
    capped = sum(1 for x in T.values() if x["capped"])
    form, hold, dropped = {}, {}, defaultdict(int)
    for w, x in T.items():
        if x["capped"]:
            continue
        net = defaultdict(float)
        firsts = {}
        for side, out, p, sz, ts, title, cid in sorted(x["trades"], key=lambda t: t[4]):
            if not cid or kind(title) == "crypto_updown":
                continue
            pay, rt = payoff(M, cid, out)
            if F0 <= ts < H0:
                if pay is not None and rt is not None and rt < H0:
                    net[cid] += sz * (pay - p) if side == "BUY" else sz * (p - pay)
            elif H0 <= ts < H1 and side == "BUY" and (cid, out) not in firsts:
                firsts[(cid, out)] = (p, ts, pay, kind(title))
        if len(net) >= MIN_MK:
            v = list(net.values())
            form[w] = dict(T=tstat(v), D=sum(v), n=len(v))
        hold[w] = firsts
    elig = sorted(form)
    log(f"{len(T)} wallets, {capped} capped, {len(elig)} eligible")

    def top(key):
        ws = sorted((w for w in elig if form[w][key] > 0), key=lambda w: -form[w][key])
        return set(ws[:max(1, len(elig) // 10)])

    def copies(ws, slip=SLIP):
        per_mk = defaultdict(lambda: [0.0, 0, None, None])
        n_drop = 0
        for w in ws:
            for (cid, out), (p, ts, pay, k) in hold[w].items():
                c = p + slip
                if c > 0.99:
                    continue
                if pay is None:
                    n_drop += 1
                    continue
                r = per_mk[cid]
                r[0] += pay / c - 1
                r[1] += 1
                r[2] = ts if r[2] is None else min(r[2], ts)
                r[3] = k
        return per_mk, n_drop

    def summ(ws, slip=SLIP):
        per_mk, n_drop = copies(ws, slip)
        v = [r[0] for r in per_mk.values()]
        n = sum(r[1] for r in per_mk.values())
        mid = H0 + (H1 - H0) / 2
        halves = [sum(r[0] for r in per_mk.values() if (r[2] < mid) == first) for first in (True, False)]
        sports = [r[0] for r in per_mk.values() if r[3] == "sports_game"]
        other = [r[0] for r in per_mk.values() if r[3] != "sports_game"]
        return dict(wallets=len(ws), copies=n, markets=len(v), unresolved_dropped=n_drop,
                    per_copy=round(sum(v) / n, 4) if n else None, t=round(tstat(v), 2),
                    half_sep=round(halves[0], 2), half_oct=round(halves[1], 2),
                    sports=dict(markets=len(sports), sum=round(sum(sports), 2), t=round(tstat(sports), 2)),
                    other=dict(markets=len(other), sum=round(sum(other), 2), t=round(tstat(other), 2)))

    sel = {"S1_top_T": top("T"), "S2_top_D": top("D")}
    res = {}
    for k, ws in sel.items():
        res[k] = summ(ws)
        res[k]["slip2c"] = summ(ws, 0.02)["per_copy"]
        res[k]["slip3c"] = summ(ws, 0.03)["per_copy"]
    adj = holm([pval(res[k]["t"]) for k in sel])
    for k, a in zip(sel, adj):
        r = res[k]
        r["holm_p"] = round(a, 4)
        r["PASS"] = bool(r["per_copy"] and r["per_copy"] > 0 and r["t"] >= 2 and r["half_sep"] > 0 and r["half_oct"] > 0 and a < 0.05)
    byT = sorted(elig, key=lambda w: form[w]["T"])
    dec = []
    for d in range(10):
        ws = byT[d * len(byT) // 10:(d + 1) * len(byT) // 10]
        s = summ(ws)
        dec.append(dict(decile=d + 1, T_lo=round(form[ws[0]]["T"], 2) if ws else None, copies=s["copies"], per_copy=s["per_copy"], t=s["t"]))
    # Spearman: formation T vs holdout per-copy edge, wallets with 5+ resolved copies
    pairs = []
    for w in elig:
        rs = [pay / min(0.99, p + SLIP) - 1 for (p, ts, pay, k) in hold[w].values() if pay is not None and p + SLIP <= 0.99]
        if len(rs) >= 5:
            pairs.append((form[w]["T"], sum(rs) / len(rs)))

    def ranks(xs):
        o = sorted(range(len(xs)), key=lambda i: xs[i])
        r = [0] * len(xs)
        for k, i in enumerate(o):
            r[i] = k
        return r
    rho = None
    if len(pairs) > 2:
        a, b = ranks([p[0] for p in pairs]), ranks([p[1] for p in pairs])
        n = len(pairs)
        rho = 1 - 6 * sum((x - y) ** 2 for x, y in zip(a, b)) / (n * (n * n - 1))
    out = dict(declared="kbot/poly_copy.py docstring", wallets=len(T), capped=capped, eligible=len(elig),
               tests=res, bottom10=summ(set(byT[:len(byT) // 10])), all_eligible=summ(set(elig)),
               not_eligible=summ(set(hold) - set(elig)), deciles_by_T=dec,
               spearman=dict(wallets=len(pairs), rho=round(rho, 3) if rho is not None else None,
                             t=round(rho * math.sqrt((len(pairs) - 2) / max(1e-9, 1 - rho * rho)), 2) if rho is not None else None))
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(out, indent=1))
    print(json.dumps(out, indent=1))


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["wallets", "fetch", "markets", "run"])
    ap.add_argument("--part", default="0/1")
    a = ap.parse_args(argv)
    if a.cmd == "wallets":
        wallets()
    elif a.cmd == "fetch":
        p, n = (int(x) for x in a.part.split("/"))
        fetch(p, n)
    elif a.cmd == "markets":
        markets()
    else:
        run()


if __name__ == "__main__":
    main()
