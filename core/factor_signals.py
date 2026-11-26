"""Every past signal a strategy's own rules produced, without cash or position limits.

Used by the factor research (research_factors.py). Strategy code is imported and
called, never changed. Returns are after charges (core.sell_rules.net_return).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date

import numpy as np
import pandas as pd

from core import sell_rules as sr
from momentum_edge_backtest import _entry_eligibility, _validate_seq_arrays
from ipo_edge_backtest import compute_base, simulate_stock_trades


@dataclass
class Signal:
    strategy: str
    ticker: str
    signal_date: date
    entry_date: date
    entry_price: float
    exit_date: date | None
    exit_price: float | None
    net_return_pct: float | None
    status: str                      # 'closed' | 'open'
    reason: str
    close_on_signal: float | None
    extra: dict = field(default_factory=dict)


# ---------------------------------------------------------------- Momentum Edge

def _first_valid_date(ind: pd.DataFrame, cfg: dict) -> pd.Timestamp | None:
    """First bar where the sequential pattern becomes valid (same walk as run_backtest)."""
    c = ind['close'].to_numpy(dtype=float)
    e = ind['ema220'].to_numpy(dtype=float)
    prev = False
    for k in range(len(c)):
        valid, _, _ = _validate_seq_arrays(c[:k + 1], e[:k + 1], cfg)
        if valid and not prev:
            return ind.index[k]
        prev = valid
    return None


def _bull_by_date(regime: pd.Series | None, dates: list[pd.Timestamp], cfg: dict) -> dict:
    if regime is None or not cfg.get('use_regime_filter', True):
        return {d: True for d in dates}
    aligned = regime.reindex(sorted(set(dates) | set(regime.index))).ffill()
    return {d: (True if pd.isna(aligned.loc[d]) else bool(aligned.loc[d])) for d in dates}


def _fill(open_px: float, close_px: float) -> float:
    return close_px if math.isnan(open_px) else open_px


def _ticker_signals(ticker: str, ind: pd.DataFrame, cfg: dict, costs, bull: dict,
                    next_global: dict, last_date: pd.Timestamp) -> list[Signal]:
    dates = ind.index
    o = ind['open'].to_numpy(dtype=float)
    c = ind['close'].to_numpy(dtype=float)
    e = ind['ema220'].to_numpy(dtype=float)
    eligible = _entry_eligibility(ind, cfg)
    first_valid = _first_valid_date(ind, cfg)
    stop_pct = cfg['stop_loss_pct']
    stop_reason = f"{int(stop_pct * 100)}% Hard Stop"
    out: list[Signal] = []
    open_sig: Signal | None = None
    queued = False
    pending: tuple[int, pd.Timestamp] | None = None   # (signal bar, expected entry date)

    def close_out(i: int, price: float, reason: str) -> None:
        nonlocal open_sig, queued
        open_sig.exit_date, open_sig.exit_price = dates[i].date(), price
        open_sig.net_return_pct = sr.net_return(open_sig.entry_price, price, costs)
        open_sig.status, open_sig.reason = 'closed', reason
        open_sig, queued = None, False

    for i, d in enumerate(dates):
        if open_sig is not None and queued:                   # 1. queued EMA exit at the open
            close_out(i, _fill(o[i], c[i]), '220 EMA Break')
        if pending is not None:                               # 2. entry at the open
            s_i, expected = pending
            pending = None
            price = _fill(o[i], c[i])
            if d == expected and price > 0:
                open_sig = Signal('momentum_edge', ticker, dates[s_i].date(), d.date(), price, None, None, None,
                                  'open', '', float(c[s_i]))
                out.append(open_sig)
        if open_sig is not None and not queued:               # 3. exits judged on the close
            if c[i] < open_sig.entry_price * (1 - stop_pct):
                close_out(i, float(c[i]), stop_reason)
            elif c[i] < e[i]:
                queued = True
        if (open_sig is None and eligible[i] and first_valid is not None and d >= first_valid
                and bull.get(d, True) and d != last_date):   # 4. new signal at the close
            pending = (i, next_global[d])
    return out


def momentum_signals(indicators: dict[str, pd.DataFrame], regime: pd.Series | None, cfg: dict,
                     costs: tuple[float, float]) -> list[Signal]:
    all_dates = sorted(set(d for ind in indicators.values() for d in ind.index))
    if not all_dates:
        return []
    next_global = {d: all_dates[k + 1] for k, d in enumerate(all_dates[:-1])}
    bull = _bull_by_date(regime, all_dates, cfg)
    out: list[Signal] = []
    for ticker in sorted(indicators):
        out += _ticker_signals(ticker, indicators[ticker], cfg, costs, bull, next_global, all_dates[-1])
    return out


def load_momentum_inputs() -> tuple[dict[str, pd.DataFrame], pd.Series | None, dict]:
    import momentum_edge_backtest as meb
    ohlcv, mtimes = meb.load_ohlcv(meb.CFG)
    regime = meb.build_regime_series(meb.load_benchmark(meb.CFG), meb.CFG)
    return meb.load_indicators_parallel(ohlcv, mtimes, meb.CFG), regime, meb.CFG


# ---------------------------------------------------------------- Monthly rotation

def _complete_months(benchmark: pd.Series, today: date) -> pd.Series:
    """Month-end closes; an unfinished last month is dropped (as step2 refuses to trade it)."""
    monthly = benchmark.resample('ME').last()
    month_end = monthly.index[-1]
    if pd.Timestamp(today) < month_end and benchmark.index[-1] < month_end:
        monthly = monthly.iloc[:-1]
    return monthly


def monthly_signals(closes: dict[str, pd.Series], benchmark: pd.Series, costs: tuple[float, float],
                    top_n: int = 10, today: date | None = None) -> list[Signal]:
    """Stocks ranked 1..top_n by 1-month return minus the benchmark's (RS > 0 only, as step2).

    Each is bought at that month-end close and judged at the next month-end close.
    """
    bench = _complete_months(benchmark.dropna().sort_index(), today or date.today())
    months = bench.index
    monthly = {t: s.dropna().sort_index().resample('ME').last() for t, s in closes.items()}
    out: list[Signal] = []
    for k in range(1, len(months)):
        prev, curr = months[k - 1], months[k]
        bench_ret = (bench.iloc[k] - bench.iloc[k - 1]) / bench.iloc[k - 1] * 100 if bench.iloc[k - 1] > 0 else 0
        scores = []
        for ticker, prices in monthly.items():
            p0, p1 = prices.get(prev), prices.get(curr)
            if p0 is None or p1 is None or pd.isna(p0) or pd.isna(p1):
                continue
            rs = ((p1 - p0) / p0 * 100 if p0 > 0 else 0) - bench_ret
            if rs > 0:
                scores.append((rs, ticker, float(p1)))
        scores.sort(key=lambda x: -x[0])
        nxt = months[k + 1] if k + 1 < len(months) else None
        for rank, (rs, ticker, price) in enumerate(scores[:top_n], start=1):
            exit_px = monthly[ticker].get(nxt) if nxt is not None else None
            done = exit_px is not None and not pd.isna(exit_px)
            out.append(Signal('monthly_rotation', ticker, curr.date(), curr.date(), price,
                              nxt.date() if done else None, float(exit_px) if done else None,
                              sr.net_return(price, float(exit_px), costs) if done else None,
                              'closed' if done else 'open', 'next month-end' if done else '', price,
                              {'rank': rank, 'rs': round(float(rs), 4)}))
    return out


def load_monthly_inputs(root) -> tuple[dict[str, pd.Series], pd.Series]:
    """Same stock list as step2 (data/*.csv), long closes from data/nse_bse, Nifty as benchmark."""
    from pathlib import Path
    root = Path(root)
    long_dir = root / 'data' / 'nse_bse'

    def close(path: Path) -> pd.Series:
        df = pd.read_csv(path, usecols=['Date', 'Close'], parse_dates=['Date'])
        return df.set_index('Date')['Close'].sort_index()

    from urllib.parse import quote
    closes = {}
    for f in sorted((root / 'data').glob('*.csv')):
        if f.stem == 'NIFTYBEES.NS':
            continue
        # The long files are saved URL-encoded (M&M.NS -> M%26M.NS.csv)
        for name in (f.name, quote(f.stem, safe='.-^') + '.csv'):
            if (long_dir / name).exists():
                closes[f.stem] = close(long_dir / name)
                break
    return closes, close(long_dir / '^NSEI.csv')


# ---------------------------------------------------------------- IPO Edge

def ipo_signals(ohlcv: dict[str, pd.DataFrame], cfg: dict, promoter: dict,
                costs: tuple[float, float]) -> list[Signal]:
    """Every setup the per-stock IPO simulation finds, before any portfolio cash limit.

    The backtest's "listed within max_ipo_age_days" rule is measured at each signal
    (entry bar position since listing), not today. The trade's own PnL_Pct already
    blends the partial sale, so charges are taken off it rather than off one exit price.
    """
    max_age = cfg.get('max_ipo_age_days', 252)
    round_trip = costs[0] + costs[1]
    out: list[Signal] = []
    for ticker in sorted(ohlcv):
        df = ohlcv[ticker]
        base = compute_base(df, cfg)
        if base is None or not base.get('liquidity_ok'):
            continue
        for t in simulate_stock_trades(ticker, df, base, cfg, promoter):
            entry_ts = pd.Timestamp(t['Entry_Date'])
            pos = df.index.get_loc(entry_ts)
            if pos >= max_age or pos < 1:
                continue
            is_open = str(t.get('Status')) == 'Open'
            out.append(Signal('ipo_edge', ticker, df.index[pos - 1].date(), entry_ts.date(), float(t['Entry_Price']),
                              None if is_open else t['Exit_Date'], None if is_open else t['Exit_Price'],
                              None if is_open else float(t['PnL_Pct']) - round_trip,
                              'open' if is_open else 'closed', str(t.get('Exit_Reason', '')),
                              float(df['Close'].iloc[pos - 1]), {'return_basis': 'trade_pnl_pct'}))
    return out


def load_ipo_inputs() -> tuple[dict[str, pd.DataFrame], dict, dict]:
    import ipo_edge_backtest as ieb
    return ieb.load_ohlcv(ieb.CFG['data_folder']), ieb._load_promoter_quality(ieb.CFG['promoter_quality_file']), ieb.CFG
