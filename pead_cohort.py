"""Cohort decile assignment + qualifies_long/short flags.

For each event, decile is computed within events whose result_date is in
[result_date - window_td, result_date + window_td]. This handles spec
section §5 rolling cohort.
"""
from __future__ import annotations

import math
from datetime import timedelta

import pandas as pd

from core.sue import assign_deciles


def compute_cohort_deciles(events: pd.DataFrame, window_td: int = 5,
                           allow_future: bool = True, min_cohort: int = 0,
                           fallback_days: int = 0) -> pd.DataFrame:
    """Assign SUE decile per event using a rolling cohort window.

    NOTE: window_td is approximated as calendar days here (5 td ≈ 7 cal days).

    allow_future=True: cohort = [rd-window, rd+window]. Use for HISTORICAL
        backtest where all events are already known.
    allow_future=False: cohort = [rd-window, rd]. Use for LIVE signal
        generation to avoid look-ahead bias.
    min_cohort / fallback_days: when the window holds fewer than min_cohort
        SUE values, widen its start to rd - fallback_days (end unchanged), so
        the best result of a quiet week can still reach decile 10. Off by
        default, so historical deciles are unchanged.
    """
    events = events.copy()
    events["sue_decile"] = float("nan")
    cal_window = timedelta(days=window_td + 2)  # 5 td ≈ 7 cal days
    for idx, row in events.iterrows():
        rd = row["result_date"]
        lower = rd - cal_window
        upper = rd + cal_window if allow_future else rd
        mask = (events["result_date"] >= lower) & (events["result_date"] <= upper)
        if fallback_days and events.loc[mask, "sue"].notna().sum() < min_cohort:
            wide_lower = min(lower, rd - timedelta(days=fallback_days))
            mask = (events["result_date"] >= wide_lower) & (events["result_date"] <= upper)
        cohort = events.loc[mask, "sue"].tolist()
        deciles = assign_deciles(cohort)
        cohort_idx = events.loc[mask].index.tolist()
        pos = cohort_idx.index(idx)
        events.at[idx, "sue_decile"] = deciles[pos]
    return events


def mark_qualifies(events: pd.DataFrame) -> pd.DataFrame:
    """Entry rules.

    qualifies_long  = decile == 10 AND quality == 'high' AND pb <= pb_sector_median
                      AND size != 'large'
    qualifies_short = decile ==  1 AND quality == 'low'                (diagnostic)

    quality = company-report quality count (pead_quality): 'high' is 6+ of 8 checks.
    It replaced Yahoo Piotroski >= 7 on 30 Nov 2026 (research_pead_rules.py: Piotroski
    was missing for most results). No quality column means no buy.
    size = company size on the result day (pead_quality.size_groups). Large companies
    did worse after a surprise (research_edge_filters.py, 1 Dec 2026). A missing or
    'unknown' size does not block a buy. The buy itself also needs the next open at or
    above the close before the result (pead_backtest; core.edge_filters.pead_reaction_ok).
    """
    events = events.copy()
    top = events["sue_decile"] == 10
    bot = events["sue_decile"] == 1
    quality = events["quality"] if "quality" in events.columns else pd.Series("unknown", index=events.index)
    pb_ok = events["pb"] <= events["pb_sector_median"]
    not_large = events["size"] != "large" if "size" in events.columns else True
    events["qualifies_long"] = (top & (quality == "high") & pb_ok & not_large).fillna(False).astype(bool)
    events["qualifies_short"] = (bot & (quality == "low")).fillna(False).astype(bool)
    return events
