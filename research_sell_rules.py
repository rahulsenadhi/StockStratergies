"""Sell-rule research over past trades: success rates, safe (stop <= 8%) and risk sell plans.

For Momentum Edge, IPO Edge, Monthly rotation and PEAD: replay each past trade's daily prices
after the buy under 156 sell rules (core.sell_rules), choose rules walk-forward (earlier
trades) and score them on later trades, after Indian charges and slippage.  Also the
wait-to-recover time after a dip and success by buy-day features.

  python research_sell_rules.py      # writes sell_rules_research.json

Spec: docs/superpowers/specs/2026-11-15-sell-rule-research-design.md
"""
from __future__ import annotations

import sys
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

from core import sell_rules as sr
from core.exit_monitor import IST
from core.portfolio import DEFAULT_SETTINGS, _atomic_write

ROOT = Path(__file__).resolve().parent
OUT_NAME = "sell_rules_research.json"
VERSION = 1
POSITION_RUPEES = 100_000
SLIPPAGE_PCT = 0.1
EMA_BARS = 220
FEATURE_BARS = 20
SMALL_SAMPLE = 15
LOW_CONFIDENCE = 30
STRATEGIES = ("momentum_edge", "ipo_edge", "monthly_rotation", "pead")
OPEN_FILL = ("momentum_edge", "ipo_edge", "pead")   # bought at the entry-day open; Monthly buys at the close
PEAD_COLUMNS = {"ticker": "Ticker", "entry_date": "Entry_Date", "entry_price": "Entry_Price",
                "exit_date": "Exit_Date", "return_pct": "PnL_Pct", "hold_days": "Holding_Days"}
ENTRY_TOLERANCE_PCT = 2.0
NUMERIC_FEATURES = ("volatility_20d", "volume_surge", "ema_distance_pct", "price")


@dataclass
class Trade:
    ticker: str
    entry_date: pd.Timestamp
    entry_price: float
    as_traded_pct: float | None     # gross % from the trade file (includes partial bookings)
    holding_days: int | None
    exit_date: pd.Timestamp | None
    is_open: bool
    category: str | None


# ---------------------------------------------------------------- loading

def _num(v) -> float | None:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if np.isfinite(x) else None


def _trades_from_frame(df: pd.DataFrame, open_mask: pd.Series, category_col: str | None) -> list[Trade]:
    out = []
    for i, row in df.iterrows():
        entry = _num(row.get("Entry_Price"))
        date = pd.to_datetime(row.get("Entry_Date"), errors="coerce")
        if entry is None or entry <= 0 or pd.isna(date):
            continue
        days = _num(row.get("Holding_Days"))
        exit_date = pd.to_datetime(row.get("Exit_Date"), errors="coerce")
        out.append(Trade(str(row["Ticker"]), pd.Timestamp(date).normalize(), entry, _num(row.get("PnL_Pct")),
                         int(days) if days is not None else None,
                         None if pd.isna(exit_date) else pd.Timestamp(exit_date).normalize(), bool(open_mask.loc[i]),
                         str(row[category_col]) if category_col and pd.notna(row.get(category_col)) else None))
    return out


def load_trades(strategy: str, root: Path) -> list[Trade]:
    if strategy == "momentum_edge":
        df = pd.read_csv(root / "momentum_edge_trades.csv")
        return _trades_from_frame(df, pd.Series(False, index=df.index), "Entry_Type")
    if strategy == "ipo_edge":
        df = pd.read_csv(root / "ipo_edge_trades.csv")
        is_open = (df.get("Status", pd.Series("", index=df.index)).astype(str) == "Open") | \
                  (df.get("Exit_Reason", pd.Series("", index=df.index)).astype(str) == "Open")
        return _trades_from_frame(df, is_open, "Setup_Type")
    if strategy == "monthly_rotation":
        from core import rotation_trades
        df = rotation_trades.build(str(root / "rebalance_log.csv"), str(root / "data"))
        if df.empty:
            return []
        return _trades_from_frame(df, df["Result"].astype(str) == "Open", None)
    if strategy == "pead":
        df = pd.read_csv(root / "pead_trades.csv").rename(columns=PEAD_COLUMNS)
        return _trades_from_frame(df, df["Exit_Date"].isna(), None)
    raise ValueError(f"unknown strategy: {strategy}")


def price_frame(ticker: str, root: Path, strategy: str) -> pd.DataFrame | None:
    folders = ("ipo_data", "data/nse_bse") if strategy == "ipo_edge" else ("data/nse_bse",)
    for folder in folders:
        p = root / folder / f"{ticker}.csv"
        if not p.exists():
            continue
        try:
            df = pd.read_csv(p)
        except (OSError, ValueError):
            return None
        if "Date" not in df.columns or not set(sr.PRICE_COLS) <= set(df.columns):
            return None
        df["Date"] = pd.to_datetime(df["Date"], errors="coerce")
        df = df.dropna(subset=["Date"]).drop_duplicates("Date", keep="last").set_index("Date").sort_index()
        for c in sr.PRICE_COLS + (["Volume"] if "Volume" in df.columns else []):
            df[c] = pd.to_numeric(df[c], errors="coerce")
        ema = df["Close"].ewm(span=EMA_BARS, adjust=False).mean()
        ema.iloc[:EMA_BARS - 1] = np.nan          # not enough history for a 220-day line
        df["ema220"] = ema
        return df
    return None


def entry_reference(prices: pd.DataFrame, entry_date, strategy: str) -> float | None:
    """The price file's own price for the fill: entry-day open (Momentum, IPO) or the close on or
    before the entry day (Monthly)."""
    day = pd.Timestamp(entry_date)
    if strategy in OPEN_FILL:
        return _num(prices["Open"].get(day)) if day in prices.index else None
    before = prices[prices.index <= day]["Close"].dropna()
    return float(before.iloc[-1]) if len(before) else None


def sim_entry_price(trade: Trade, prices: pd.DataFrame, strategy: str) -> float | None:
    """Monthly entries come from dividend-adjusted closes (data/*.csv); re-base them onto the
    price file the simulation uses so a trade does not start with a phantom gain."""
    if strategy in OPEN_FILL:
        return trade.entry_price
    return entry_reference(prices, trade.entry_date, strategy)


def trade_path(prices: pd.DataFrame, entry_date, strategy: str) -> pd.DataFrame:
    """Bars a sell rule can act on: from the buy day for open fills (a stop order is live that day),
    from the next day for close fills."""
    day = pd.Timestamp(entry_date)
    mask = prices.index >= day if strategy in OPEN_FILL else prices.index > day
    return prices[mask].head(sr.HORIZON_DAYS).copy()


# ---------------------------------------------------------------- features, wait time, segments

def buy_day_features(prices: pd.DataFrame, entry_date) -> dict:
    """Known before the buy: bars strictly before the entry date (the buy fills at that day's open)."""
    hist = prices[prices.index < pd.Timestamp(entry_date)].dropna(subset=["Close"])
    out = {"volatility_20d": None, "volume_surge": None, "ema_distance_pct": None, "price": None}
    if hist.empty:
        return out
    close = hist["Close"]
    out["price"] = round(float(close.iloc[-1]), 2)
    rets = close.pct_change().dropna().tail(FEATURE_BARS)
    if len(rets) >= FEATURE_BARS:
        out["volatility_20d"] = round(float(rets.std() * 100), 3)
    if "Volume" in hist.columns:
        vol = hist["Volume"].dropna()
        if len(vol) > FEATURE_BARS and vol.iloc[-FEATURE_BARS - 1:-1].mean() > 0:
            out["volume_surge"] = round(float(vol.iloc[-1] / vol.iloc[-FEATURE_BARS - 1:-1].mean()), 3)
    if len(hist) >= EMA_BARS and pd.notna(hist["ema220"].iloc[-1]):
        out["ema_distance_pct"] = round(float((close.iloc[-1] / hist["ema220"].iloc[-1] - 1) * 100), 2)
    return out


def wait_time(paths: list[pd.DataFrame], entries: list[float]) -> dict:
    """Holding through a dip (no sell rule): for the deepest dip below the buy price, trading days
    from its first close below the buy price until a close is back at or above it."""
    dipped = recovered = never = still = 0
    days, dips = [], []
    for path, entry in zip(paths, entries):
        closes = path["Close"].dropna().to_numpy(dtype=float)[:sr.HORIZON_DAYS]
        below = np.flatnonzero(closes < entry)
        if below.size == 0:
            continue
        dipped += 1
        low = int(np.argmin(closes))
        dips.append((closes[low] / entry - 1) * 100)
        above_before = np.flatnonzero(closes[:low] >= entry)
        start = int(above_before[-1]) + 1 if above_before.size else 0      # start of the deepest dip
        back = np.flatnonzero(closes[low:] >= entry)
        if back.size:
            recovered += 1
            days.append(low + int(back[0]) - start)
        elif len(closes) >= sr.HORIZON_DAYS:
            never += 1                    # a full year of prices and still below the buy price
        else:
            still += 1                    # prices end before the horizon: still below at the latest price
    judged = recovered + never
    return {"dipped": dipped, "recovered": recovered, "never_recovered": never, "still_below": still,
            "median_days_to_recover": int(np.median(days)) if days else None,
            "never_recovered_pct": round(never / judged, 3) if judged else None,
            "median_dip_pct": round(float(np.median(dips)), 2) if dips else None}


def _segment_row(feature: str, bucket: str, idx: list[int], safe_oos: dict, current: dict) -> dict:
    rets = [safe_oos[i].ret_pct for i in idx]
    cur = [current[i] for i in idx if i in current]
    return {"feature": feature, "bucket": bucket, "n": len(idx),
            "safe_success": round(float(np.mean([r > 0 for r in rets])), 3),
            "safe_median": round(float(np.median(rets)), 2),
            "current_success": round(float(np.mean([r > 0 for r in cur])), 3) if cur else None,
            "small_sample": len(idx) < SMALL_SAMPLE}


def segments(features: list[dict], categories: list[str | None], category_name: str | None,
             safe_oos: dict[int, sr.TradeResult], current: dict[int, float]) -> list[dict]:
    rows = []
    for feat in NUMERIC_FEATURES:
        idx = [i for i in safe_oos if features[i].get(feat) is not None]
        if len(idx) < 3:
            continue
        vals = np.array([features[i][feat] for i in idx], dtype=float)
        q1, q2 = np.quantile(vals, [1 / 3, 2 / 3])
        groups = {"low": [], "middle": [], "high": []}
        for i, v in zip(idx, vals):
            groups["low" if v <= q1 else "middle" if v <= q2 else "high"].append(i)
        rows += [_segment_row(feat, b, g, safe_oos, current) for b, g in groups.items() if g]
    if category_name:
        by_cat: dict[str, list[int]] = {}
        for i in safe_oos:
            if categories[i] is not None:
                by_cat.setdefault(categories[i], []).append(i)
        rows += [_segment_row(category_name, c, g, safe_oos, current) for c, g in sorted(by_cat.items())]
    return rows


# ---------------------------------------------------------------- one strategy

def _as_traded(trade: Trade, costs) -> float | None:
    if trade.is_open or trade.as_traded_pct is None:
        return None
    return sr.net_return(100.0, 100.0 * (1 + trade.as_traded_pct / 100.0), costs)


def _bars_held(prices: pd.DataFrame | None, trade: Trade) -> int | None:
    """Trading days from the buy to the recorded sale (same unit as the simulated plans)."""
    if prices is None or trade.exit_date is None:
        return None
    return int(((prices.index > trade.entry_date) & (prices.index <= trade.exit_date)).sum())


def _plan(matrix, grid, dates, scored, style, mode) -> tuple[dict | None, dict]:
    rule = sr.choose(matrix, grid, scored, style)
    wf = sr.walk_forward(matrix, grid, dates, style, mode)
    if rule is None:
        return None, wf
    s = sr.stats(list(wf["oos"].values()))
    own_worst = sr.stats(sr._picked(matrix, rule, scored))["worst_return"]
    if own_worst is not None and (s["worst_return"] is None or own_worst < s["worst_return"]):
        s["worst_return"] = own_worst     # the published rule's own worst past trade, not only the pooled picks
    chosen = sum(1 for _, key in wf["picks"] if key == rule.key())
    return {"rule_key": rule.key(), "label": rule.label(), **s,
            "low_confidence": s["n"] < LOW_CONFIDENCE,
            "times_chosen": {"chosen": chosen, "periods": wf["periods"]}}, wf


def research_strategy(strategy: str, root: Path, costs: tuple[float, float], grid: list[sr.Rule] | None = None) -> dict:
    grid = grid or sr.build_grid()
    trades = load_trades(strategy, root)
    skipped: Counter = Counter()
    kept: list[Trade] = []
    paths, feats = [], []
    cache: dict[str, pd.DataFrame | None] = {}
    data_breaks: set[int] = set()
    data_cut = 0
    sim_entries: list[float] = []
    for t in trades:
        if t.ticker not in cache:
            cache[t.ticker] = price_frame(t.ticker, root, strategy)
        prices = cache[t.ticker]
        if prices is None:
            skipped["no_prices"] += 1
            continue
        ref = entry_reference(prices, t.entry_date, strategy)
        if strategy in OPEN_FILL and (ref is None or abs(t.entry_price / ref - 1) * 100 > ENTRY_TOLERANCE_PCT):
            skipped["price_mismatch"] += 1
            data_breaks.add(id(t))           # its recorded result rests on prices this file disagrees with
            continue
        entry = sim_entry_price(t, prices, strategy)
        if entry is None:
            skipped["no_prices"] += 1
            continue
        path, jump = sr.cut_at_jump(trade_path(prices, t.entry_date, strategy))
        if jump is not None and (t.is_open or t.exit_date is None or t.exit_date >= jump):
            data_breaks.add(id(t))           # the recorded result crosses the unadjusted split or bonus
        if len(prices[prices.index < t.entry_date]) < EMA_BARS:
            path["ema220"] = np.nan                   # EMA exit only with 220 bars before the buy
        reason = sr.check_entry(path, entry)
        if reason:
            skipped["price_jump" if jump is not None and reason == "too_few_bars" else reason] += 1
            if reason == "price_mismatch":
                data_breaks.add(id(t))
            continue
        data_cut += jump is not None
        sim_entries.append(entry)
        kept.append(t)
        paths.append(path)
        feats.append(buy_day_features(prices, t.entry_date))

    mode = "split" if strategy == "ipo_edge" else "yearly"
    dates = [t.entry_date for t in kept]
    entries = sim_entries
    matrix = sr.results_matrix(paths, entries, grid, costs)
    scored = list(range(len(kept)))
    safe, safe_wf = _plan(matrix, grid, dates, scored, "safe", mode)
    risk, risk_wf = _plan(matrix, grid, dates, scored, "risk", mode)

    current = {i: r for i, t in enumerate(kept) if (r := _as_traded(t, costs)) is not None}
    bars_held = {i: _bars_held(cache[t.ticker], t) for i, t in enumerate(kept)}
    all_closed = [_as_traded(t, costs) for t in trades if id(t) not in data_breaks]
    as_traded = sr.stats([sr.TradeResult(r, 0, "as_traded", False) for r in all_closed if r is not None])
    as_traded.pop("median_days_held", None)
    as_traded.pop("open_at_horizon", None)
    oos_set = safe_wf["oos"] if safe else risk_wf["oos"]
    current_rule = sr.stats([sr.TradeResult(current[i], bars_held[i] or 0, "as_traded", False)
                             for i in oos_set if i in current])
    years = sorted({d.year for d in dates})
    if mode == "split":
        validation = ("Each plan was picked using the first 60% of trades and checked on the last 40% "
                      "it had not seen (only about 1 year of data).")
    elif safe_wf["picks"]:
        first, last = safe_wf["picks"][0][0], safe_wf["picks"][-1][0]
        span = first if first == last else f"{first}-{last}"
        validation = f"Each plan was picked using earlier years and checked on a later year it had not seen ({span})."
    else:
        validation = "Not enough earlier trades yet to check the plans on years they had not seen."
    category_name = {"momentum_edge": "entry_type", "ipo_edge": "setup_type"}.get(strategy)
    return {
        "strategy": strategy, "trades": len(trades), "scored": len(kept), "skipped": dict(skipped), "data_cut": data_cut,
        "history": f"{years[0]}-{years[-1]}" if years else None,
        "short_history": strategy == "ipo_edge", "validation": validation,
        "as_traded": as_traded, "current_rule": current_rule,
        "safe_plan": safe, "risk_plan": risk,
        "safe_beats_current": bool(safe and safe["success_rate"] is not None
                                   and current_rule["success_rate"] is not None
                                   and safe["success_rate"] > current_rule["success_rate"]),
        "wait_time": wait_time(paths, entries),
        "segments": segments(feats, [t.category for t in kept], category_name,
                             safe_wf["oos"] if safe else {}, current),
    }


# ---------------------------------------------------------------- entry point

def _summary(name: str, res: dict) -> str:
    if "error" in res:
        return f"{name}: ERROR {res['error']}"
    at = (res.get("as_traded") or {}).get("success_rate")
    safe, risk = res.get("safe_plan"), res.get("risk_plan")
    s = f"safe {safe['rule_key']} {safe['success_rate']} (n={safe['n']})" if safe else "safe none"
    r = f"risk {risk['rule_key']} mean {risk['mean_return']}% (n={risk['n']})" if risk else "risk none"
    return f"{name}: {res.get('scored')}/{res.get('trades')} trades, as traded {at}, {s}, {r}"


def main(argv: list[str] | None = None, root: Path = ROOT) -> int:
    root = Path(root)
    charges = DEFAULT_SETTINGS["charges"]
    costs = sr.cost_pcts(charges, POSITION_RUPEES, SLIPPAGE_PCT)
    results = {}
    for name in STRATEGIES:
        try:
            results[name] = research_strategy(name, root, costs)
        except Exception as exc:  # one strategy's bad file must not block the others
            results[name] = {"error": f"{type(exc).__name__}: {exc}"}
        print(f"research_sell_rules: {_summary(name, results[name])}")
    doc = {"version": VERSION, "generated_at": datetime.now(IST).isoformat(timespec="seconds"),
           "assumptions": {"position_rupees": POSITION_RUPEES, "slippage_pct": SLIPPAGE_PCT,
                           "horizon_days": sr.HORIZON_DAYS, "charges_as_of": charges.get("as_of"),
                           "buy_cost_pct": round(costs[0], 4), "sell_cost_pct": round(costs[1], 4)},
           "strategies": results}
    _atomic_write(root / OUT_NAME, doc)
    print(f"research_sell_rules: wrote {root / OUT_NAME}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
