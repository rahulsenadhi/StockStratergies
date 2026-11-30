"""PEAD database: every Yahoo fetch adds rows; nothing already saved is overwritten.

Yahoo keeps ~25 quarters of results and ~4 years of annual reports, and the snapshot
cache is replaced on each fetch, so without this older history is lost for good.
"""
import pickle
from datetime import date

import pandas as pd

from core import pead_store as ps


def _snap(eps=10.0, net_income=100.0, info=None):
    idx = pd.DatetimeIndex([pd.Timestamp("2026-01-20 06:00", tz="America/New_York"),
                            pd.Timestamp("2026-04-20 06:00", tz="America/New_York")], name="Earnings Date")
    return {
        "earnings_dates": pd.DataFrame({"EPS Estimate": [9.0, 11.0], "Reported EPS": [eps, float("nan")]}, index=idx),
        "income_stmt": pd.DataFrame({pd.Timestamp("2025-03-31"): [net_income]}, index=["Net Income"]),
        "balance_sheet": pd.DataFrame({pd.Timestamp("2025-03-31"): [500.0]}, index=["Stockholders Equity"]),
        "cashflow": None,
        "info": info if info is not None else {"sector": "IT", "marketCap": 5e10, "bookValue": 50.0},
    }


def test_record_saves_results_statements_and_info(tmp_path):
    db = tmp_path / "pead.sqlite3"
    ps.record("A.NS", _snap(), date(2026, 2, 1), db)
    e = ps.read_table("earnings", db_path=db)
    assert list(e["result_date"]) == ["2026-01-20", "2026-04-20"]
    assert e.loc[e.result_date == "2026-01-20", "reported_eps"].item() == 10.0
    assert pd.isna(e.loc[e.result_date == "2026-04-20", "reported_eps"].item())   # not reported yet
    s = ps.read_table("statements", ticker="A.NS", db_path=db)
    assert set(zip(s["statement"], s["item"], s["value"])) == {
        ("income_stmt", "Net Income", 100.0), ("balance_sheet", "Stockholders Equity", 500.0)}
    i = ps.read_table("info", db_path=db)
    assert i.iloc[0]["sector"] == "IT" and i.iloc[0]["book_value"] == 50.0 and i.iloc[0]["seen_on"] == "2026-02-01"


def test_first_saved_values_are_kept(tmp_path):
    """A later fetch with restated numbers must not change what was known earlier."""
    db = tmp_path / "pead.sqlite3"
    ps.record("A.NS", _snap(eps=10.0, net_income=100.0), date(2026, 2, 1), db)
    ps.record("A.NS", _snap(eps=12.0, net_income=120.0), date(2026, 3, 1), db)
    e = ps.read_table("earnings", db_path=db).set_index("result_date")
    assert e.loc["2026-01-20", "reported_eps"] == 10.0
    assert e.loc["2026-01-20", "first_seen"] == "2026-02-01" and e.loc["2026-01-20", "last_seen"] == "2026-03-01"
    s = ps.read_table("statements", db_path=db)
    assert s.loc[s.item == "Net Income", "value"].item() == 100.0
    assert len(ps.read_table("info", db_path=db)) == 2       # one info row per day seen


def test_eps_reported_later_fills_the_empty_value(tmp_path):
    db = tmp_path / "pead.sqlite3"
    later = _snap()
    later["earnings_dates"].iloc[1, 1] = 13.0
    ps.record("A.NS", _snap(), date(2026, 2, 1), db)
    ps.record("A.NS", later, date(2026, 4, 25), db)
    e = ps.read_table("earnings", db_path=db).set_index("result_date")
    assert e.loc["2026-04-20", "reported_eps"] == 13.0
    assert e.loc["2026-04-20", "eps_first_seen"] == "2026-04-25"


def test_missing_parts_are_skipped(tmp_path):
    db = tmp_path / "pead.sqlite3"
    ps.record("A.NS", {"earnings_dates": None, "income_stmt": None, "balance_sheet": None,
                       "cashflow": None, "info": {}}, date(2026, 2, 1), db)
    assert ps.read_table("earnings", db_path=db).empty
    assert ps.read_table("info", db_path=db).empty


def test_import_cache_reads_every_saved_snapshot(tmp_path):
    cache = tmp_path / "cache"
    cache.mkdir()
    for t in ("A.NS", "B.NS"):
        (cache / f"{t}.pkl").write_bytes(pickle.dumps({**_snap(), "fetched_at": date(2026, 1, 25)}))
    (cache / "BAD.NS.pkl").write_bytes(b"not a pickle")
    db = tmp_path / "pead.sqlite3"
    assert ps.import_cache(cache, db) == 2
    assert sorted(ps.read_table("earnings", db_path=db)["ticker"].unique()) == ["A.NS", "B.NS"]
