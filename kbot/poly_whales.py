"""What do Polymarket's most profitable wallets actually trade? (descriptive)

Polymarket's tape is public by wallet and its leaderboard ranks wallets by
realized profit. This pulls the trades of the leaderboard's winners and of a
sample of ordinary active wallets, and compares their styles: what prices they
buy at, YES or NO, whether they hold or trade out, and in which kinds of
markets. It is NOT a profit test: a leaderboard is selected on outcomes, so
part of any winner's style is luck. Its only use is to suggest rules, each of
which must then be declared and tested on data it has not seen (on Kalshi,
where we can trade).

Winners: for each category (overall, politics, sports, crypto, culture,
weather, economics, tech, finance, mentions), the top 50 wallets by profit
all-time and the top 50 over the last month (data-api v2 leaderboard).
Population: distinct wallets on the latest ~20,000 trades of the whole tape,
taken in order of SHA-1 of the wallet until 400. For every wallet, its most
recent trades (up to 3,000).

Style, per wallet, from trade dollars (size x price):
* buy dollars by price: >= 90c ("bonds"), 50-90c, 10-50c, < 10c (long shots);
* on Yes/No markets, the share of buy dollars on No;
* sell dollars / buy dollars (trading out vs holding to resolution);
* market kind by title: sports game, crypto up/down, asset price path,
  deadline ("by"/"before" a date), weather, mentions ("say"), election/politics,
  other;
* trades, distinct markets, median trade dollars.

  python -m kbot.poly_whales fetch
  python -m kbot.poly_whales run
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import re
import statistics as stx
import time
from collections import defaultdict
from pathlib import Path

import requests

from .poly_nothing import DEADLINE, PATH

B = "https://data-api.polymarket.com/v2"
DATA = Path("data/poly_whales")
REPORT = Path("reports/poly_whales.json")
CATS = ["overall", "politics", "sports", "crypto", "culture", "weather", "economics", "tech", "finance", "mentions"]
TOP, N_POP, CAP = 50, 400, 3000

KINDS = [
    ("crypto_updown", re.compile(r"up or down", re.I)),
    ("sports_game", re.compile(r"\bvs\.?\b|\bv\.?\s|spread|o/u|over/under|moneyline|both teams to score", re.I)),
    ("weather", re.compile(r"temperature|rain|snow|precipitation|hurricane|°", re.I)),
    ("mentions", re.compile(r"\bsay\b|\bmention", re.I)),
    ("deadline", DEADLINE),
    ("price_path", PATH),
    ("politics", re.compile(r"elect|president|senate|house|governor|mayor|prime minister|parliament|nominee|primary|vote|party|trump|biden|cabinet|fed\b|rate", re.I)),
]


def kind(title):
    for k, rx in KINDS:
        if rx.search(title or ""):
            return k
    return "other"


def log(s):
    print(f"{time.strftime('%Y-%m-%dT%H:%M:%S', time.gmtime())}Z {s}", flush=True)


class Api:
    def __init__(self, gap=0.15):
        self.s = requests.Session()
        self.s.headers["user-agent"] = "kbot-research/0.1"
        self.gap, self.last = gap, 0.0

    def get(self, path, params):
        for a in range(6):
            w = self.gap - (time.monotonic() - self.last)
            if w > 0:
                time.sleep(w)
            self.last = time.monotonic()
            try:
                r = self.s.get(f"{B}/{path}", params=params, timeout=60)
            except Exception:
                time.sleep(2 * 2 ** a)
                continue
            if r.status_code == 429 or r.status_code >= 500:
                time.sleep(2 + 2 * a)
                continue
            return r.json() if r.status_code == 200 else None
        return None

    def pages(self, path, params, cap):
        out, cur = [], None
        while len(out) < cap:
            p = dict(params, limit=min(1000, cap - len(out)))
            if cur:
                p["cursor"] = cur
            d = self.get(path, p) or {}
            out += d.get("data") or []
            cur = (d.get("pagination") or {}).get("next_cursor")
            if not cur or not d.get("data"):
                break
        return out


def fetch():
    DATA.mkdir(parents=True, exist_ok=True)
    api = Api()
    board = {}
    for c in CATS:
        for per in ("all", "month"):
            for row in api.pages("leaderboard", {"timePeriod": per, "orderBy": "PNL", "category": c}, TOP):
                w = row["user_id"].lower()
                board.setdefault(w, dict(wallet=w, name=row.get("user_name"), boards=[]))
                board[w]["boards"].append(dict(cat=c, period=per, rank=row["rank"], pnl=row["pnl"], volume=row["volume"]))
    log(f"{len(board)} leaderboard wallets")
    tape = api.pages("trades", {}, 20000)
    pop = sorted({t["proxy_wallet"].lower() for t in tape} - set(board), key=lambda w: hashlib.sha1(w.encode()).hexdigest())[:N_POP]
    log(f"tape {len(tape)} trades, population sample {len(pop)}")
    (DATA / "wallets.json").write_text(json.dumps(dict(board=board, population=pop)))
    done = set()
    for fp in DATA.glob("trades_*.jsonl.gz"):
        try:
            for line in gzip.open(fp, "rt"):
                done.add(json.loads(line)["wallet"])
        except (EOFError, OSError, ValueError):
            pass
    todo = [w for w in list(board) + pop if w not in done]
    with gzip.open(DATA / f"trades_{int(time.time())}.jsonl.gz", "wt") as fh:
        for i, w in enumerate(todo):
            tr = api.pages("trades", {"user": w}, CAP)
            fh.write(json.dumps(dict(wallet=w, trades=[[t["side"], t["outcome"], float(t["price"]), float(t["size"]), t["timestamp"],
                                                        t.get("title"), t.get("condition_id")] for t in tr])) + "\n")
            if (i + 1) % 50 == 0:
                fh.flush()
                log(f"wallets {i + 1}/{len(todo)}")
    log("fetch done")


def style(tr):
    buy = defaultdict(float)
    yn_buy = yn_no = sell = 0.0
    kinds = defaultdict(float)
    for side, outcome, p, sz, _, title, _ in tr:
        usd = p * sz
        if side == "SELL":
            sell += usd
            continue
        band = "ge90" if p >= 0.90 else "50_90" if p >= 0.50 else "10_50" if p >= 0.10 else "lt10"
        buy[band] += usd
        if outcome in ("Yes", "No"):
            yn_buy += usd
            yn_no += usd if outcome == "No" else 0
        kinds[kind(title)] += usd
    tb = sum(buy.values())
    if tb <= 0:
        return None
    return dict(trades=len(tr), markets=len({t[6] for t in tr}), median_usd=round(stx.median(t[2] * t[3] for t in tr), 2),
                buy_usd=round(tb, 2), **{f"px_{k}": round(buy[k] / tb, 4) for k in ("ge90", "50_90", "10_50", "lt10")},
                no_share=round(yn_no / yn_buy, 4) if yn_buy else None, sell_over_buy=round(sell / tb, 4),
                **{f"k_{k}": round(kinds[k] / tb, 4) for k, _ in KINDS + [("other", None)]})


def run():
    W = json.loads((DATA / "wallets.json").read_text())
    T = {}
    for fp in sorted(DATA.glob("trades_*.jsonl.gz")):
        try:
            for line in gzip.open(fp, "rt"):
                x = json.loads(line)
                T[x["wallet"]] = x["trades"]
        except (EOFError, OSError, ValueError):
            pass
    S = {w: s for w, tr in T.items() if tr and (s := style(tr))}
    keys = [k for k in next(iter(S.values())) if k.startswith(("px_", "k_")) or k in ("no_share", "sell_over_buy", "median_usd", "trades")]

    def summ(ws):
        ws = [w for w in ws if w in S]
        out = dict(wallets=len(ws))
        for k in keys:
            v = [S[w][k] for w in ws if S[w][k] is not None]
            out[k] = round(stx.median(v), 4) if v else None
        return out

    groups = {"population": W["population"]}
    for c in CATS:
        for per in ("all", "month"):
            groups[f"{c}_{per}"] = [w for w, b in W["board"].items() if any(x["cat"] == c and x["period"] == per for x in b["boards"])]
    rep = dict(note="descriptive; leaderboard winners are selected on outcomes", medians={g: summ(ws) for g, ws in groups.items()},
               top_overall=[dict(name=W["board"][w]["name"], pnl=round(max(x["pnl"] for x in W["board"][w]["boards"])), **S[w])
                            for w in sorted(W["board"], key=lambda w: -max(x["pnl"] for x in W["board"][w]["boards"]))[:25] if w in S])
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(rep, indent=1))
    print(json.dumps(rep["medians"], indent=1))


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["fetch", "run"])
    a = ap.parse_args(argv)
    {"fetch": fetch, "run": run}[a.cmd]()


if __name__ == "__main__":
    main()
