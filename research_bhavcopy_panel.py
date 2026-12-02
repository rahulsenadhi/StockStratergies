"""Per-stock price files from NSE's daily files (bhavcopy), adjusted for splits, bonuses and big payouts.

  .venv/Scripts/python.exe research_bhavcopy_panel.py            # build data/nse_long/ from data/nse_bhavcopy/
  .venv/Scripts/python.exe research_bhavcopy_panel.py --check    # known splits and bonuses, before trusting it

NSE's files hold the traded prices of that day (not adjusted). On an ex-date NSE shows the previous
close already adjusted for the split, bonus or payout, so PrevClose(today) / Close(previous day) is the
adjustment factor. Gaps within 3% are ordinary dividends or rounding and are left alone (as
core.bhavcopy does). Earlier prices are multiplied by the factor and earlier volumes divided by it.
Every NSE-listed stock of every day is kept, including companies later delisted. A symbol that NSE
renamed is two stocks here. Output: data/nse_long/{SYMBOL}.NS.csv in the same layout as data/nse_bse
(Date,Open,High,Low,Close,Volume) and _actions.json (every adjustment applied). Research only.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from core.bhavcopy import parse

ROOT = Path(__file__).resolve().parent
CACHE = ROOT / "data" / "nse_bhavcopy"
OUT = ROOT / "data" / "nse_long"
TOLERANCE = 0.03
PRICE_COLS = ["Open", "High", "Low", "Close"]
KNOWN = [("TCS", "2018-05-31", 0.5), ("INFY", "2018-09-04", 0.5), ("RELIANCE", "2017-09-07", 0.5),
         ("RELIANCE", "2024-10-28", 0.5), ("INFY", "2015-06-15", 0.5)]


def adjust(df: pd.DataFrame) -> pd.DataFrame:
    """Split/bonus-adjusted OHLCV of one stock (rows in date order); attrs['actions'] lists the factors used."""
    close, prev = df["Close"].to_numpy(float), df["PrevClose"].to_numpy(float)
    factors = np.ones(len(df))
    with np.errstate(divide="ignore", invalid="ignore"):
        f = prev[1:] / close[:-1]
    ok = np.isfinite(f) & (f > 0) & (np.abs(f - 1) > TOLERANCE)
    factors[1:][ok] = f[ok]
    # an action on day t scales every earlier day: cumulative product of the later factors
    later = np.cumprod(factors[::-1])[::-1]
    scale = np.r_[later[1:], 1.0]
    out = df[PRICE_COLS + ["Volume"]].copy()
    out[PRICE_COLS] = out[PRICE_COLS].mul(scale, axis=0)
    out["Volume"] = out["Volume"] / scale
    out.attrs["actions"] = [(df.index[i].strftime("%Y-%m-%d"), float(factors[i])) for i in np.where(factors != 1)[0]]
    return out


def load_days(folder: Path = CACHE, start: str = "2005-01-01") -> pd.DataFrame:
    """Every cached day from `start` as one table: (Date, symbol) -> Open..Volume, PrevClose."""
    parts = []
    for f in sorted(folder.glob("*.csv")):
        if f.stem < start.replace("-", "") or not f.stem.isdigit():
            continue
        try:
            day = parse(f.read_text(encoding="utf-8"))
        except (OSError, ValueError, KeyError) as exc:
            print(f"skipped {f.name}: {exc}", file=sys.stderr)
            continue
        parts.append(day.assign(Date=pd.Timestamp(f.stem)))
    return pd.concat(parts).rename_axis("Symbol").reset_index()


def build(out: Path = OUT, start: str = "2005-01-01") -> dict:
    table = load_days(start=start)
    out.mkdir(parents=True, exist_ok=True)
    actions = {}
    for sym, g in table.groupby("Symbol", sort=False):
        g = g.sort_values("Date").set_index("Date")
        adj = adjust(g)
        if adj.attrs["actions"]:
            actions[sym] = adj.attrs["actions"]
        safe = "".join(c if c.isalnum() or c in "-_&" else "_" for c in sym).replace("&", "%26")
        adj.round(4).to_csv(out / f"{safe}.NS.csv", index_label="Date")
    (out / "_actions.json").write_text(json.dumps(actions, indent=0), encoding="utf-8")
    return {"stocks": int(table["Symbol"].nunique()), "days": int(table["Date"].nunique()),
            "first": str(table["Date"].min().date()), "last": str(table["Date"].max().date()),
            "adjusted_stocks": len(actions)}


def check(out: Path = OUT) -> list[dict]:
    """Known splits/bonuses: the adjusted file must show no fall of the split's size on the ex-date."""
    res = []
    for sym, day, _expected in KNOWN:
        path = out / f"{sym}.NS.csv"
        if not path.exists():
            res.append({"symbol": sym, "date": day, "ok": None, "why": "no file yet"})
            continue
        s = pd.read_csv(path, index_col=0, parse_dates=True)["Close"]
        if pd.Timestamp(day) not in s.index:
            res.append({"symbol": sym, "date": day, "ok": None, "why": "day not downloaded yet"})
            continue
        i = s.index.get_loc(pd.Timestamp(day))
        move = float(s.iloc[i] / s.iloc[i - 1] - 1)
        res.append({"symbol": sym, "date": day, "ok": abs(move) < 0.15, "move_pct": round(move * 100, 2)})
    return res


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args(argv)
    if not args.check:
        print(build())
    for r in check():
        print(r)
    return 0


if __name__ == "__main__":
    sys.exit(main())
