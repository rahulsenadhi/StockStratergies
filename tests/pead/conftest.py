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
