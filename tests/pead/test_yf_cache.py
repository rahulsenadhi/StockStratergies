"""Tests for core.yf_cache."""
import time
from pathlib import Path
from unittest.mock import patch

import pandas as pd
import pytest

from core import yf_cache


@pytest.fixture(autouse=True)
def _tmp_cache_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(yf_cache, "CACHE_DIR", tmp_path)
    yield tmp_path


def _fake_snap(label="A"):
    return {
        "earnings_dates": pd.DataFrame({"Reported EPS": [10.0]},
                                        index=pd.to_datetime(["2026-01-01"])),
        "income_stmt": pd.DataFrame({pd.Timestamp("2025-03-31"): [100]},
                                     index=["Net Income"]),
        "balance_sheet": pd.DataFrame(),
        "cashflow": pd.DataFrame(),
        "info": {"sector": "IT", "label": label},
    }


def test_get_snapshot_miss_triggers_fetch(_tmp_cache_dir):
    with patch.object(yf_cache, "_fetch_live") as mock_fetch:
        mock_fetch.return_value = _fake_snap("X")
        snap = yf_cache.get_snapshot("AAA.NS")
        assert snap["info"]["label"] == "X"
        assert mock_fetch.call_count == 1


def test_get_snapshot_hit_skips_fetch(_tmp_cache_dir):
    with patch.object(yf_cache, "_fetch_live") as mock_fetch:
        mock_fetch.return_value = _fake_snap("FIRST")
        yf_cache.get_snapshot("BBB.NS")
        assert mock_fetch.call_count == 1

    # Second call should NOT re-fetch
    with patch.object(yf_cache, "_fetch_live") as mock_fetch:
        mock_fetch.return_value = _fake_snap("SHOULD_NOT_SEE")
        snap = yf_cache.get_snapshot("BBB.NS")
        assert snap["info"]["label"] == "FIRST"
        assert mock_fetch.call_count == 0


def test_get_snapshot_stale_refetches(_tmp_cache_dir):
    with patch.object(yf_cache, "_fetch_live") as mock_fetch:
        mock_fetch.return_value = _fake_snap("OLD")
        yf_cache.get_snapshot("CCC.NS", max_age_days=7)

    # Backdate file mtime 8 days
    path = yf_cache._cache_path("CCC.NS")
    old = time.time() - (8 * 86400)
    import os
    os.utime(path, (old, old))

    with patch.object(yf_cache, "_fetch_live") as mock_fetch:
        mock_fetch.return_value = _fake_snap("NEW")
        snap = yf_cache.get_snapshot("CCC.NS", max_age_days=7)
        assert snap["info"]["label"] == "NEW"
        assert mock_fetch.call_count == 1


def test_get_snapshot_force_refetches(_tmp_cache_dir):
    with patch.object(yf_cache, "_fetch_live") as mock_fetch:
        mock_fetch.return_value = _fake_snap("V1")
        yf_cache.get_snapshot("DDD.NS")

    with patch.object(yf_cache, "_fetch_live") as mock_fetch:
        mock_fetch.return_value = _fake_snap("V2")
        snap = yf_cache.get_snapshot("DDD.NS", force=True)
        assert snap["info"]["label"] == "V2"
        assert mock_fetch.call_count == 1


def test_clear_single(_tmp_cache_dir):
    with patch.object(yf_cache, "_fetch_live") as mock_fetch:
        mock_fetch.return_value = _fake_snap()
        yf_cache.get_snapshot("EEE.NS")
        yf_cache.get_snapshot("FFF.NS")
    assert yf_cache.clear("EEE.NS") == 1
    assert yf_cache._cache_path("EEE.NS").exists() is False
    assert yf_cache._cache_path("FFF.NS").exists() is True


def test_clear_all(_tmp_cache_dir):
    with patch.object(yf_cache, "_fetch_live") as mock_fetch:
        mock_fetch.return_value = _fake_snap()
        yf_cache.get_snapshot("GGG.NS")
        yf_cache.get_snapshot("HHH.NS")
    assert yf_cache.clear() == 2


def test_failed_fetch_is_not_cached(_tmp_cache_dir):
    """yfinance errors come back as None attributes; caching that would hide results for days."""
    empty = {"earnings_dates": None, "income_stmt": None, "balance_sheet": None, "cashflow": None, "info": {}}
    with patch.object(yf_cache, "_fetch_live", side_effect=[empty, _fake_snap("LATER")]) as mock_fetch:
        assert yf_cache.get_snapshot("AAA.NS")["earnings_dates"] is None
        assert yf_cache.get_snapshot("AAA.NS")["info"]["label"] == "LATER"
        assert mock_fetch.call_count == 2
    assert not list(_tmp_cache_dir.glob("*.tmp"))


def _backdate(ticker, hours):
    import os
    old = time.time() - hours * 3600
    os.utime(yf_cache._cache_path(ticker), (old, old))


@pytest.mark.parametrize("missing", [
    {"earnings_dates": None},     # Yahoo refused only the earnings call (29 Nov 2026)
    {"info": {}},                 # empty info: market cap 0 drops the stock from the PEAD filter
    {"cashflow": None},           # missing statement: Piotroski check drops the stock
])
def test_partial_snapshot_is_kept_only_a_few_hours(_tmp_cache_dir, missing):
    """A half snapshot cached for 7 days hid every PEAD result for a week (29 Nov 2026).

    Keeping it a few hours stops repeat live calls within one run (a stock with truly no
    earnings dates, such as TECH.NS) while the next daily run tries Yahoo again.
    """
    partial = {**_fake_snap("PARTIAL"), **missing}
    with patch.object(yf_cache, "_fetch_live", side_effect=[partial, _fake_snap("LATER")]) as mock_fetch:
        assert yf_cache.get_snapshot("AAA.NS")["info"].get("label") in ("PARTIAL", None)
        yf_cache.get_snapshot("AAA.NS")
        assert mock_fetch.call_count == 1             # same run: no second live call
        _backdate("AAA.NS", yf_cache.PARTIAL_MAX_AGE_HOURS + 1)
        assert yf_cache.get_snapshot("AAA.NS")["info"]["label"] == "LATER"
        assert mock_fetch.call_count == 2


def test_complete_snapshot_still_kept_for_days(_tmp_cache_dir):
    with patch.object(yf_cache, "_fetch_live", return_value=_fake_snap("FULL")) as mock_fetch:
        yf_cache.get_snapshot("AAA.NS")
        _backdate("AAA.NS", yf_cache.PARTIAL_MAX_AGE_HOURS + 1)
        assert yf_cache.get_snapshot("AAA.NS")["info"]["label"] == "FULL"
        assert mock_fetch.call_count == 1


def test_fetch_records_which_parts_raised():
    """'No result dates' (None returned) differs from a refused call (raised): PEAD skips only the first."""
    class _T:
        info = {"marketCap": 1}
        earnings_dates = None
        income_stmt = balance_sheet = cashflow = pd.DataFrame({"a": [1]})

    class _Refused(_T):
        @property
        def earnings_dates(self):
            raise RuntimeError("Too Many Requests")

    with patch("core.yf_cache.yf.Ticker", lambda t: _T()):
        assert yf_cache._fetch_live("A.NS")["errors"] == []
    with patch("core.yf_cache.yf.Ticker", lambda t: _Refused()):
        assert yf_cache._fetch_live("A.NS")["errors"] == ["earnings_dates"]


def test_live_fetch_is_recorded_in_the_pead_database(_tmp_cache_dir, monkeypatch):
    from core import pead_store
    db = _tmp_cache_dir / "pead.sqlite3"
    monkeypatch.setattr(yf_cache, "STORE_DB", db)
    with patch("core.yf_cache._fetch_live", return_value=_fake_snap()):
        yf_cache.get_snapshot("A.NS")
    assert list(pead_store.read_table("earnings", db_path=db)["ticker"]) == ["A.NS"]


def test_database_error_does_not_break_the_fetch(_tmp_cache_dir, monkeypatch):
    monkeypatch.setattr(yf_cache, "STORE_DB", _tmp_cache_dir / "missing" / "\0bad")
    with patch("core.yf_cache._fetch_live", return_value=_fake_snap()):
        assert yf_cache.get_snapshot("A.NS")["info"]["sector"] == "IT"
