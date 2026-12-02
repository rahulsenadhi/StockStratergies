"""research_pead_long: the PEAD idea on every NSE result since 2008, price reaction as the surprise."""
import numpy as np
import pandas as pd
import pytest

import research_pead_long as rpl


def bars(closes, opens=None, vols=None, start="2020-01-01"):
    idx = pd.bdate_range(start, periods=len(closes))
    opens = opens or closes
    vols = vols or [200_000.0] * len(closes)
    return pd.DataFrame({"Open": opens, "High": closes, "Low": closes, "Close": closes, "Volume": vols}, index=idx)


def test_reaction_is_the_stock_move_minus_the_nifty_move_that_day():
    df = bars([100.0, 110.0, 111.0])
    nifty = pd.Series([1000.0, 1020.0, 1020.0], index=df.index)
    assert rpl.reaction(df, nifty, df.index[1]) == pytest.approx(8.0)       # +10% stock, +2% Nifty
    assert rpl.reaction(df, nifty, df.index[0]) is None                     # no day before
    assert rpl.reaction(df, nifty, pd.Timestamp("2021-06-01")) is None       # stock did not trade that day


def test_trade_buys_next_open_and_sells_after_hold_days_or_before_next_result():
    closes = [100.0, 110.0] + [120.0] * 10
    opens = [100.0, 110.0, 112.0] + [120.0] * 9
    df = bars(closes, opens)
    t = rpl.trade(df, df.index[1], next_day=None, hold=5)
    assert t["entry_date"] == df.index[2] and t["entry"] == 112.0
    assert t["exit_date"] == df.index[7] and t["exit"] == 120.0
    assert t["open_ok"] is True                                              # 112 >= close before result (100)
    early = rpl.trade(df, df.index[1], next_day=df.index[5], hold=5)
    assert early["exit_date"] == df.index[4]                                 # day before the next result


def test_trade_marks_a_gap_below_the_close_before_the_result_and_needs_a_full_hold():
    df = bars([100.0, 95.0] + [96.0] * 10, [100.0, 95.0, 97.0] + [96.0] * 9)
    assert rpl.trade(df, df.index[1], None, 5)["open_ok"] is False
    assert rpl.trade(df, df.index[1], None, 50) is None                      # not enough later days yet


def test_liquid_uses_the_30_days_up_to_the_reaction_day():
    df = bars([60.0] * 40, vols=[0.0] * 20 + [200_000.0] * 20)
    assert rpl.liquid(df, df.index[39]) and not rpl.liquid(df, df.index[30])
    cheap = bars([40.0] * 40)
    assert not rpl.liquid(cheap, cheap.index[39])


def test_cutoff_uses_only_earlier_events():
    days = pd.to_datetime(["2020-01-01"] * 10 + ["2020-06-01"] * 10 + ["2020-07-01"])
    ev = pd.DataFrame({"day": days, "reaction": list(range(10)) + list(range(100, 110)) + [5]})
    cut = rpl.trailing_cut(ev, q=0.9, window_days=365, min_events=10)
    assert np.isnan(cut[0])                                                  # nothing earlier
    assert cut[10] == pytest.approx(np.quantile(range(10), 0.9))             # only the January events
    assert cut[20] == pytest.approx(np.quantile(list(range(10)) + list(range(100, 110)), 0.9))


def test_market_up_needs_200_days_and_a_close_above_the_average():
    close = pd.Series([100.0] * 199 + [101.0, 99.0])
    up = rpl.market_up(close)
    assert not up.iloc[198] and up.iloc[199] and not up.iloc[200]


def test_cutoff_forgets_events_older_than_the_window():
    days = pd.to_datetime(["2018-01-01"] * 10 + ["2020-01-01"])
    ev = pd.DataFrame({"day": days, "reaction": [1.0] * 10 + [2.0]})
    assert np.isnan(rpl.trailing_cut(ev, 0.9, 365, 10)[10])
