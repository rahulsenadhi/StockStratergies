import math
from datetime import date, timedelta

import pandas as pd
import pytest

from pead_cohort import compute_cohort_deciles, mark_qualifies


def _make_events(n=30, ref_date=date(2026, 4, 20)):
    rows = []
    for i in range(n):
        rows.append(
            {
                "ticker": f"T{i}.NS",
                "sector": "IT" if i < 15 else "Energy",
                "result_date": ref_date + timedelta(days=(i % 5) - 2),
                "sue": float(i),  # 0..n-1
                "quality": "high" if i % 2 == 0 else "low",
                "pb": 1.0,
                "pb_sector_median": 2.0,
            }
        )
    return pd.DataFrame(rows)


def test_compute_cohort_deciles_window_5td():
    df = _make_events()
    out = compute_cohort_deciles(df, window_td=5)
    # SUE=29 should be in top decile (10)
    assert out.loc[out["sue"] == 29.0, "sue_decile"].iloc[0] == 10
    # SUE=0 should be in decile 1
    assert out.loc[out["sue"] == 0.0, "sue_decile"].iloc[0] == 1


def test_mark_qualifies_long():
    df = _make_events()
    df = compute_cohort_deciles(df, window_td=5)
    df = mark_qualifies(df)
    long_only = df[df["qualifies_long"]]
    # Must satisfy: decile==10 AND quality high (6+ of 8) AND pb<=pb_sector_median
    assert not long_only.empty
    for _, row in long_only.iterrows():
        assert row["sue_decile"] == 10
        assert row["quality"] == "high"
        assert row["pb"] <= row["pb_sector_median"]


def test_mark_qualifies_short_diagnostic():
    df = _make_events()
    df = compute_cohort_deciles(df, window_td=5)
    df = mark_qualifies(df)
    short_only = df[df["qualifies_short"]]
    for _, row in short_only.iterrows():
        assert row["sue_decile"] == 1
        assert row["quality"] == "low"


def _quiet_week_events():
    """3 results in the week of 13 Nov (best SUE=100) and 40 results 30-60 days earlier."""
    week = [{"ticker": f"W{i}.NS", "result_date": date(2026, 11, 13), "sue": s}
            for i, s in enumerate([100.0, 50.0, 1.0])]
    older = [{"ticker": f"O{i}.NS", "result_date": date(2026, 10, 14) - timedelta(days=i % 30), "sue": float(i)}
             for i in range(40)]
    return pd.DataFrame(week + older)


def _decile(df, ticker):
    return df.loc[df["ticker"] == ticker, "sue_decile"].iloc[0]


def test_quiet_week_without_fallback_caps_the_best_result_below_10():
    out = compute_cohort_deciles(_quiet_week_events(), window_td=5, allow_future=False)
    assert _decile(out, "W0.NS") < 10


def test_quiet_week_falls_back_to_the_last_90_days():
    out = compute_cohort_deciles(_quiet_week_events(), window_td=5, allow_future=False,
                                 min_cohort=10, fallback_days=90)
    assert _decile(out, "W0.NS") == 10      # best of 43 results in 90 days
    assert _decile(out, "W2.NS") <= 2       # weak result stays weak


def test_busy_week_keeps_the_weekly_cohort():
    week = [{"ticker": f"W{i}.NS", "result_date": date(2026, 11, 13), "sue": float(i)} for i in range(12)]
    older = [{"ticker": f"O{i}.NS", "result_date": date(2026, 10, 1), "sue": 1000.0 + i} for i in range(40)]
    out = compute_cohort_deciles(pd.DataFrame(week + older), window_td=5, allow_future=False,
                                 min_cohort=10, fallback_days=90)
    assert _decile(out, "W11.NS") == 10     # older huge SUEs are not used when the week has 10+


def test_fallback_never_uses_later_results():
    rows = [{"ticker": "A.NS", "result_date": date(2026, 11, 13), "sue": 5.0}]
    rows += [{"ticker": f"L{i}.NS", "result_date": date(2026, 11, 20) + timedelta(days=i % 3), "sue": 100.0 + i}
             for i in range(30)]
    out = compute_cohort_deciles(pd.DataFrame(rows), window_td=5, allow_future=False,
                                 min_cohort=10, fallback_days=90)
    assert _decile(out, "A.NS") == 1        # alone on its day: later results do not count
