"""PEAD filters added on 1 Dec 2026 (core/edge_filters.py, research_edge_filters.py).

- Large companies (market cap ~Rs 1 lakh crore and up at Nifty 24,000) are not bought.
- A result is bought only when the next open is at or above the close before the result.
"""
from datetime import date

import pandas as pd

import pead_backtest as pb
import pead_downloader as pdl
import pead_quality as pq
from pead_cohort import mark_qualifies
from tests.pead.test_downloader_wider import _cfg, calls  # noqa: F401  (calls = fixture: no network)


def _ranked(sizes):
    n = len(sizes)
    return pd.DataFrame({"ticker": [f"S{i}.NS" for i in range(n)], "sue_decile": [10] * n,
                         "pb": [1.0] * n, "pb_sector_median": [2.0] * n, "quality": ["high"] * n,
                         "size": sizes})


def test_large_companies_are_not_bought():
    out = mark_qualifies(_ranked(["large", "mid", "small", "unknown"]))
    assert list(out["qualifies_long"]) == [False, True, True, True]


def test_results_saved_before_sizes_existed_are_still_judged():
    out = mark_qualifies(_ranked(["mid"]).drop(columns="size"))
    assert out["qualifies_long"].all()


def test_size_groups_scale_cut_offs_with_nifty(monkeypatch):
    asked = []

    def mcaps_for(ticker, days, prices, sid):
        asked.append(ticker)
        return {d: 60_000.0 for d in days}

    monkeypatch.setattr(pq, "_snapshot_id", lambda: "snap1")
    monkeypatch.setattr(pq, "_mcaps_for", mcaps_for)
    nifty = pd.Series([24_000.0, 12_000.0], index=pd.to_datetime(["2025-01-02", "2025-06-02"]))
    monkeypatch.setattr(pq, "_nifty_closes", lambda: nifty)
    ev = pd.DataFrame({"ticker": ["A.NS", "A.NS"], "result_date": [date(2025, 1, 5), date(2025, 6, 5)],
                       "price_at_result": [100.0, 100.0]}, index=[3, 4])
    got = pq.size_groups(ev)
    # Rs 60,000 cr is mid at Nifty 24,000 but large at Nifty 12,000 (cut-off halves)
    assert list(got) == ["mid", "large"] and list(got.index) == [3, 4]
    assert asked == ["A.NS"]


def test_size_groups_without_company_reports_is_unknown(monkeypatch):
    monkeypatch.setattr(pq, "_snapshot_id", lambda: None)
    ev = pd.DataFrame({"ticker": ["A.NS"], "result_date": [date(2025, 1, 5)], "price_at_result": [1.0]})
    assert list(pq.size_groups(ev)) == ["unknown"]


def _panel(opens_after, close_before=100.0):
    dates = pd.bdate_range("2026-02-23", periods=90)       # result on 2 Mar = 6th day
    closes = pd.DataFrame({"R.NS": [close_before] * 90}, index=dates)
    opens = closes.copy()
    opens.iloc[6:, 0] = opens_after                          # every open from the buy day on
    return closes, opens


def _run(opens_after):
    closes, opens = _panel(opens_after)
    ev = pd.DataFrame([{"ticker": "R.NS", "result_date": date(2026, 3, 2), "period_type": "Q", "sue": 3.0,
                        "qualifies_long": True}])
    return pb.run_backtest(ev, closes, opens, date(2026, 3, 1), date(2026, 6, 30))["trades"]


def test_open_below_the_close_before_the_result_is_not_bought():
    assert _run(99.0).empty


def test_open_at_the_close_before_the_result_is_bought():
    trades = _run(100.0)
    assert len(trades) == 1 and trades.iloc[0]["entry_date"] == date(2026, 3, 3)


def test_add_sizes_marks_saved_results_again_and_keeps_a_backup(tmp_path, monkeypatch):
    path = tmp_path / "events.parquet"
    ev = _ranked(["unknown", "unknown"]).assign(result_date=[date(2025, 1, 5)] * 2, price_at_result=1.0,
                                                qualifies_long=True, qualifies_short=False)
    ev.drop(columns="size").to_parquet(path, index=False)
    monkeypatch.setattr(pdl, "size_groups", lambda e: pd.Series(["large", "small"], index=e.index, dtype=object))
    assert pdl.add_sizes(path) == 2
    out = pd.read_parquet(path)
    assert list(out["size"]) == ["large", "small"] and list(out["qualifies_long"]) == [False, True]
    assert (tmp_path / "events.parquet.bak").exists()


def test_new_results_get_their_size(tmp_path, calls):
    pdl.run_incremental(_cfg(tmp_path, ["DUE.NS"], history_days=6 * 365))
    df = pd.read_parquet(tmp_path / "events.parquet")
    assert not df.empty and "size" in df.columns
