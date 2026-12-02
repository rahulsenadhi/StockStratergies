"""Entry filters added on 1 Dec 2026 from research_edge_filters.py (core/edge_filters.py)."""
import math

import numpy as np
import pandas as pd
import pytest

from core import edge_filters as ef


def test_volatility_is_yearly_spread_of_daily_log_returns():
    # alternating +1% / -1% days: daily log-return spread ~0.01, so ~0.01 * sqrt(252) a year
    close = pd.Series(100 * np.cumprod([1.0] + [1.01, 1 / 1.01] * 15))
    vol = ef.volatility(close, window=20)
    assert math.isnan(vol.iloc[19])                       # needs 20 returns (21 closes)
    assert vol.iloc[20] == pytest.approx(0.01 * math.sqrt(252), rel=0.01)


def test_flat_prices_have_zero_volatility():
    vol = ef.volatility(pd.Series([50.0] * 30), window=20)
    assert vol.iloc[-1] == 0.0


def test_nifty_3m_return_uses_63_trading_days():
    bench = pd.Series(np.linspace(100, 200, 100))
    ret = ef.nifty_3m_return(bench)
    assert math.isnan(ret.iloc[62])
    assert ret.iloc[63] == pytest.approx(bench.iloc[63] / bench.iloc[0] - 1)


@pytest.mark.parametrize('mcap, nifty, group', [
    (150_000, 24_000, 'large'), (100_000, 24_000, 'large'), (99_999, 24_000, 'mid'),
    (33_000, 24_000, 'mid'), (32_999, 24_000, 'small'),
    (60_000, 12_000, 'large'),                            # cut-offs halve when Nifty is half as high
    (None, 24_000, 'unknown'), (math.nan, 24_000, 'unknown'),
])
def test_cap_group_scales_cut_offs_with_nifty(mcap, nifty, group):
    assert ef.cap_group(mcap, nifty) == group


def test_market_cap_uses_shares_from_the_yearly_report():
    # equity capital 10 cr at face value Rs 10 = 1 cr shares; profit 50 cr / EPS 50 agrees
    values = {'equity_capital': 10.0, 'profit': 50.0, 'eps': 50.0}
    assert ef.market_cap_cr(values, 2_000.0) == pytest.approx(2_000.0)


@pytest.mark.parametrize('values', [
    {}, {'equity_capital': 10.0, 'profit': 50.0, 'eps': 0.5},     # EPS too small to trust
    {'equity_capital': 10.0, 'profit': -50.0, 'eps': 50.0},       # signs disagree
])
def test_market_cap_is_none_when_shares_are_unsafe(values):
    assert ef.market_cap_cr(values, 2_000.0) is None


def test_momentum_breakout_passes_when_all_checks_hold():
    assert ef.momentum_skip_reason(is_new_ath=False, volatility_20d=0.40, nifty_3m=0.05) is None


@pytest.mark.parametrize('kwargs, word', [
    ({'is_new_ath': True, 'volatility_20d': 0.40, 'nifty_3m': 0.05}, 'all-time high'),
    ({'is_new_ath': False, 'volatility_20d': 0.56, 'nifty_3m': 0.05}, 'swings'),
    ({'is_new_ath': False, 'volatility_20d': math.nan, 'nifty_3m': 0.05}, 'swings'),
    ({'is_new_ath': False, 'volatility_20d': 0.40, 'nifty_3m': 0.029}, 'Nifty'),
    ({'is_new_ath': False, 'volatility_20d': 0.40, 'nifty_3m': math.nan}, 'Nifty'),
])
def test_momentum_breakout_skip_reason_names_the_failed_check(kwargs, word):
    assert word in ef.momentum_skip_reason(**kwargs)


def test_pead_buy_needs_open_at_or_above_the_close_before_the_result():
    assert ef.pead_reaction_ok(open_price=100.0, close_before_result=100.0)
    assert not ef.pead_reaction_ok(open_price=99.9, close_before_result=100.0)
    assert ef.pead_reaction_ok(open_price=100.0, close_before_result=math.nan)   # unknown: no block


# ---------------------------------------------------------------- Safe play (early buy before the breakout)

GOOD = dict(close=97.0, high52=100.0, ath_prev=120.0, vol20=0.40, nifty_3m=0.05, is_bull=True)


def test_safe_play_takes_a_stock_0_to_4_pct_below_its_52_week_high():
    assert ef.safe_play_ok(**GOOD)
    assert ef.safe_play_ok(**{**GOOD, 'close': 96.0})          # exactly 4% below
    assert ef.safe_play_ok(**{**GOOD, 'close': 100.0})         # at the high, not above it
    assert not ef.safe_play_ok(**{**GOOD, 'close': 95.9})      # more than 4% below
    assert not ef.safe_play_ok(**{**GOOD, 'close': 100.5})     # already broke out: the normal buy


@pytest.mark.parametrize('change', [
    {'ath_prev': 100.0},              # the 52-week high is the all-time high
    {'ath_prev': math.nan},
    {'vol20': 0.56}, {'vol20': math.nan},
    {'nifty_3m': 0.02}, {'nifty_3m': math.nan},
    {'is_bull': False},
    {'high52': math.nan}, {'high52': 0.0},
])
def test_safe_play_needs_the_same_quality_checks_as_the_breakout(change):
    assert not ef.safe_play_ok(**{**GOOD, **change})


def test_safe_play_stop_is_6_pct_below_the_buy_price():
    assert ef.safe_play_stop(200.0) == pytest.approx(188.0)


def test_importing_edge_filters_does_not_load_the_company_report_parser():
    # portfolio_monitor runs under the web app's plain Python (no lxml); core.sell_plan imports this module.
    import subprocess
    import sys
    code = "import sys, core.edge_filters; print('core.factor_checks' in sys.modules)"
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "False"
