"""PEAD's default run date is India's calendar date, not the PC clock's."""
from datetime import date, datetime, timezone

import pead_downloader


def test_india_today_rolls_over_before_utc_midnight():
    # 20:00 UTC on 27 Nov is 01:30 on 28 Nov in India.
    now = datetime(2026, 11, 27, 20, 0, tzinfo=timezone.utc)
    assert pead_downloader.india_today(now) == date(2026, 11, 28)


def test_india_today_same_day_in_india_morning_utc():
    now = datetime(2026, 11, 27, 3, 0, tzinfo=timezone.utc)
    assert pead_downloader.india_today(now) == date(2026, 11, 27)


def test_default_cfg_uses_india_date(monkeypatch):
    monkeypatch.setattr(pead_downloader, "india_today", lambda now=None: date(2030, 1, 2))
    assert pead_downloader._default_cfg()["today"] == date(2030, 1, 2)
