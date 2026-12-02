"""Momentum Edge entry filters added on 1 Dec 2026 (core/edge_filters.py).

A breakout is bought only when it is not a new all-time high, the 20-day volatility is at
most 55% a year, and Nifty rose 3%+ over 3 months. The row check and the fast vector check
must agree.
"""
import numpy as np
import pandas as pd
import pytest

import momentum_edge_backtest as meb

BASE = {'close': 110.0, 'sma50': 100.0, 'sma150': 90.0, 'ema220': 80.0, 'low52w': 50.0,
        'vol_avg50_s': 1000.0, 'volume': 2000.0, 'high52w_s': 105.0, 'choppiness_s': 40.0,
        'had_ema_dip_s': True, 'ath_prev': 120.0, 'volatility_20d': 0.30}


def ind(**changes):
    return pd.DataFrame([{**BASE, **changes}], index=pd.bdate_range('2025-01-01', periods=1))


def both(frame):
    row = frame.iloc[0]
    by_row = meb.check_filters(row, meb.CFG)[0] and meb.check_volume_and_breakout(row, meb.CFG)
    by_vector = bool(meb._entry_eligibility(frame, meb.CFG)[0])
    assert by_row == by_vector
    return by_vector


def test_breakout_below_the_old_all_time_high_is_bought():
    assert both(ind())


def test_new_all_time_high_is_skipped():
    assert not both(ind(ath_prev=108.0))


@pytest.mark.parametrize('vol, ok', [(0.55, True), (0.56, False), (np.nan, False)])
def test_big_price_swings_are_skipped(vol, ok):
    assert both(ind(volatility_20d=vol)) is ok


def test_filters_can_be_switched_off_in_cfg():
    cfg = {**meb.CFG, 'skip_new_ath': False, 'max_volatility_20d': None}
    frame = ind(ath_prev=108.0, volatility_20d=0.9)
    assert meb.check_volume_and_breakout(frame.iloc[0], cfg)
    assert bool(meb._entry_eligibility(frame, cfg)[0])


def test_indicators_include_20_day_volatility():
    idx = pd.bdate_range('2023-01-02', periods=450)
    close = pd.Series(100 * np.cumprod(np.r_[1.0, np.full(449, 1.001)]), index=idx)
    df = pd.DataFrame({'Open': close, 'High': close * 1.01, 'Low': close * 0.99, 'Close': close,
                       'Volume': 200_000.0}, index=idx)
    out = meb.compute_indicators(df, meb.CFG)
    assert 'volatility_20d' in out.columns
    assert out['volatility_20d'].iloc[-1] == pytest.approx(0.0, abs=1e-9)


def test_regime_needs_nifty_up_3pct_over_3_months():
    idx = pd.bdate_range('2020-01-01', periods=400)
    rising = pd.Series(np.linspace(10_000, 20_000, 400), index=idx)           # ~+5% per 63 days at the end
    assert bool(meb.build_regime_series(rising, meb.CFG).iloc[-1])
    flat_end = rising.copy()
    flat_end.iloc[-63:] = rising.iloc[-64]                                     # last 3 months flat
    assert not bool(meb.build_regime_series(flat_end, meb.CFG).iloc[-1])


def test_cfg_hash_changes_with_the_volatility_window():
    assert meb._cfg_hash(meb.CFG) != meb._cfg_hash({**meb.CFG, 'volatility_period': 30})


# ---- live scanner (master_dashboard) ----

def _smooth(n=40, step=1.001):
    return pd.Series(100 * np.cumprod(np.r_[1.0, np.full(n - 1, step)]))


def test_live_breakout_that_passes_stays_a_buy():
    from tests.test_modern_table import md
    assert md._momentum_rule_check('Breakout Today', _smooth(), 200.0, 0.05) == ('Breakout Today', 'OK')


def test_live_new_all_time_high_breakout_becomes_watch_zone_with_reason():
    from tests.test_modern_table import md
    close = _smooth()
    signal, why = md._momentum_rule_check('Breakout Today', close, float(close.iloc[-2]), 0.05)
    assert signal == 'Watch Zone' and 'all-time high' in why


def test_live_weak_market_blocks_the_buy_and_other_signals_keep_their_label():
    from tests.test_modern_table import md
    signal, why = md._momentum_rule_check('Breakout Today', _smooth(), 200.0, 0.01)
    assert signal == 'Watch Zone' and 'Nifty' in why
    assert md._momentum_rule_check('Near Breakout', _smooth(), 200.0, 0.01)[0] == 'Near Breakout'


def test_live_nifty_3m_is_unknown_with_short_history():
    from tests.test_modern_table import md
    assert np.isnan(md._nifty_3m_now(pd.Series([100.0] * 10)))
    assert md._nifty_3m_now(pd.Series(np.linspace(100, 110, 64))) == pytest.approx(0.10)


def test_live_safe_play_marks_a_calm_stock_just_below_its_52_week_high():
    from tests.test_modern_table import md
    close = _smooth()                                 # calm rise, last close ~103.97
    high52 = float(close.iloc[-1]) * 1.02             # 2% below the 52-week high
    assert md._safe_play_flag('Watch Zone', close, high52, 200.0, 0.05, True) is True
    assert md._safe_play_flag('Near Breakout', close, high52, 200.0, 0.05, True) is True
    assert md._safe_play_flag('Breakout Today', close, high52, 200.0, 0.05, True) is False   # normal buy
    assert md._safe_play_flag('Watch Zone', close, high52, high52, 0.05, True) is False      # high = all-time high
    assert md._safe_play_flag('Watch Zone', close, high52, 200.0, 0.05, False) is False      # bear market
    assert md._safe_play_flag('Watch Zone', close, high52 * 1.05, 200.0, 0.05, True) is False  # ~7% below
