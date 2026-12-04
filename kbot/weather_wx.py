"""Download archived NWS forecasts and station observations from Iowa State's IEM.

* NBM text guidance (model NBS, runs 01/07/13/19Z in the archive): max temp
  (TXN at 00Z forecast times) and its standard deviation (XND); also GFS MOS
  (n_x). Each row keeps its run time, so a backtest can use only runs that were
  out before the decision.
* ASOS observations (tmpf, routine + special reports) for the settlement
  stations, used for "highest temperature so far today".

Saved to data/weather/wx/<station>_<model>.csv.gz and <station>_asos.csv.gz.

  python -m kbot.weather_wx --start 2025-11-01 --end 2026-12-04
"""
from __future__ import annotations

import argparse
import csv
import gzip
import io
import time
from datetime import date
from pathlib import Path

import requests

from .weather_data import CITIES

IEM = "https://mesonet.agron.iastate.edu/cgi-bin/request"


def months(a: date, b: date):
    y, m = a.year, a.month
    while date(y, m, 1) <= b:
        n = date(y + (m == 12), m % 12 + 1, 1)
        yield date(y, m, 1), min(n, b)
        y, m = n.year, n.month


def get(s, url, params, tries=8):
    for k in range(tries):
        try:
            r = s.get(url, params=params, timeout=300)
            if r.status_code == 200 and "Too many requests" not in r.text[:200]:
                return r.text
        except requests.RequestException:
            pass
        time.sleep(15 * (k + 1))
    raise RuntimeError(f"IEM failed: {url} {params}")


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", default="2025-11-01")
    ap.add_argument("--end", default="2026-12-04")
    ap.add_argument("--out", default="data/weather/wx")
    a = ap.parse_args(argv)
    fetch(CITIES, a.start, a.end, a.out)


def fetch(cities, start, end, out):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    s = requests.Session()
    s.headers["User-Agent"] = "kbot-research/0.1"
    st, en = date.fromisoformat(start), date.fromisoformat(end)
    for series, (stn, *_rest) in cities.items():
        for model in ("NBS", "GFS"):
            path = out / f"{stn}_{model}.csv.gz"
            if path.exists():
                continue
            rows, cols = [], []
            for m0, m1 in months(st, en):
                txt = get(s, f"{IEM}/mos.py", {"station": stn, "model": model, "sts": f"{m0}T00:00Z",
                                                 "ets": f"{m1}T00:00Z", "format": "csv"})
                rd = csv.DictReader(io.StringIO(txt))         # columns differ between months: keep each header
                for c in rd.fieldnames or []:
                    if c not in cols:
                        cols.append(c)
                rows.extend(rd)
                time.sleep(1.0)
            with gzip.open(path, "wt", newline="") as fh:
                w = csv.DictWriter(fh, fieldnames=cols)
                w.writeheader()
                w.writerows(rows)
            print(f"{stn} {model}: {len(rows)} rows", flush=True)
        path = out / f"{stn}_asos.csv.gz"
        if not path.exists():
            txt = get(s, f"{IEM}/asos.py", {"station": stn[1:], "data": "tmpf", "year1": st.year, "month1": st.month,
                                             "day1": st.day, "year2": en.year, "month2": en.month, "day2": en.day,
                                             "tz": "Etc/UTC", "format": "onlycomma", "latlon": "no", "missing": "M",
                                             "trace": "T", "direct": "no", "report_type": [3, 4]})
            with gzip.open(path, "wt") as fh:
                fh.write(txt)
            print(f"{stn} asos: {txt.count(chr(10))} rows", flush=True)
            time.sleep(10.0)


if __name__ == "__main__":
    main()
