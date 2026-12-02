"""Per-stock price files from NSE's daily files (bhavcopy), adjusted for splits, bonuses and big payouts.

  .venv/Scripts/python.exe research_bhavcopy_panel.py            # build data/nse_long/ from data/nse_bhavcopy/
  .venv/Scripts/python.exe research_bhavcopy_panel.py --check    # known splits and bonuses, before trusting it

NSE's files hold the traded prices of that day (not adjusted). Bonuses and splits come from NSE's own
corporate-action list (research_nse_actions.py; the files' previous-close field turned out NOT to be
adjusted on ex-dates, so it cannot be used). Prices before each ex-date are multiplied by its factor and
volumes divided by it; dividends are not adjusted. One-day falls of 40%+ left afterwards are listed in
_actions.json ("suspect_drops") for checking.
Every NSE-listed stock of every day is kept, including companies later delisted. A symbol that NSE
renamed is two stocks here. Output: data/nse_long/{SYMBOL}.NS.csv in the same layout as data/nse_bse
(Date,Open,High,Low,Close,Volume) and _actions.json (every adjustment applied). Research only.
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from core.bhavcopy import parse

ROOT = Path(__file__).resolve().parent
CACHE = ROOT / "data" / "nse_bhavcopy"
OUT = ROOT / "data" / "nse_long"
SUSPECT_DROP = -0.40
BREAK_RATIO = 0.03          # a day at 3% of the day before (or lower) is a unit change / data break
SPLIT_SIZES = (1 / 2, 1 / 3, 1 / 4, 1 / 5, 1 / 6, 1 / 8, 1 / 10, 2 / 3, 3 / 4, 4 / 5, 3 / 5, 2 / 5)
SPLIT_NEAR = 0.025          # within 2.5% of a standard split size = a split NSE's list missed
PRICE_COLS = ["Open", "High", "Low", "Close"]
KNOWN = [("TCS", "2018-05-31", 0.5), ("INFY", "2018-09-04", 0.5), ("RELIANCE", "2017-09-07", 0.5),
         ("RELIANCE", "2024-10-28", 0.5), ("INFY", "2015-06-15", 0.5)]


def adjust(df: pd.DataFrame, actions: list[tuple[str, float]]) -> pd.DataFrame:
    """Prices before each ex-date times its factor (volumes divided by it); rows must be in date order."""
    scale = np.ones(len(df))
    for ex, f in actions:
        scale[df.index < pd.Timestamp(ex)] *= f
    out = df[PRICE_COLS + ["Volume"]].astype(float).copy()
    out[PRICE_COLS] = out[PRICE_COLS].mul(scale, axis=0)
    out["Volume"] = out["Volume"] / scale
    return out


def repair(df: pd.DataFrame) -> pd.DataFrame:
    """After NSE's list: cut history before a unit break, adjust a missed split, keep other falls as real."""
    out = df.copy()
    for d, r in (out["Close"] / out["Close"].shift(1)).dropna().items():
        if r <= SUSPECT_DROP + 1 and r <= BREAK_RATIO:
            out = out[out.index >= d]
            continue
        if r <= SUSPECT_DROP + 1:
            k = next((k for k in SPLIT_SIZES if abs(r / k - 1) <= SPLIT_NEAR), None)
            if k is not None:
                early = out.index < d
                out.loc[early, PRICE_COLS] = out.loc[early, PRICE_COLS] * k
                out.loc[early, "Volume"] = out.loc[early, "Volume"] / k
    return out


def suspect_drops(df: pd.DataFrame, symbol: str) -> list[tuple[str, str, float]]:
    """One-day falls of 40% or more left after adjusting: real crashes or an action NSE's list missed."""
    ret = df["Close"].pct_change()
    return [(symbol, d.strftime("%Y-%m-%d"), round(float(r) * 100, 1)) for d, r in ret[ret <= SUSPECT_DROP].items()]


def day_files(folder: Path, start: str) -> dict[str, list[Path]]:
    """Cached day files from `start`, grouped by year (YYYY -> files in date order)."""
    by_year: dict[str, list[Path]] = {}
    for f in sorted(folder.glob("*.csv")):
        if f.stem.isdigit() and f.stem >= start.replace("-", ""):
            by_year.setdefault(f.stem[:4], []).append(f)
    return by_year


def load_days(files: list[Path]) -> pd.DataFrame:
    """The given day files as one table: Symbol, Date, Open..Volume (and PrevClose)."""
    parts = []
    for f in files:
        try:
            day = parse(f.read_text(encoding="utf-8"))
        except (OSError, ValueError, KeyError) as exc:
            print(f"skipped {f.name}: {exc}", file=sys.stderr)
            continue
        parts.append(day.astype("float32").assign(Date=pd.Timestamp(f.stem)))
    if not parts:
        return pd.DataFrame()
    return pd.concat(parts).rename_axis("Symbol").reset_index()


def _safe(sym: str) -> str:
    return "".join(c if c.isalnum() or c in "-_&" else "_" for c in sym).replace("&", "%26")


def _split_by_stock(by_year: dict[str, list[Path]], raw: Path) -> tuple[dict[str, int], set]:
    """Pass 1, one year in memory at a time: append each stock's raw rows to raw/{n}.csv."""
    ids: dict[str, int] = {}
    days: set = set()
    for year, files in by_year.items():
        table = load_days(files)
        if table.empty:
            continue
        days.update(table["Date"].unique())
        for sym, g in table.groupby("Symbol", sort=False):
            n = ids.setdefault(sym, len(ids))
            path = raw / f"{n}.csv"
            g.drop(columns="Symbol").to_csv(path, mode="a", header=not path.exists(), index=False)
        print(f"{year}: {len(files)} days, {len(ids)} stocks so far", file=sys.stderr)
    return ids, days


def build(out: Path = OUT, start: str = "2005-01-01") -> dict:
    """Two passes so memory stays small: split the day files by stock, then adjust one stock at a time."""
    raw = out / "_raw"
    if raw.exists():
        shutil.rmtree(raw)
    raw.mkdir(parents=True)
    ids, days = _split_by_stock(day_files(CACHE, start), raw)
    from research_nse_actions import load as load_actions
    acts = load_actions()
    used, suspects = {}, []
    for sym, n in ids.items():
        g = pd.read_csv(raw / f"{n}.csv", parse_dates=["Date"]).sort_values("Date").set_index("Date")
        adj = repair(adjust(g, acts.get(sym, [])))
        if sym in acts:
            used[sym] = acts[sym]
        suspects += suspect_drops(adj, sym)
        adj.round(4).to_csv(out / f"{_safe(sym)}.NS.csv", index_label="Date")
    shutil.rmtree(raw)
    (out / "_actions.json").write_text(json.dumps({"used": used, "suspect_drops": suspects}, indent=0), encoding="utf-8")
    return {"stocks": len(ids), "days": len(days),
            "first": str(pd.Timestamp(min(days)).date()) if days else None,
            "last": str(pd.Timestamp(max(days)).date()) if days else None,
            "adjusted_stocks": len(used), "suspect_drops": len(suspects)}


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
