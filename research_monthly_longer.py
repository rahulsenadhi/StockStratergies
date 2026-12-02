"""Monthly rotation tested over more years, with and without hindsight in the stock list.

  .venv/Scripts/python.exe research_monthly_longer.py      # writes monthly_longer_research.json

The live Monthly backtest (step2) uses 3 years of prices and TODAY's Nifty 50 list. Today's list is
made of stocks that already grew, so testing it on past years flatters the results (hindsight bias).
This research runs the same rule from 2017 on price files that start in 2016:
  rule      at each month-end, RS = stock's 1-month return minus Nifty's; buy the top 5 with RS > 0,
            equal weight, keep names that stay in the top 5; charges on every buy and sell
  list A    today's Nifty 50 (as live: hindsight)
  list B    each month, the 50 most traded stocks by median daily value over the previous 6 months
            (only data known then: no hindsight; companies that were later delisted are still missing)
Results: yearly return, worst fall, monthly evidence (core.evidence), halves 2017-2021 and 2022-2026,
and Nifty for the same months. Research only: no strategy file or rule is changed.
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from urllib.parse import quote

import pandas as pd

from core.evidence import evidence
from research_factors import _costs

ROOT = Path(__file__).resolve().parent
PRICES = ROOT / "data" / "nse_bse"
OUT = ROOT / "monthly_longer_research.json"
TOP_N = 5
LIQUID_N = 50
VALUE_DAYS = 126
MIN_HISTORY = 252
START = pd.Timestamp("2017-01-01")
SPLIT = pd.Timestamp("2022-01-01")


def load_prices() -> tuple[pd.DataFrame, pd.DataFrame]:
    closes, values = {}, {}
    for f in PRICES.glob("*.csv"):
        if f.stem.startswith("^"):
            continue
        try:
            df = pd.read_csv(f, usecols=["Date", "Close", "Volume"], parse_dates=["Date"]).dropna().set_index("Date")
        except (OSError, ValueError):
            continue
        if len(df) < MIN_HISTORY or df.index.has_duplicates:
            continue
        closes[f.stem] = df["Close"].astype(float)
        values[f.stem] = (df["Close"] * df["Volume"]).astype(float)
    return pd.DataFrame(closes).sort_index(), pd.DataFrame(values).sort_index()


def nifty() -> pd.Series:
    df = pd.read_csv(PRICES / "^NSEI.csv", usecols=["Date", "Close"], parse_dates=["Date"]).dropna()
    return df.set_index("Date")["Close"].astype(float).sort_index()


def month_ends(bench: pd.Series) -> list[pd.Timestamp]:
    last = bench.groupby(bench.index.to_period("M")).apply(lambda s: s.index[-1])
    return [d for d in last if d >= START - pd.offsets.MonthEnd(2)]


def liquid_lists(values: pd.DataFrame, closes: pd.DataFrame, ends: list[pd.Timestamp]) -> dict:
    """Point-in-time top 50 by median daily traded value over the 126 sessions before each month-end."""
    out = {}
    history = closes.notna().cumsum()
    for d in ends:
        window = values.loc[:d].tail(VALUE_DAYS)
        ok = history.loc[:d].iloc[-1] >= MIN_HISTORY
        med = window.median()[ok[ok].index].dropna()
        out[d] = list(med.sort_values(ascending=False).head(LIQUID_N).index)
    return out


def simulate(closes: pd.DataFrame, bench: pd.Series, ends: list[pd.Timestamp], lists: dict, costs) -> pd.Series:
    """Monthly account value (start 1.0) for the rotation on the given lists."""
    buy_c, sell_c = costs[0] / 100, costs[1] / 100
    px = closes.reindex(ends, method="ffill")
    bx = bench.reindex(ends, method="ffill")
    value, held, curve = 1.0, [], {}
    for k in range(1, len(ends) - 1):
        prev, now, nxt = ends[k - 1], ends[k], ends[k + 1]
        names = [t for t in lists[now] if t in px.columns]
        r1 = px.loc[now, names] / px.loc[prev, names] - 1
        rs = (r1 - (bx[now] / bx[prev] - 1)).dropna()
        picks = list(rs[rs > 0].sort_values(ascending=False).head(TOP_N).index)
        changed = len(set(picks) ^ set(held)) / (2 * TOP_N) if picks or held else 0.0
        value *= 1 - changed * (buy_c + sell_c)                        # charges on the swapped share of the account
        if picks:
            nr = (px.loc[nxt, picks] / px.loc[now, picks] - 1).fillna(0.0)
            value *= 1 + float(nr.mean()) * len(picks) / TOP_N           # empty slots stay in cash
        held = picks
        if now >= START:
            curve[nxt] = value
    return pd.Series(curve)


def _cagr(part: pd.Series) -> float | None:
    if len(part) < 13:
        return None
    y = (part.index[-1] - part.index[0]).days / 365.25
    return round(((part.iloc[-1] / part.iloc[0]) ** (1 / y) - 1) * 100, 1)


def _yearly(s: pd.Series) -> dict:
    last = s.groupby(s.index.year).last()
    prev = last.shift(1)
    prev.iloc[0] = float(s.iloc[0])
    return {int(y): round((float(last[y]) / float(prev[y]) - 1) * 100, 1) for y in last.index}


def summary(curve: pd.Series, bench: pd.Series) -> dict:
    first = curve.index[0] - pd.offsets.MonthEnd(1)
    curve = pd.concat([pd.Series({first: 1.0}), curve])
    b = bench.reindex(curve.index, method="ffill")
    monthly = curve.pct_change().dropna() * 100
    return {
        "start": curve.index[0].date().isoformat(), "end": curve.index[-1].date().isoformat(),
        "cagr": _cagr(curve), "max_dd": round(float((curve / curve.cummax() - 1).min() * 100), 1),
        "nifty_cagr": _cagr(b), "years": _yearly(curve), "nifty_years": _yearly(b),
        "cagr_2017_2021": _cagr(curve[curve.index < SPLIT]),
        "cagr_2022_2026": _cagr(curve[curve.index >= SPLIT - pd.offsets.MonthEnd(1)]),
        "monthly_evidence": evidence(list(monthly), "months"),
    }


def main() -> int:
    import step1_download_data as s1
    costs = _costs()
    closes, values = load_prices()
    bench = nifty()
    ends = month_ends(bench)
    today_list = []
    for t in s1.NIFTY_50_STOCKS:
        for name in (t, quote(t, safe=".-^")):
            if name in closes.columns:
                today_list.append(name)
                break
    res = {"generated": date.today().isoformat(), "costs_pct": costs, "today_nifty50_found": len(today_list),
           "A_today_nifty50_hindsight": summary(simulate(closes, bench, ends, {d: today_list for d in ends}, costs), bench),
           "B_top50_traded_point_in_time": summary(simulate(closes, bench, ends, liquid_lists(values, closes, ends), costs), bench),
           "notes": ["Price files start mid-2016, so tests start Jan 2017.",
                     "List B has no hindsight in membership, but companies delisted before today are missing.",
                     "Charges on the swapped part of the account each month; empty slots stay in cash."]}
    OUT.write_text(json.dumps(res, indent=1, default=str), encoding="utf-8")
    for k in ("A_today_nifty50_hindsight", "B_top50_traded_point_in_time"):
        r = res[k]
        print(k, {x: r[x] for x in ("start", "end", "cagr", "max_dd", "nifty_cagr", "cagr_2017_2021", "cagr_2022_2026")},
              r["monthly_evidence"]["text"])
    print("today's Nifty 50 found:", len(today_list))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
