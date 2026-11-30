"""PEAD downloader on the wider candidate list (~900 stocks instead of 56).

- A stock with no saved result gets its full Yahoo history once (history_days), not just
  the 150-day lookback, so the backtest can use it.
- Yahoo is asked again each day only for stocks whose next result is due; others use
  the weekly cache (900 daily refetches would get throttled).
- rerank_all re-ranks every saved result with the live rule (no later result used).
"""
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

import pandas as pd
import pytest

import pead_downloader as pdl
from pead_events_store import append_events


def _earnings(rows):
    idx = pd.DatetimeIndex([pd.Timestamp(d, tz="America/New_York") for d, _ in rows], name="Earnings Date")
    return pd.DataFrame({"EPS Estimate": [1.0] * len(rows), "Reported EPS": [e for _, e in rows]}, index=idx)


TODAY = date(2026, 11, 26)
SNAPSHOTS = {
    # result reported 36 days ago: next one not due
    "RECENT.NS": {"earnings_dates": _earnings([("2026-10-21 06:00", 5.0), ("2026-07-21 06:00", 4.0),
                                               ("2024-01-20 06:00", 3.0)])},
    # last reported result 128 days ago: next one is due
    "DUE.NS": {"earnings_dates": _earnings([("2026-11-25 06:00", float("nan")), ("2026-07-21 06:00", 4.0),
                                            ("2025-01-20 06:00", 3.0)])},
}


def _event(ticker, result_date, period_type, eps_actual):
    return {
        "ticker": ticker, "sector": "IT", "result_date": result_date, "period_type": period_type,
        "eps_actual": eps_actual, "eps_history": [1, 1, 1, 1], "eps_expected": 1.0,
        "sue": float(eps_actual), "piotroski": 8.0, "pb": 1.0, "price_at_result": 10.0,
        "book_value": 10.0, "pb_sector_median": float("nan"), "sue_decile": float("nan"),
        "qualifies_long": False, "qualifies_short": False,
    }


def _cfg(tmp_path, universe, **kw):
    return {"events_path": tmp_path / "events.parquet", "live_signals_path": tmp_path / "live.csv",
            "status_path": tmp_path / "status.json", "universe": universe, "today": TODAY, **kw}


@pytest.fixture(autouse=True)
def _no_network_pb():
    """rerank_all recomputes P/B; never reach Yahoo from tests."""
    stub = {"sector": "IT", "price": 10.0, "book_value": 10.0, "pb": 1.0}
    with patch("pead_downloader.get_price_and_book_value", lambda t, as_of: stub):
        yield


@pytest.fixture()
def calls():
    seen = []

    def snap(ticker, max_age_days=7, force=False):
        seen.append((ticker, max_age_days))
        return SNAPSHOTS.get(ticker, {})

    with patch("pead_downloader.get_snapshot", snap), \
         patch("pead_downloader.build_event", _event), \
         patch("pead_downloader.filter_universe", lambda c, **kw: c):
        yield seen


def _dates(path):
    df = pd.read_parquet(path)
    return sorted((t, str(d)[:10]) for t, d in zip(df["ticker"], df["result_date"]))


def test_stock_new_to_pead_gets_full_history(tmp_path, calls):
    append_events(tmp_path / "events.parquet", [_event("RECENT.NS", date(2026, 10, 21), "Q", 5.0)])
    pdl.run_incremental(_cfg(tmp_path, ["RECENT.NS", "DUE.NS"], history_days=6 * 365))
    got = _dates(tmp_path / "events.parquet")
    assert ("DUE.NS", "2025-01-20") in got             # new stock: old result kept
    assert ("RECENT.NS", "2024-01-20") not in got      # known stock: only the normal lookback


def test_history_is_off_by_default(tmp_path, calls):
    pdl.run_incremental(_cfg(tmp_path, ["DUE.NS"]))
    assert ("DUE.NS", "2025-01-20") not in _dates(tmp_path / "events.parquet")


def test_yahoo_asked_daily_only_when_a_result_is_due(tmp_path, calls):
    pdl.run_incremental(_cfg(tmp_path, ["RECENT.NS", "DUE.NS"]))
    daily = {t for t, age in calls if age == pdl.SNAPSHOT_MAX_AGE_DAYS}
    assert daily == {"DUE.NS"}


def test_result_due_rules():
    recent = SNAPSHOTS["RECENT.NS"]["earnings_dates"]
    assert pdl.result_due(recent, TODAY) is False
    assert pdl.result_due(SNAPSHOTS["DUE.NS"]["earnings_dates"], TODAY) is True
    # a result day already passed but its EPS not in yet: due even if the last one was recent
    late = _earnings([("2026-11-20 06:00", float("nan")), ("2026-10-25 06:00", 5.0)])
    assert pdl.result_due(late, TODAY) is True
    assert pdl.result_due(_earnings([]), TODAY) is True


def test_rerank_all_uses_no_later_result(tmp_path):
    path = tmp_path / "events.parquet"
    start = date(2025, 1, 1)
    rows = [_event(f"S{i}.NS", start + timedelta(days=i % 3), "Q", float(i)) for i in range(12)]
    late_big = _event("LATE.NS", start + timedelta(days=4), "Q", 1000.0)
    append_events(path, rows + [late_big])
    n = pdl.rerank_all(path)
    df = pd.read_parquet(path).set_index("ticker")
    assert n == 13
    # S11 has the largest SUE among results up to its day; the later 1000 must not push it down
    assert df.loc["S11.NS", "sue_decile"] == 10
    assert df["pb_sector_median"].notna().all()


def test_new_stock_with_no_results_does_not_widen_daily_ranking(tmp_path, calls):
    """A stock that never produces a result is 'new' every day; ranking must not span 6 years daily."""
    seen = {}
    real = pdl._rank_new

    def spy(new_df, saved, start):
        seen["start"] = start
        return real(new_df, saved, start)

    append_events(tmp_path / "events.parquet", [_event("RECENT.NS", date(2026, 10, 21), "Q", 5.0)])
    with patch("pead_downloader._rank_new", spy):
        pdl.run_incremental(_cfg(tmp_path, ["RECENT.NS", "EMPTY.NS"], history_days=6 * 365))
    assert seen["start"] >= TODAY - timedelta(days=pdl.LOOKBACK_DAYS + 1)


def test_rerank_all_keeps_a_backup(tmp_path):
    path = tmp_path / "events.parquet"
    append_events(path, [_event("A.NS", date(2025, 1, 1), "Q", 1.0)])
    pdl.rerank_all(path)
    assert (tmp_path / "events.parquet.bak").exists()


def test_rerank_all_recomputes_pb_with_the_as_of_rule(tmp_path):
    """Results saved before the book-value fix carry today's book value; re-ranking fixes them."""
    path = tmp_path / "events.parquet"
    append_events(path, [_event("A.NS", date(2025, 1, 1), "Q", 1.0)])
    fixed = {"sector": "IT", "price": 30.0, "book_value": 15.0, "pb": 2.0}
    with patch("pead_downloader.get_price_and_book_value", lambda t, as_of: fixed):
        pdl.rerank_all(path)
    row = pd.read_parquet(path).iloc[0]
    assert row["pb"] == 2.0 and row["book_value"] == 15.0 and row["price_at_result"] == 30.0


def test_stocks_without_yahoo_piotroski_are_kept(tmp_path, calls):
    """Quality (company reports) decides a buy now, so the Yahoo annual-report check is off."""
    seen = {}

    def keep(candidates, **kw):
        seen.update(kw)
        return candidates

    with patch("pead_downloader.filter_universe", keep):
        pdl.run_incremental(_cfg(tmp_path, ["RECENT.NS"]))
    assert seen.get("require_piotroski") is False


def test_new_results_get_their_quality_group(tmp_path, calls):
    with patch("pead_downloader.quality_groups",
               lambda ev: pd.Series(["middle"] * len(ev), index=ev.index, dtype=object)):
        pdl.run_incremental(_cfg(tmp_path, ["DUE.NS"], history_days=6 * 365))
    df = pd.read_parquet(tmp_path / "events.parquet")
    assert not df.empty and (df["quality"] == "middle").all() and not df["qualifies_long"].any()
