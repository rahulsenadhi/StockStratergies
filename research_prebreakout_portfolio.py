"""Momentum Edge portfolio test: buy before the 52-week-high breakout instead of (or as well as) on it.

  .venv/Scripts/python.exe research_prebreakout_portfolio.py   # writes prebreakout_portfolio.json

Runs the real momentum_edge_backtest.run_backtest (cash, 10 slots, scoring, exits unchanged) with a
different entry check per variant. The strategy file is not changed: its eligibility function is
swapped only inside this process.
  base           the live rule (breakout with volume, not a new all-time high, calm)
  early_X        setup checks F1-F6 pass, close 0..X% below the 52-week high, that high is below the
                 all-time high, 20-day volatility <= 55%  (no breakout or volume needed)
  early_X_or_brk early_X or the live breakout rule
Follow-up of research_prebreakout.py. Trade returns are before charges (as the strategy's own files).
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

import momentum_edge_backtest as meb
from research_prebreakout import setup_mask

ROOT = Path(__file__).resolve().parent
OUT = ROOT / 'prebreakout_portfolio.json'
LIVE_ELIGIBILITY = meb._entry_eligibility
SPLIT = date(2022, 1, 1)
BIG_LOSS_PCT = -15.0


def early_mask(ind: pd.DataFrame, cfg: dict, within: float) -> np.ndarray:
    c, e = ind['close'].to_numpy(dtype=float), ind['ema220'].to_numpy(dtype=float)
    h, ath = ind['high52w_s'].to_numpy(dtype=float), ind['ath_prev'].to_numpy(dtype=float)
    vol = ind['volatility_20d'].to_numpy(dtype=float)
    with np.errstate(invalid='ignore', divide='ignore'):
        dist = (c / h - 1) * 100
        ok = setup_mask(ind, cfg) & (dist >= -within) & (dist <= 0) & (c >= e)
        ok &= (~np.isnan(ath)) & (h < ath * 0.999)
        ok &= (~np.isnan(vol)) & (vol <= cfg['max_volatility_20d'])
    return ok


def variant(within: float | None, with_breakout: bool):
    def elig(ind: pd.DataFrame, cfg: dict) -> np.ndarray:
        live = LIVE_ELIGIBILITY(ind, cfg)
        if within is None:
            return live
        early = early_mask(ind, cfg, within)
        return early | live if with_breakout else early
    return elig


def trade_stats(trades: list[dict]) -> dict:
    if not trades:
        return {'trades': 0}
    p = pd.Series([t['PnL_Pct'] for t in trades], dtype=float)
    losses = p[p <= 0]
    return {'trades': int(len(p)), 'win_pct': round((p > 0).mean() * 100, 1), 'avg': round(p.mean(), 2),
            'avg_win': round(p[p > 0].mean(), 2) if (p > 0).any() else 0.0,
            'avg_loss': round(losses.mean(), 2) if len(losses) else 0.0,
            'big_loss_pct': round((p <= BIG_LOSS_PCT).mean() * 100, 1), 'worst': round(p.min(), 2)}


def part_cagr(s: pd.Series) -> float | None:
    yrs = (s.index[-1] - s.index[0]).days / 365.25
    return round(((s.iloc[-1] / s.iloc[0]) ** (1 / yrs) - 1) * 100, 1) if yrs > 0.5 else None


def run_one(name: str, elig, indicators, regime, benchmark) -> dict:
    meb._entry_eligibility = elig
    try:
        trades, curve = meb.run_backtest(indicators, regime, meb.CFG)
    finally:
        meb._entry_eligibility = LIVE_ELIGIBILITY
    m = meb.calculate_metrics(curve, trades, meb.CFG, benchmark)
    eq = pd.DataFrame(curve).set_index('Date')['Equity']
    split = pd.Timestamp(SPLIT)
    out = {'variant': name, 'cagr': m['cagr'], 'max_dd': m['max_drawdown'], 'sharpe': m['sharpe'],
           **trade_stats(trades),
           'early_years': {'cagr': part_cagr(eq[eq.index < split]),
                           **trade_stats([t for t in trades if t['Entry_Date'] < SPLIT])},
           'late_years': {'cagr': part_cagr(eq[eq.index >= split]),
                          **trade_stats([t for t in trades if t['Entry_Date'] >= SPLIT])}}
    print(json.dumps(out, default=str), flush=True)
    return out


def main() -> int:
    cfg = meb.CFG
    ohlcv, mtimes = meb.load_ohlcv(cfg)
    benchmark = meb.load_benchmark(cfg)
    regime = meb.build_regime_series(benchmark, cfg)
    indicators = meb.load_indicators_parallel(ohlcv, mtimes, cfg)
    runs = [('base', None, False), ('early_2', 2, False), ('early_4', 4, False), ('early_6', 6, False),
            ('early_4_or_breakout', 4, True)]
    results = [run_one(n, variant(w, b), indicators, regime, benchmark) for n, w, b in runs]
    OUT.write_text(json.dumps({'generated': date.today().isoformat(), 'results': results,
                               'notes': ['Trade returns before charges, as momentum_edge_trades.csv.',
                                         f'Early years = entries before {SPLIT}.']}, indent=1, default=str),
                   encoding='utf-8')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
