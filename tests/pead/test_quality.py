"""PEAD quality rule (chosen 30 Nov 2026 from research_pead_rules.py).

Buy = top-10% earnings surprise, P/B at or below the sector median, and company-report
quality count 6+ of 8 ('high') as of the result day. Yahoo Piotroski no longer decides:
Yahoo has ~4 years of annual reports, so most results had no score.
"""
from datetime import date

import pandas as pd

import pead_quality as pq
from pead_cohort import mark_qualifies


def _ranked(quality):
    return pd.DataFrame({
        "ticker": ["A.NS", "B.NS", "C.NS", "D.NS", "E.NS"],
        "sue_decile": [10, 10, 10, 9, 1],
        "piotroski": [3.0, float("nan"), 9.0, 9.0, 9.0],
        "pb": [1.0, 1.0, 3.0, 1.0, 1.0],
        "pb_sector_median": [2.0] * 5,
        "quality": quality,
    })


def test_long_needs_high_quality_not_piotroski():
    out = mark_qualifies(_ranked(["high", "high", "high", "high", "low"]))
    # A: Piotroski 3 but quality high -> buy; B: no Piotroski -> buy; C: P/B too high; D: decile 9
    assert list(out.loc[out["qualifies_long"], "ticker"]) == ["A.NS", "B.NS"]


def test_middle_and_unknown_quality_are_not_bought():
    out = mark_qualifies(_ranked(["middle", "unknown", "high", "high", "low"]))
    assert not out["qualifies_long"].any()


def test_no_quality_column_means_no_buy():
    out = mark_qualifies(_ranked(["high"] * 5).drop(columns="quality"))
    assert not out["qualifies_long"].any()


def test_short_diagnostic_uses_low_quality():
    out = mark_qualifies(_ranked(["high", "high", "high", "high", "low"]))
    assert list(out.loc[out["qualifies_short"], "ticker"]) == ["E.NS"]


def test_quality_groups_scores_each_company_once(monkeypatch):
    asked = []

    def groups_for(ticker, days, sid):
        asked.append((ticker, sorted(days), sid))
        return {d: ("high" if ticker == "A.NS" else "low") for d in days}

    monkeypatch.setattr(pq, "_snapshot_id", lambda: "snap1")
    monkeypatch.setattr(pq, "_groups_for", groups_for)
    ev = pd.DataFrame({"ticker": ["A.NS", "B.NS", "A.NS"],
                       "result_date": [date(2025, 1, 5), pd.Timestamp("2025-02-01"), date(2025, 4, 5)]},
                      index=[7, 8, 9])
    got = pq.quality_groups(ev)
    assert list(got) == ["high", "low", "high"] and list(got.index) == [7, 8, 9]
    assert asked == [("A.NS", [date(2025, 1, 5), date(2025, 4, 5)], "snap1"),
                     ("B.NS", [date(2025, 2, 1)], "snap1")]


def test_quality_groups_without_company_reports_is_unknown(monkeypatch):
    monkeypatch.setattr(pq, "_snapshot_id", lambda: None)
    ev = pd.DataFrame({"ticker": ["A.NS"], "result_date": [date(2025, 1, 5)]})
    assert list(pq.quality_groups(ev)) == ["unknown"]


def test_quality_groups_missing_day_is_unknown(monkeypatch):
    monkeypatch.setattr(pq, "_snapshot_id", lambda: "snap1")
    monkeypatch.setattr(pq, "_groups_for", lambda t, days, sid: {})
    ev = pd.DataFrame({"ticker": ["A.NS"], "result_date": [date(2025, 1, 5)]})
    assert list(pq.quality_groups(ev)) == ["unknown"]


def test_quality_groups_empty():
    assert pq.quality_groups(pd.DataFrame(columns=["ticker", "result_date"])).empty
