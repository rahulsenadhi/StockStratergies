"""PEAD historical backtest engine.

Reads events.parquet + price CSVs. Each new position gets 1/MAX_POSITIONS of equity
(capped by cash); no buy when all slots are used. A result is bought at the next trading
day's open, also when it came out on a non-trading day (e.g. a Saturday).
Exits at min(entry+60td, day_before_next_result). Long-only.
"""
from __future__ import annotations

import argparse
import math
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pandas as pd

from core.data_io import load_ohlcv
from core.edge_filters import pead_reaction_ok
from pead_portfolio import Portfolio, lookup_next_result

HOLD_DAYS = 60   # trading days
MAX_POSITIONS = 10


def _next_trading_day(idx: pd.DatetimeIndex, d: date) -> date | None:
    after = idx[pd.Series(idx.date) > d]
    return after[0].date() if len(after) else None


def _td_offset(idx: pd.DatetimeIndex, d: date, n: int) -> date | None:
    """Return the trading day n positions after d (in idx)."""
    pos = idx.searchsorted(pd.Timestamp(d))
    if pos + n >= len(idx):
        return None
    return idx[pos + n].date()


def _prev_trading_day(idx: pd.DatetimeIndex, d: date) -> date | None:
    before = idx[pd.Series(idx.date) < d]
    return before[-1].date() if len(before) else None


def _close_before(closes: pd.DataFrame, tk: str, result_date: date) -> float:
    """Last close before the result day (NaN when unknown)."""
    if tk not in closes.columns:
        return math.nan
    before = closes[tk].loc[:pd.Timestamp(result_date) - pd.Timedelta(days=1)].dropna()
    return float(before.iloc[-1]) if len(before) else math.nan


def _buy_results(p: Portfolio, events: pd.DataFrame, idx: pd.DatetimeIndex, ts: pd.Timestamp,
                 opens: pd.DataFrame, end: date, closes: pd.DataFrame | None = None) -> None:
    """Buy qualifying results from the previous trading day up to yesterday at today's open,
    only when the open is at or above the close before the result (core.edge_filters)."""
    today = ts.date()
    prev_td = _prev_trading_day(idx, today)
    if prev_td is None:
        return
    todays = events[(events["result_date"] >= prev_td) & (events["result_date"] < today)
                    & (events["qualifies_long"])]
    if todays.empty:
        return
    equity = p.equity_curve[-1][1] if p.equity_curve else p.cash
    slot = equity / MAX_POSITIONS
    for _, ev in todays.iterrows():
        tk = ev["ticker"]
        if len(p.open) >= MAX_POSITIONS:
            break
        if tk in p.open or tk not in opens.columns:
            continue
        px = opens.loc[ts, tk]
        if pd.isna(px) or px <= 0:
            continue
        if closes is not None and not pead_reaction_ok(float(px), _close_before(closes, tk, ev["result_date"])):
            continue
        shares = int(min(slot, p.cash) // float(px))
        if shares == 0:
            continue
        p.buy(ticker=tk, entry_date=today, entry_px=float(px), shares=shares,
              exit_due=_td_offset(idx, today, HOLD_DAYS) or end,
              sue=float(ev["sue"]), period_type=str(ev["period_type"]))


def run_backtest(
    events: pd.DataFrame,
    closes: pd.DataFrame,
    opens: pd.DataFrame,
    start: date,
    end: date,
    initial_cash: float = 1_000_000,
) -> dict[str, Any]:
    """Run the PEAD long-only backtest. Returns {trades, equity_curve, portfolio}."""
    events = events.copy()
    events["result_date"] = pd.to_datetime(events["result_date"]).dt.date
    events = events.sort_values("result_date")
    idx = closes.index

    p = Portfolio(cash=initial_cash)

    _mask = ((pd.Series(idx.date) >= start) & (pd.Series(idx.date) <= end)).values
    trading_days = idx[_mask]

    marks = closes.ffill()   # a held stock with no close today keeps its last price, not 0
    for ts in trading_days:
        today = ts.date()

        # 1. Exits first
        for tk in list(p.open):
            pos = p.open[tk]
            nxt = lookup_next_result(events, tk, after=pos.entry_date)
            sixty_td = _td_offset(idx, pos.entry_date, HOLD_DAYS)
            candidates = [d for d in [sixty_td] if d is not None]
            if nxt is not None:
                day_before = _prev_trading_day(idx, nxt)
                if day_before is not None and day_before > pos.entry_date:
                    candidates.append(day_before)
            if not candidates:
                continue
            exit_due = min(candidates)
            if today >= exit_due:
                if tk not in closes.columns:
                    continue
                exit_px = closes.loc[ts, tk]
                if pd.isna(exit_px):
                    continue
                reason = "60D" if exit_due == sixty_td else "NEXT_EARNINGS"
                p.close(tk, exit_date=today, exit_px=float(exit_px), reason=reason)

        # 2. Entries - results from the previous trading day up to yesterday
        #    (a Saturday result is bought on Monday)
        _buy_results(p, events, idx, ts, opens, end, closes)

        # 3. Mark to market
        mtm = p.cash
        for tk, pos in p.open.items():
            mark = marks.loc[ts, tk] if tk in marks.columns else math.nan
            mtm += pos.shares * (pos.entry_px if pd.isna(mark) else float(mark))
        p.equity_curve.append((today, mtm))

    return {
        "trades": pd.DataFrame(p.trades),
        "equity_curve": pd.DataFrame(p.equity_curve, columns=["date", "equity"]),
        "portfolio": p,
    }


def _load_price_panels(folder: str = "data/nse_bse",
                       tickers: set[str] | None = None) -> tuple[pd.DataFrame, pd.DataFrame]:
    ohlcv, _ = load_ohlcv(folder, whitelist=tickers)
    closes = pd.DataFrame({tk: df["Close"] for tk, df in ohlcv.items()}).sort_index()
    opens = pd.DataFrame({tk: df["Open"] for tk, df in ohlcv.items()}).sort_index()
    return closes, opens


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--events", default="pead_data/events.parquet",
                    help="saved results, kept current by the daily refresh")
    ap.add_argument("--start", default=date(2021, 1, 1), type=lambda s: date.fromisoformat(s))
    ap.add_argument("--end", default=date.today(), type=lambda s: date.fromisoformat(s))
    ap.add_argument("--flavor", default="both", choices=["Q", "A", "both"])
    ap.add_argument("--cash", type=float, default=1_000_000)
    ap.add_argument("--trades-out", default="pead_trades.csv")
    ap.add_argument("--equity-out", default="pead_equity.csv")
    ap.add_argument("--price-folder", default="data/nse_bse",
                    help="OHLCV folder (data/nse_bse is updated daily; momentum_edge_data stopped Jun 2026)")
    args = ap.parse_args()

    events = pd.read_parquet(args.events)
    if args.flavor != "both":
        events = events[events["period_type"] == args.flavor]

    closes, opens = _load_price_panels(folder=args.price_folder, tickers=set(events["ticker"]))
    result = run_backtest(
        events=events, closes=closes, opens=opens,
        start=args.start, end=args.end, initial_cash=args.cash,
    )

    # Attach result_date to each trade for the look-ahead audit:
    # per (ticker, entry_date), use the most recent events.result_date < entry_date.
    from pead_lookahead_audit import audit_trades

    if not result["trades"].empty:
        rd_per_ticker = {
            tk: events[events["ticker"] == tk].sort_values("result_date")
            for tk in result["trades"]["ticker"].unique()
        }
        result_dates = []
        for _, t in result["trades"].iterrows():
            tk_events = rd_per_ticker[t["ticker"]]
            prior = tk_events[tk_events["result_date"] < t["entry_date"]]
            result_dates.append(
                prior["result_date"].iloc[-1] if not prior.empty else t["entry_date"]
            )
        result["trades"]["result_date"] = result_dates

    audit_trades(result["trades"])

    result["trades"].to_csv(args.trades_out, index=False)
    result["equity_curve"].to_csv(args.equity_out, index=False)
    print(f"Wrote {len(result['trades'])} trades to {args.trades_out}")
    if not result["equity_curve"].empty:
        print(f"Final equity: {result['equity_curve']['equity'].iloc[-1]:,.0f}")
    else:
        print("Final equity: (no trading days in range)")

    from pead_diagnostics import compute_kpis, compute_decile_spread, attach_fwd_60d
    kpis = compute_kpis(result["equity_curve"], result["trades"])
    print("KPIs:", kpis)
    events_with_fwd = attach_fwd_60d(events, closes)
    spread = compute_decile_spread(events_with_fwd)
    spread.to_csv("pead_decile_spread.csv")
    pd.Series(kpis).to_csv("pead_kpis.csv")


if __name__ == "__main__":
    main()
