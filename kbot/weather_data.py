"""Download settled Kalshi daily-high-temperature markets with hourly quotes.

Each city has one event a day with ~6 brackets ("54-55 F", "56 F or above", ...).
For every settled market: strikes, open/close time, result, and hourly candles
(yes bid/ask close, last trade, volume). Saved per series to
data/weather/<SERIES>.jsonl.gz; reruns skip markets already saved.

  python -m kbot.weather_data --since 2025-12-01
"""
from __future__ import annotations

import argparse
import gzip
import json
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

B = "https://api.elections.kalshi.com/trade-api/v2"

# series -> (settlement station, lat, lon, time zone)
CITIES = {
    "KXHIGHNY": ("KNYC", 40.7789, -73.9692, "America/New_York"),
    "KXHIGHCHI": ("KMDW", 41.7860, -87.7524, "America/Chicago"),
    "KXHIGHMIA": ("KMIA", 25.7959, -80.2870, "America/New_York"),
    "KXHIGHAUS": ("KAUS", 30.1945, -97.6699, "America/Chicago"),
    "KXHIGHLAX": ("KLAX", 33.9416, -118.4085, "America/Los_Angeles"),
    "KXHIGHDEN": ("KDEN", 39.8561, -104.6737, "America/Denver"),
    "KXHIGHPHIL": ("KPHL", 39.8744, -75.2424, "America/New_York"),
    "KXHIGHTSFO": ("KSFO", 37.6190, -122.3749, "America/Los_Angeles"),
    "KXHIGHTATL": ("KATL", 33.6407, -84.4277, "America/New_York"),
    "KXHIGHTDC": ("KDCA", 38.8512, -77.0402, "America/New_York"),
    "KXHIGHTBOS": ("KBOS", 42.3656, -71.0096, "America/New_York"),
}


def ts(iso: str) -> int:
    return int(datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp())


def f(x):
    try:
        return None if x is None else float(x)
    except (TypeError, ValueError):
        return None


class Client:
    def __init__(self, min_interval=0.35):
        self.s = requests.Session()
        self.s.headers.update({"accept": "application/json", "user-agent": "kbot-research/0.1"})
        self.min_interval, self.last = min_interval, 0.0

    def get(self, path, params=None, retries=7):
        for a in range(retries):
            w = self.min_interval - (time.monotonic() - self.last)
            if w > 0:
                time.sleep(w)
            self.last = time.monotonic()
            try:
                r = self.s.get(f"{B}/{path}", params=params, timeout=20)
                if r.status_code == 404:
                    return None
                if r.status_code == 429 or r.status_code >= 500:
                    raise requests.HTTPError(str(r.status_code))
                r.raise_for_status()
                return r.json()
            except (requests.RequestException, ValueError):
                if a == retries - 1:
                    raise
                time.sleep(1.5 * 2 ** a)

    def markets(self, series, since):
        out = {}
        for path, extra, hist in (("markets", {"status": "settled"}, False), ("historical/markets", {}, True)):
            cursor = None
            while True:
                p = {"series_ticker": series, "limit": 1000, **extra}
                if cursor:
                    p["cursor"] = cursor
                d = self.get(path, p) or {}
                ms = d.get("markets") or []
                old = False
                for m in ms:
                    if ts(m["close_time"]) < since:
                        old = True
                        continue
                    if m.get("result") in ("yes", "no"):
                        m["_historical"] = hist
                        out.setdefault(m["ticker"], m)
                cursor = d.get("cursor")
                if not cursor or not ms or old:
                    break
        return list(out.values())

    def candles(self, series, m):
        p = {"start_ts": ts(m["open_time"]), "end_ts": ts(m["close_time"]), "period_interval": 60}
        paths = [f"historical/markets/{m['ticker']}/candlesticks", f"series/{series}/markets/{m['ticker']}/candlesticks"]
        for path in (paths if m.get("_historical") else paths[::-1]):
            d = self.get(path, p, retries=7)
            if d and d.get("candlesticks"):
                rows = []
                for c in d["candlesticks"]:
                    yb, ya, pr = c.get("yes_bid") or {}, c.get("yes_ask") or {}, c.get("price") or {}
                    g = lambda o, k: f(o.get(f"{k}_dollars", o.get(k)))
                    rows.append([int(c["end_period_ts"]), g(yb, "close"), g(ya, "close"), g(pr, "close"),
                                 f(c.get("volume_fp", c.get("volume"))) or 0.0])
                return rows
        return []


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--since", default="2025-12-01")
    ap.add_argument("--series", default=",".join(CITIES))
    ap.add_argument("--out", default="data/weather")
    a = ap.parse_args(argv)
    since = int(datetime.fromisoformat(a.since).replace(tzinfo=timezone.utc).timestamp())
    cl = Client()
    Path(a.out).mkdir(parents=True, exist_ok=True)
    for series in a.series.split(","):
        path = Path(a.out) / f"{series}.jsonl.gz"
        have, good = set(), []
        if path.exists():
            try:
                with gzip.open(path, "rt") as fh:
                    for l in fh:
                        if l.strip():
                            rec = json.loads(l)
                            have.add(rec["ticker"])
                            good.append(l)
            except (EOFError, OSError, ValueError):       # cut off mid-write: keep the good lines
                with gzip.open(path, "wt") as fh:
                    fh.writelines(good)
        ms = [m for m in cl.markets(series, since) if m["ticker"] not in have]
        print(f"{series}: {len(have)} saved, {len(ms)} to fetch", flush=True)
        with gzip.open(path, "at") as fh:
            for i, m in enumerate(sorted(ms, key=lambda m: m["close_time"])):
                rec = dict(ticker=m["ticker"], event=m["event_ticker"], strike_type=m.get("strike_type"),
                           floor=f(m.get("floor_strike")), cap=f(m.get("cap_strike")),
                           open_ts=ts(m["open_time"]), close_ts=ts(m["close_time"]), result=m["result"],
                           expiration_value=f(m.get("expiration_value")),
                           volume=f(m.get("volume_fp", m.get("volume"))), candles=None)
                for attempt in range(10):                 # rate limits: wait it out rather than crash
                    try:
                        rec["candles"] = cl.candles(series, m)
                        break
                    except requests.RequestException:
                        time.sleep(60)
                if rec["candles"] is None:
                    print(f"  skipped {m['ticker']} (rate limited)", flush=True)
                    continue
                fh.write(json.dumps(rec) + "\n")
                if i % 200 == 0:
                    fh.flush()
                    print(f"  {series} {i}/{len(ms)} {m['ticker']}", flush=True)


if __name__ == "__main__":
    main()
