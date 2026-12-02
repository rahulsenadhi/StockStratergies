"""The PEAD idea on every NSE quarterly result since 2008, including companies later delisted.

  .venv/Scripts/python.exe research_pead_long.py      # needs data/nse_long and data/nse_results

Why: the live PEAD test has 45 trades, too few to trust. The live rule needs each company's earnings per
share history (to measure the surprise), which is not available for 2008-2020 or for dead companies.
So this test measures the surprise the way the market saw it: the stock's move on the first day it could
react to the filing, minus Nifty's move that day (research_nse_results.reaction_day). It tests the core
PEAD idea, not the exact live rule (no quality, price-to-book or size checks).

Each result:
  * reaction day: filing before 15:30 -> that day, else the next trading day
  * a big positive surprise: reaction at or above the 90th percentile of all results in the 365 days
    before (only earlier results, so no hindsight); a big negative one: at or below the 10th percentile
  * buy at the next day's open; sell at the close 60 trading days later or the day before the
    company's next result, whichever is first (as the live PEAD); charges as the live app
  * tradable that day: close >= Rs 50 and 30-day average volume >= 100,000 shares
  * "open_ok": the buy price is at or above the close before the reaction day (live PEAD's open check)
  * "market_up": Nifty closed above its 200-day average on the reaction day (reported, not a rule)

Reported per trade: return after charges and the return over Nifty in the same days, with ranges
(core.evidence); split 2008-2020 vs 2021 on, still listed vs gone. Every trade: data/pead_long_events.csv.
"""
from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

import momentum_edge_backtest as meb
import research_nse_results as rnr
from core import sell_rules as sr
from core.evidence import evidence
from research_bhavcopy_panel import _safe
from research_factors import _costs
from research_momentum_long import DAYS, LONG, ensure_nifty, trading_days

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "pead_long_research.json"
EVENTS_OUT = ROOT / "data" / "pead_long_events.csv"
HOLD_DAYS = 60
TOP_Q, BOTTOM_Q = 0.9, 0.1
WINDOW_DAYS = 365
MIN_EVENTS = 200            # earlier results needed before a cutoff is trusted
MIN_PRICE = 50.0
MIN_VOLUME = 100_000
VOLUME_DAYS = 30
MAX_GAP_DAYS = 7            # a reaction measured across a longer trading gap is not a one-day move
LATE_SPLIT = date(2021, 1, 1)
MARKET_DAYS = 200           # market check: Nifty above its 200-day average on the reaction day


def reaction(df: pd.DataFrame, nifty: pd.Series, day: pd.Timestamp) -> float | None:
    """Stock's % move on `day` minus Nifty's % move that day."""
    if day not in df.index:
        return None
    i = df.index.get_loc(day)
    if i == 0:
        return None
    prev = df.index[i - 1]
    if (day - prev).days > MAX_GAP_DAYS or day not in nifty.index or prev not in nifty.index:
        return None
    c = df["Close"]
    return float((c.iloc[i] / c.iloc[i - 1] - 1) - (nifty[day] / nifty[prev] - 1)) * 100


def trade(df: pd.DataFrame, day: pd.Timestamp, next_day: pd.Timestamp | None, hold: int) -> dict | None:
    """Buy at the open after `day`; sell at the close `hold` rows later or the day before `next_day`."""
    i = df.index.get_loc(day)
    e, x = i + 1, i + 1 + hold
    if x >= len(df):
        return None
    if next_day is not None:
        j = int(df.index.searchsorted(next_day)) - 1
        if j > e:
            x = min(x, j)
    entry, close_before = float(df["Open"].iloc[e]), float(df["Close"].iloc[i - 1])
    if not entry > 0:
        return None
    return {"entry_date": df.index[e], "entry": entry, "exit_date": df.index[x], "exit": float(df["Close"].iloc[x]),
            "open_ok": bool(entry >= close_before)}


def liquid(df: pd.DataFrame, day: pd.Timestamp) -> bool:
    i = df.index.get_loc(day)
    w = df.iloc[max(0, i - VOLUME_DAYS + 1):i + 1]
    return len(w) == VOLUME_DAYS and float(df["Close"].iloc[i]) >= MIN_PRICE and float(w["Volume"].mean()) >= MIN_VOLUME


def trailing_cut(ev: pd.DataFrame, q: float, window_days: int, min_events: int) -> np.ndarray:
    """For each row, the q-quantile of `reaction` over rows with `day` in the window_days before (not that day)."""
    order = np.argsort(ev["day"].to_numpy(), kind="stable")
    days = ev["day"].to_numpy()[order]
    vals = ev["reaction"].to_numpy(dtype=float)[order]
    cut_sorted = np.full(len(ev), np.nan)
    span = np.timedelta64(window_days, "D")
    for d in np.unique(days):
        lo, hi = np.searchsorted(days, d - span, "left"), np.searchsorted(days, d, "left")
        if hi - lo >= min_events:
            at = np.searchsorted(days, d, "left"), np.searchsorted(days, d, "right")
            cut_sorted[at[0]:at[1]] = np.quantile(vals[lo:hi], q)
    out = np.empty(len(ev))
    out[order] = cut_sorted
    return out


def market_up(close: pd.Series) -> pd.Series:
    """Nifty closed above its 200-day average that day (known at the close; False before 200 days)."""
    return close > close.rolling(MARKET_DAYS).mean()


def result_days() -> pd.DataFrame:
    """One row per company result: symbol, reaction day, the company's next reaction day."""
    days = [d.strftime("%Y-%m-%d") for d in trading_days(DAYS, "2008-01-01", "2026-12-31")]
    rows = []
    for e in rnr.load_events():
        rd = rnr.reaction_day(e["filed"], days)
        if rd is not None:
            rows.append({"symbol": e["symbol"], "day": pd.Timestamp(rd), "quarter_end": e["quarter_end"]})
    ev = pd.DataFrame(rows).sort_values(["symbol", "day", "quarter_end"]).drop_duplicates(["symbol", "day"], keep="last")
    ev["next_day"] = ev.groupby("symbol")["day"].shift(-1)
    return ev.reset_index(drop=True)


def _stock_rows(sym: str, evs: pd.DataFrame, nifty: pd.DataFrame, costs, alive: set) -> list[dict]:
    path = LONG / f"{_safe(sym)}.NS.csv"
    df = meb._load_csv(path) if path.exists() else None
    if df is None:
        return []
    out = []
    for ev in evs.itertuples(index=False):
        r = reaction(df, nifty["Close"], ev.day)
        if r is None:
            continue
        nd = None if pd.isna(ev.next_day) else ev.next_day
        t = trade(df, ev.day, nd, HOLD_DAYS)
        if t is None or t["entry_date"] not in nifty.index or t["exit_date"] not in nifty.index:
            continue
        net = sr.net_return(t["entry"], t["exit"], costs)
        n_ret = (nifty["Close"][t["exit_date"]] / nifty["Open"][t["entry_date"]] - 1) * 100
        out.append({"symbol": sym, "day": ev.day, "quarter_end": ev.quarter_end, "reaction": round(r, 3),
                    "liquid": liquid(df, ev.day), "open_ok": t["open_ok"], "entry_date": t["entry_date"],
                    "exit_date": t["exit_date"], "net": round(net, 3), "over_nifty": round(net - n_ret, 3),
                    "alive": f"{_safe(sym)}.NS" in alive, "market_up": bool(nifty["up"].get(ev.day, False))})
    return out


def scan(ev: pd.DataFrame) -> pd.DataFrame:
    ensure_nifty()
    nifty = meb._load_csv(LONG / "^NSEI.csv")
    nifty = nifty[nifty["Open"] > 0].copy()
    nifty["up"] = market_up(nifty["Close"])
    costs = _costs()
    alive = {p.stem for p in (ROOT / "data" / "nse_bse").glob("*.csv")}
    rows: list[dict] = []
    for k, (sym, evs) in enumerate(ev.groupby("symbol", sort=True), 1):
        rows += _stock_rows(sym, evs, nifty, costs, alive)
        if k % 500 == 0:
            print(f"  {k} companies, {len(rows)} results with prices", file=sys.stderr, flush=True)
    out = pd.DataFrame(rows)
    out["top_cut"] = trailing_cut(out, TOP_Q, WINDOW_DAYS, MIN_EVENTS)
    out["bottom_cut"] = trailing_cut(out, BOTTOM_Q, WINDOW_DAYS, MIN_EVENTS)
    return out


def _both(part: pd.DataFrame) -> dict:
    keys = ("n", "win_pct", "win_lo", "win_hi", "mean", "mean_lo", "mean_hi", "verdict", "text")
    net, over = evidence(list(part["net"]), "trades"), evidence(list(part["over_nifty"]), "trades")
    return {"after_charges": {k: net[k] for k in keys}, "over_nifty": {k: over[k] for k in keys}}


def report(t: pd.DataFrame) -> dict:
    t = t[t["liquid"] & t["top_cut"].notna()]
    top, bottom = t[t["reaction"] >= t["top_cut"]], t[t["reaction"] <= t["bottom_cut"]]
    live_like = top[top["open_ok"]]
    late = pd.Timestamp(LATE_SPLIT)
    return {
        "every_result": _both(t), "big_positive": _both(top), "big_negative": _both(bottom),
        "big_positive_open_ok (closest to live PEAD)": _both(live_like),
        "live_like_2008_2020": _both(live_like[live_like["day"] < late]),
        "live_like_2021_on": _both(live_like[live_like["day"] >= late]),
        "live_like_still_listed": _both(live_like[live_like["alive"]]),
        "live_like_gone_today": _both(live_like[~live_like["alive"]]),
        "live_like_market_up": _both(live_like[live_like["market_up"]]),
        "live_like_market_down": _both(live_like[~live_like["market_up"]]),
        "live_like_by_year": {str(y): _both(g) for y, g in live_like.groupby(live_like["day"].dt.year)},
    }


def main() -> int:
    ev = result_days()
    trades = scan(ev)
    EVENTS_OUT.parent.mkdir(parents=True, exist_ok=True)
    trades.to_csv(EVENTS_OUT, index=False)
    res = {"generated": date.today().isoformat(), "results_found": len(ev), "results_with_prices": len(trades),
           "companies": int(trades["symbol"].nunique()), "first": str(trades["day"].min().date()),
           "last": str(trades["day"].max().date()), **report(trades),
           "notes": ["Surprise = the stock's move on the reaction day minus Nifty's, not earnings per share.",
                     "Cutoffs use only results from the 365 days before; the first year has none and is skipped.",
                     "No cash or position limit: every qualifying result is counted once."]}
    OUT.write_text(json.dumps(res, indent=1, default=str), encoding="utf-8")
    print(json.dumps({k: v for k, v in res.items() if k != "live_like_by_year"}, indent=1, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
