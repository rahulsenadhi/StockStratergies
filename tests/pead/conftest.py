"""PEAD test fixtures."""
import pandas as pd
import pytest


@pytest.fixture(autouse=True)
def _quality_without_company_reports(monkeypatch):
    """The downloader scores quality from data/fundamentals/history.sqlite3; tests never read it.

    Every result is 'high' unless a test patches pead_downloader.quality_groups itself.
    """
    import pead_downloader
    monkeypatch.setattr(pead_downloader, "quality_groups",
                        lambda events: pd.Series(["high"] * len(events), index=events.index, dtype=object))
    # company size reads the same database: 'unknown' (never blocks a buy) unless a test patches it
    monkeypatch.setattr(pead_downloader, "size_groups",
                        lambda events: pd.Series(["unknown"] * len(events), index=events.index, dtype=object),
                        raising=False)
