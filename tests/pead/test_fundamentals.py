import math
from datetime import date
from unittest.mock import MagicMock, patch

import pandas as pd
import pytest

from core.fundamentals import (
    get_quarterly_eps_history,
    get_annual_eps_history,
    get_piotroski_inputs,
    get_price_and_book_value,
)


def _make_earnings_dates_df():
    """Mirrors yfinance Ticker.earnings_dates: index = announce ts, col = Reported EPS."""
    return pd.DataFrame(
        {
            "EPS Estimate": [None] * 8,
            "Reported EPS": [100, 110, 95, 120, 130, 140, 125, 150],
            "Surprise(%)": [None] * 8,
        },
        index=pd.to_datetime(
            ["2024-03-31", "2024-06-30", "2024-09-30", "2024-12-31",
             "2025-03-31", "2025-06-30", "2025-09-30", "2025-12-31"]
        ),
    )


def _snap(**kw):
    base = {"earnings_dates": None, "income_stmt": None, "balance_sheet": None,
            "cashflow": None, "info": {}, "fetched_at": date.today()}
    base.update(kw)
    return base


@patch("core.fundamentals.get_snapshot")
def test_get_quarterly_eps_history_returns_last_4(mock_get):
    mock_get.return_value = _snap(earnings_dates=_make_earnings_dates_df())
    hist = get_quarterly_eps_history("RELIANCE.NS", as_of=date(2026, 1, 15))
    assert hist == [150, 125, 140, 130]


@patch("core.fundamentals.get_snapshot")
def test_get_quarterly_eps_history_filters_post_asof(mock_get):
    mock_get.return_value = _snap(earnings_dates=_make_earnings_dates_df())
    hist = get_quarterly_eps_history("RELIANCE.NS", as_of=date(2025, 4, 1))
    assert hist == [130, 120, 95, 110]


@patch("core.fundamentals.get_snapshot")
def test_get_quarterly_eps_history_empty(mock_get):
    mock_get.return_value = _snap(earnings_dates=pd.DataFrame())
    hist = get_quarterly_eps_history("ZZZ.NS", as_of=date(2026, 1, 1))
    assert hist == []


@patch("core.fundamentals.get_snapshot")
def test_get_price_and_book_value(mock_get):
    mock_get.return_value = _snap(info={
        "sector": "Energy",
        "bookValue": 500.0,
        "regularMarketPrice": 2500.0,
    })
    # today's info price/book only stand in for a result reported in the last few days
    info = get_price_and_book_value("ZZZ_NOLOCAL.NS", as_of=date.today())
    assert info["sector"] == "Energy"
    assert info["price"] == 2500.0
    assert info["book_value"] == 500.0
    assert math.isclose(info["pb"], 5.0)


def _balance(cols):
    """yfinance-shaped annual balance sheet: columns = fiscal year ends."""
    return pd.DataFrame({pd.Timestamp(d): {"Stockholders Equity": eq, "Ordinary Shares Number": sh}
                         for d, (eq, sh) in cols.items()})


def _px(folder, ticker, closes):
    folder.mkdir(parents=True, exist_ok=True)
    idx = pd.Index(pd.to_datetime(list(closes)), name="Date")
    pd.DataFrame({"Close": list(closes.values())}, index=idx).to_csv(folder / f"{ticker}.csv")


@patch("core.fundamentals.get_snapshot")
def test_price_comes_from_daily_prices_before_result_day(mock_get, tmp_path, monkeypatch):
    """data/nse_bse is updated daily; momentum_edge_data stopped in Jun 2026 and has ~160 stocks."""
    mock_get.return_value = _snap(info={"sector": "IT", "regularMarketPrice": 999.0},
                                  balance_sheet=_balance({"2026-03-31": (1000.0, 100.0)}))
    daily, old = tmp_path / "nse_bse", tmp_path / "momentum_edge_data"
    _px(daily, "AAA.NS", {"2026-11-10": 40.0, "2026-11-12": 50.0, "2026-11-13": 70.0})
    _px(old, "AAA.NS", {"2026-06-01": 30.0})
    _px(old, "BBB.NS", {"2026-11-11": 20.0})
    monkeypatch.setattr("core.fundamentals.PRICE_FOLDERS", (daily, old))
    got = get_price_and_book_value("AAA.NS", as_of=date(2026, 11, 13))
    assert got["price"] == 50.0 and math.isclose(got["pb"], 5.0)   # last close before the result day
    assert get_price_and_book_value("BBB.NS", as_of=date(2026, 11, 13))["price"] == 20.0


@patch("core.fundamentals.get_snapshot")
def test_book_value_is_from_last_balance_sheet_before_result(mock_get, tmp_path, monkeypatch):
    """Today's info.bookValue must not be used for a 2022 result (look-ahead)."""
    mock_get.return_value = _snap(info={"sector": "IT", "bookValue": 999.0},
                                  balance_sheet=_balance({"2021-03-31": (1000.0, 100.0),
                                                          "2025-03-31": (5000.0, 100.0)}))
    _px(tmp_path / "d", "AAA.NS", {"2022-01-10": 50.0})
    monkeypatch.setattr("core.fundamentals.PRICE_FOLDERS", (tmp_path / "d",))
    got = get_price_and_book_value("AAA.NS", as_of=date(2022, 1, 12))
    assert got["book_value"] == 10.0 and math.isclose(got["pb"], 5.0)


@patch("core.fundamentals.get_snapshot")
def test_no_balance_sheet_before_an_old_result_gives_no_pb(mock_get, tmp_path, monkeypatch):
    mock_get.return_value = _snap(info={"sector": "IT", "bookValue": 999.0, "regularMarketPrice": 1.0},
                                  balance_sheet=_balance({"2025-03-31": (5000.0, 100.0)}))
    _px(tmp_path / "d", "AAA.NS", {"2022-01-10": 50.0})
    monkeypatch.setattr("core.fundamentals.PRICE_FOLDERS", (tmp_path / "d",))
    assert math.isnan(get_price_and_book_value("AAA.NS", as_of=date(2022, 1, 12))["pb"])


@patch("core.fundamentals.get_snapshot")
def test_stale_or_unusable_local_price_is_not_used(mock_get, tmp_path, monkeypatch):
    """A June close must not price a November result; today's price must not price an old one."""
    mock_get.return_value = _snap(info={"sector": "IT", "bookValue": 10.0, "regularMarketPrice": 999.0})
    _px(tmp_path / "old", "AAA.NS", {"2026-06-01": 30.0})
    (tmp_path / "old" / "NOCLOSE.NS.csv").write_text("Date,Open\n2026-11-10,5\n")
    monkeypatch.setattr("core.fundamentals.PRICE_FOLDERS", (tmp_path / "old",))
    assert math.isnan(get_price_and_book_value("AAA.NS", as_of=date(2025, 11, 13))["price"])
    assert math.isnan(get_price_and_book_value("AAA.NS", as_of=date.today() - pd.Timedelta(days=30))["price"])
    got = get_price_and_book_value("NOCLOSE.NS", as_of=date(2025, 11, 13))
    assert math.isnan(got["price"])
