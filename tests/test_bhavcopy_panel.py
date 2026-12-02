"""research_bhavcopy_panel: per-stock price history from NSE daily files, adjusted for splits and bonuses."""
import pandas as pd
import pytest

import research_bhavcopy_panel as rbp


def rows(closes, prevs, vols=None):
    idx = pd.bdate_range("2018-05-28", periods=len(closes))
    vols = vols or [1000.0] * len(closes)
    return pd.DataFrame({"Open": closes, "High": closes, "Low": closes, "Close": closes, "Volume": vols,
                         "PrevClose": prevs}, index=idx)


def test_a_two_for_one_split_is_adjusted_out():
    # 200, 202, then split: trades at 100 with NSE's previous close shown as 101 (= 202 / 2)
    df = rows([200.0, 202.0, 100.0, 102.0], [198.0, 200.0, 101.0, 100.0], [1000.0, 1000.0, 2000.0, 2000.0])
    adj = rbp.adjust(df)
    assert list(adj["Close"]) == pytest.approx([100.0, 101.0, 100.0, 102.0])
    assert list(adj["Volume"]) == pytest.approx([2000.0, 2000.0, 2000.0, 2000.0])
    assert adj.attrs["actions"] == [("2018-05-30", pytest.approx(0.5))]


def test_small_gaps_like_normal_dividends_are_left_alone():
    df = rows([100.0, 101.0, 99.5], [99.0, 100.0, 99.0])          # 2% dividend-sized gap
    adj = rbp.adjust(df)
    assert list(adj["Close"]) == [100.0, 101.0, 99.5] and adj.attrs["actions"] == []


def test_missing_previous_close_never_adjusts():
    df = rows([100.0, 50.0], [99.0, float("nan")])
    assert list(rbp.adjust(df)["Close"]) == [100.0, 50.0]
