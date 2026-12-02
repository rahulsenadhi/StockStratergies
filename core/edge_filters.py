"""Entry filters for Momentum Edge and PEAD, added on 1 Dec 2026.

Chosen with research_edge_filters.py (edge_filter_research.json). Each one held in both the
early and the later years of past signals:

Momentum Edge - buy a breakout only when
  * it is above the 1-year high but NOT a new all-time high (45% of those won vs 32%),
  * the stock's daily price swings are moderate (20-day volatility <= 55% a year),
  * Nifty rose 3% or more over the last 3 months (63 trading days).
  Together: 49% won instead of 38%, 13% lost 15%+ instead of 25%.

PEAD - on top of the existing rule, buy only when
  * the stock is not a large company (market cap below ~Rs 1 lakh crore at Nifty 24,000),
  * the price at the buy (next open) is at or above the close before the result.
  Together: 76% won instead of 67% (45 past signals - a small sample).
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd


TRADING_DAYS_PER_YEAR = 252
VOLATILITY_WINDOW = 20
MOMENTUM_MAX_VOLATILITY = 0.55
NIFTY_3M_DAYS = 63
MOMENTUM_MIN_NIFTY_3M = 0.03
SAFE_PLAY_WITHIN_PCT = 4.0        # close at most this far below the 52-week high
SAFE_PLAY_STOP_PCT = 6.0          # stop below the buy price until the close passes that high
SAFE_PLAY_ATH_GAP = 0.999         # the 52-week high must be below the all-time high
# Size cut-offs near the 2024 AMFI lists (rank 100 ~ Rs 1 lakh cr, rank 250 ~ Rs 33,000 cr)
# when Nifty was ~24,000; on other days they scale with the Nifty level.
LARGE_CAP_CR = 100_000
MID_CAP_CR = 33_000
NIFTY_REFERENCE = 24_000


def volatility(close: pd.Series, window: int = VOLATILITY_WINDOW) -> pd.Series:
    """Yearly spread of daily log returns over the last `window` days (0.40 = 40% a year)."""
    log_ret = np.log(close.astype(float)).diff()
    return log_ret.rolling(window).std(ddof=0) * math.sqrt(TRADING_DAYS_PER_YEAR)


def nifty_3m_return(bench: pd.Series) -> pd.Series:
    return bench.astype(float).pct_change(NIFTY_3M_DAYS)


def _missing(x) -> bool:
    return x is None or (isinstance(x, float) and math.isnan(x))


def cap_group(mcap_cr: float | None, nifty_close: float) -> str:
    """'large' / 'mid' / 'small', or 'unknown' when the market cap is not known."""
    if _missing(mcap_cr):
        return 'unknown'
    scale = nifty_close / NIFTY_REFERENCE
    if mcap_cr >= LARGE_CAP_CR * scale:
        return 'large'
    return 'mid' if mcap_cr >= MID_CAP_CR * scale else 'small'


def market_cap_cr(values: dict, close: float) -> float | None:
    """Price x shares, shares from the yearly report (core.factor_checks._shares); None when unsafe."""
    from core.factor_checks import MIN_EPS_FOR_SHARES, _shares   # here: it needs lxml (not in the web's Python)
    eq, profit, eps = (values.get(k) for k in ('equity_capital', 'profit', 'eps'))
    if _missing(close) or any(_missing(v) for v in (eq, profit, eps)) or abs(eps) < MIN_EPS_FOR_SHARES or eq <= 0:
        return None
    shares = _shares(eq, profit, eps)
    return close * shares if shares else None


def momentum_skip_reason(is_new_ath: bool, volatility_20d: float, nifty_3m: float) -> str | None:
    """None when a Momentum Edge breakout may be bought, else the reason in plain words."""
    if is_new_ath:
        return 'New all-time high (past breakouts from below the old high did better)'
    if _missing(volatility_20d) or volatility_20d > MOMENTUM_MAX_VOLATILITY:
        return 'Price swings too big (over 55% a year)'
    if _missing(nifty_3m) or nifty_3m < MOMENTUM_MIN_NIFTY_3M:
        return 'Market weak (Nifty up less than 3% in 3 months)'
    return None


def safe_play_ok(close: float, high52: float, ath_prev: float, vol20: float, nifty_3m: float,
                 is_bull: bool) -> bool:
    """Momentum Edge "Safe play": buy early, 0..4% below the 52-week high, with the breakout's quality checks.

    research_prebreakout_variants.py (2017-2026, after charges): early buy within 4% (or the breakout)
    with a 6% stop until the breakout made 12.2% a year vs 8.6% for breakouts only, worst fall -18.9%
    vs -18.8%, 15%+ losses 10% of trades vs 17%. 2022-26 alone was equal (13.8%), so the gain is mostly
    from 2017-21; 39% of trades made money (more small stops).
    """
    if not is_bull or any(_missing(v) for v in (close, high52, ath_prev, vol20, nifty_3m)) or high52 <= 0:
        return False
    below_pct = (high52 - close) / high52 * 100
    return (0 <= below_pct <= SAFE_PLAY_WITHIN_PCT and high52 < ath_prev * SAFE_PLAY_ATH_GAP
            and vol20 <= MOMENTUM_MAX_VOLATILITY and nifty_3m >= MOMENTUM_MIN_NIFTY_3M)


def safe_play_stop(buy_price: float) -> float:
    """Sell if the close falls this low before the breakout."""
    return buy_price * (1 - SAFE_PLAY_STOP_PCT / 100)


def pead_reaction_ok(open_price: float, close_before_result: float) -> bool:
    """PEAD buy only when the buy price is at or above the close before the result."""
    if _missing(close_before_result) or close_before_result <= 0:
        return True
    return open_price >= close_before_result
