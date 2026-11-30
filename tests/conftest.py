"""Shared pytest fixtures for PEAD tests."""
from pathlib import Path

import pytest


@pytest.fixture
def fixtures_dir() -> Path:
    return Path(__file__).parent / "pead" / "fixtures"


@pytest.fixture(autouse=True)
def _pead_db_in_tmp(tmp_path, monkeypatch):
    """A test that reaches a real Yahoo fetch path must never write pead_data/pead.sqlite3."""
    from core import yf_cache
    monkeypatch.setattr(yf_cache, "STORE_DB", tmp_path / "pead_test.sqlite3")
