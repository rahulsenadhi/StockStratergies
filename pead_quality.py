"""PEAD quality check: company-report quality count as of each result day.

Quality count = how many of 8 checks a company passes in its company reports
(data/fundamentals/history.sqlite3, core.factor_checks): 'high' is 6+ of 8, then
'middle' (4-5), 'low' (0-3), 'unknown' (too little data; banks and other
financial companies are always 'unknown'). PEAD buys only 'high' (rule chosen on
30 Nov 2026 from research_pead_rules.py; Yahoo Piotroski was missing for most
results because Yahoo keeps ~4 years of annual reports).

Report dates are estimates (filing deadlines), not the real day each report came out.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date

import pandas as pd

UNKNOWN = "unknown"


def _snapshot_id() -> str | None:
    from core.fundamentals_store import DEFAULT_ROOT
    from research_factors import newest_snapshot
    return newest_snapshot(DEFAULT_ROOT)


def _groups_for(ticker: str, days: list[date], sid: str) -> dict[date, str]:
    from core.factor_checks import evaluate
    from core.fundamentals_store import DEFAULT_ROOT, as_of_many
    snaps = as_of_many(ticker, days, mode="estimated", snapshot_id=sid, root=DEFAULT_ROOT)
    return {d: evaluate(snap, None).outcomes["quality_count"] for d, snap in snaps.items()}


def quality_groups(events: pd.DataFrame) -> pd.Series:
    """'high' / 'middle' / 'low' / 'unknown' per event, aligned to events.index.

    One company at a time: holding every company's snapshots at once ran the PC out of memory.
    """
    if events.empty:
        return pd.Series([], index=events.index, dtype=object)
    days = [pd.Timestamp(d).date() for d in events["result_date"]]
    sid = _snapshot_id()
    if sid is None:
        return pd.Series([UNKNOWN] * len(events), index=events.index, dtype=object)
    wanted: dict[str, set[date]] = defaultdict(set)
    for t, d in zip(events["ticker"], days):
        wanted[t].add(d)
    groups: dict[tuple[str, date], str] = {}
    for t, ds in wanted.items():
        for d, g in _groups_for(t, sorted(ds), sid).items():
            groups[(t, d)] = g
    return pd.Series([groups.get((t, d), UNKNOWN) for t, d in zip(events["ticker"], days)],
                     index=events.index, dtype=object)
