"""Daily PEAD refresh: result dates and reported EPS come from cached yfinance earnings_dates.

NSE's old corporates-financial-results feed stopped updating after NSE moved results to
Integrated Filing (2025), and yfinance's quarterly_earnings now returns None, so the refresh
no longer depends on either.
"""
import json
from datetime import date
from pathlib import Path
from unittest.mock import patch

import pandas as pd
import pytest

import pead_downloader as pdl
from pead_events_store import append_events


def _earnings(rows):
    """yfinance-shaped earnings_dates: tz-aware index, Reported EPS (NaN = not yet reported)."""
    idx = pd.DatetimeIndex([pd.Timestamp(d, tz="America/New_York") for d, _ in rows], name="Earnings Date")
    return pd.DataFrame({"EPS Estimate": [1.0] * len(rows), "Reported EPS": [e for _, e in rows]}, index=idx)


SNAPSHOTS = {
    "RELIANCE.NS": {"earnings_dates": _earnings([("2027-01-20 06:00", float("nan")), ("2026-10-20 06:00", 15.0),
                                                 ("2026-07-20 06:00", 14.0), ("2026-04-21 06:00", 13.0)])},
    "INFY.NS": {"earnings_dates": _earnings([("2026-10-23 06:00", 19.3), ("2026-07-23 06:00", 19.2)])},
    "TCS.NS": {"earnings_dates": None},
}


def _stub_snapshot(ticker, max_age_days=7, force=False):
    if ticker == "DOWN.NS":   # real get_snapshot does not raise: yfinance errors become None attributes
        return {"earnings_dates": None, "income_stmt": None, "info": {}}
    return SNAPSHOTS.get(ticker, {})


def _stub_build_event(ticker, result_date, period_type, eps_actual):
    good = ticker == "RELIANCE.NS"
    return {
        "ticker": ticker, "sector": "IT", "result_date": result_date, "period_type": period_type,
        "eps_actual": eps_actual, "eps_history": [10, 11, 9, 10], "eps_expected": 10.0,
        "sue": 50.0 if good else 0.1, "piotroski": 8.0 if good else 5.0, "pb": 1.0 if good else 3.0,
        "price_at_result": 1500.0, "book_value": 1000.0, "pb_sector_median": float("nan"),
        "sue_decile": float("nan"), "qualifies_long": False, "qualifies_short": False,
    }


def _cfg(tmp_path, universe, today=date(2026, 11, 26)):
    return {
        "events_path": tmp_path / "events.parquet",
        "live_signals_path": tmp_path / "live_signals.csv",
        "status_path": tmp_path / "last_run_status.json",
        "universe": universe,
        "today": today,
    }


@pytest.fixture(autouse=True)
def _stubs():
    with patch("pead_downloader.get_snapshot", _stub_snapshot), \
         patch("pead_downloader.build_event", _stub_build_event), \
         patch("pead_downloader.filter_universe", lambda c, **kw: c):
        yield


def test_new_results_since_the_lookback_are_added(tmp_path: Path):
    summary = pdl.run_incremental(_cfg(tmp_path, ["RELIANCE.NS", "INFY.NS", "TCS.NS"]))
    df = pd.read_parquet(tmp_path / "events.parquet")
    got = sorted((t, str(d)[:10]) for t, d in zip(df["ticker"], df["result_date"]))
    # 150-day lookback from 26 Nov: July and October results; April too old; January not reported yet
    assert got == [("INFY.NS", "2026-07-23"), ("INFY.NS", "2026-10-23"),
                   ("RELIANCE.NS", "2026-07-20"), ("RELIANCE.NS", "2026-10-20")]
    assert summary["declared_count"] == 4 and summary["rows_written"] == 4 and summary["error"] is None
    assert summary["failed_tickers"] == ["TCS.NS"]     # no earnings dates at all is reported, not silent
    status = json.loads((tmp_path / "last_run_status.json").read_text())
    assert status["rows_written"] == 4


def test_saved_events_are_not_rebuilt_and_give_the_cohort(tmp_path: Path):
    saved = _stub_build_event("RELIANCE.NS", date(2026, 10, 20), "Q", 15.0)
    saved.update(sue_decile=10.0, pb_sector_median=2.0, qualifies_long=True)
    peers = [dict(_stub_build_event(f"P{i}.NS", date(2026, 10, 19), "Q", 1.0), sue=float(i)) for i in range(9)]
    append_events(tmp_path / "events.parquet", [saved, *peers])
    with patch("pead_downloader.build_event", wraps=_stub_build_event) as built:
        summary = pdl.run_incremental(_cfg(tmp_path, ["RELIANCE.NS", "INFY.NS"]))
    rebuilt = {(c.kwargs["ticker"], c.kwargs["result_date"]) for c in built.call_args_list}
    assert ("RELIANCE.NS", date(2026, 10, 20)) not in rebuilt
    df = pd.read_parquet(tmp_path / "events.parquet")
    infy_oct = df[(df["ticker"] == "INFY.NS") & (df["result_date"].astype(str).str[:10] == "2026-10-23")].iloc[0]
    assert infy_oct["sue_decile"] < 10   # ranked against the saved October events, not alone
    assert summary["rows_written"] == 3


def test_live_signals_list_recent_qualifying_events(tmp_path: Path):
    peers = [dict(_stub_build_event(f"P{i}.NS", date(2026, 10, 19), "Q", 1.0), sue=float(i)) for i in range(9)]
    append_events(tmp_path / "events.parquet", peers)
    pdl.run_incremental(_cfg(tmp_path, ["RELIANCE.NS", "INFY.NS"]))
    live = pd.read_csv(tmp_path / "live_signals.csv")
    assert list(live["ticker"]) == ["RELIANCE.NS"]
    assert str(live["result_date"].iloc[0])[:10] == "2026-10-20"


def test_every_ticker_failing_is_an_error(tmp_path: Path):
    with pytest.raises(RuntimeError, match="yfinance"):
        pdl.run_incremental(_cfg(tmp_path, ["DOWN.NS"]))
    status = json.loads((tmp_path / "last_run_status.json").read_text())
    assert "yfinance" in status["error"]


def test_filter_dropping_every_stock_is_an_error(tmp_path: Path):
    """No stock passing the filter means Yahoo data is missing, not a quiet day (29 Nov 2026)."""
    with patch("pead_downloader.filter_universe", lambda c, **kw: []):
        with pytest.raises(RuntimeError, match="filter"):
            pdl.run_incremental(_cfg(tmp_path, ["RELIANCE.NS", "INFY.NS"]))
    status = json.loads((tmp_path / "last_run_status.json").read_text())
    assert "filter" in status["error"]


def test_one_ticker_failing_is_counted_not_fatal(tmp_path: Path):
    summary = pdl.run_incremental(_cfg(tmp_path, ["DOWN.NS", "INFY.NS"]))
    assert summary["rows_written"] == 2 and summary["failed_tickers"] == ["DOWN.NS"]


def test_duplicate_yahoo_dates_build_one_event(tmp_path: Path):
    dup = {"DUP.NS": {"earnings_dates": _earnings([("2026-10-20 06:00", 15.0), ("2026-10-20 09:00", 15.0)])}}
    with patch.dict(SNAPSHOTS, dup):
        summary = pdl.run_incremental(_cfg(tmp_path, ["DUP.NS"]))
    assert summary["rows_written"] == 1


def test_sector_median_uses_only_events_known_by_the_result_day(tmp_path: Path):
    # A saved event reported AFTER INFY's July result must not set INFY's P/B median.
    later = dict(_stub_build_event("LATE.NS", date(2026, 8, 20), "Q", 1.0), pb=100.0)
    earlier = dict(_stub_build_event("EARLY.NS", date(2026, 7, 1), "Q", 1.0), pb=1.0)
    append_events(tmp_path / "events.parquet", [later, earlier])
    pdl.run_incremental(_cfg(tmp_path, ["INFY.NS"]))
    df = pd.read_parquet(tmp_path / "events.parquet")
    jul = df[(df["ticker"] == "INFY.NS") & (df["result_date"].astype(str).str[:10] == "2026-07-23")].iloc[0]
    assert jul["pb_sector_median"] == 2.0     # median of EARLY (1.0) and INFY itself (3.0); LATE ignored



def test_quiet_week_new_result_is_ranked_against_90_days(tmp_path: Path):
    """GRASIM case (13 Nov 2026): best result of a quiet week must reach the top decile."""
    week = [dict(_stub_build_event(f"W{i}.NS", date(2026, 10, 18), "Q", 1.0), sue=float(i), sue_decile=1.0)
            for i in range(2)]
    older = [dict(_stub_build_event(f"O{i}.NS", date(2026, 9, 1), "Q", 1.0), sue=float(i), sue_decile=5.0)
             for i in range(30)]
    append_events(tmp_path / "events.parquet", [*week, *older])
    only_oct = {"RELIANCE.NS": {"earnings_dates": _earnings([("2026-10-20 06:00", 15.0)])}}
    with patch.dict(SNAPSHOTS, only_oct, clear=True):
        summary = pdl.run_incremental(_cfg(tmp_path, ["RELIANCE.NS"]))
    df = pd.read_parquet(tmp_path / "events.parquet")
    row = df[df["ticker"] == "RELIANCE.NS"].iloc[0]
    assert row["sue_decile"] == 10 and bool(row["qualifies_long"])   # best of 33 results in 90 days
    assert summary["rows_written"] == 1


def test_saved_deciles_are_not_changed_by_a_late_result(tmp_path: Path):
    saved = dict(_stub_build_event("P0.NS", date(2026, 10, 21), "Q", 1.0), sue=1.0, sue_decile=7.0)
    append_events(tmp_path / "events.parquet", [saved])
    pdl.run_incremental(_cfg(tmp_path, ["RELIANCE.NS"]))      # adds RELIANCE 20 Oct, a day earlier
    df = pd.read_parquet(tmp_path / "events.parquet")
    assert df[df["ticker"] == "P0.NS"]["sue_decile"].iloc[0] == 7.0
