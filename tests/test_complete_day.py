# tests/test_complete_day.py
"""Price downloads must use India's market day, not the computer's clock.

Bug (2026-11-16): the PC runs on Pacific time.  The downloaders used
date.today(), so (a) between about 13:30 and 15:45 IST they fetched and saved
today's unfinished bar as if it were the close, and (b) nse_bse_downloader
skipped any file written in the last 24 hours, so an evening run could miss
the day's close.
"""
import datetime as dt
from pathlib import Path

import pandas as pd

from core import incremental as inc
from core import refresh

PST = dt.timezone(dt.timedelta(hours=-8), "PST")
IST = dt.timezone(dt.timedelta(hours=5, minutes=30), "IST")
FRI = dt.date(2026, 11, 13)
SUN = dt.date(2026, 11, 15)
MON = dt.date(2026, 11, 16)
SENTINEL = dt.date(2001, 1, 2)   # a date no real clock gives
ROOT = Path(__file__).resolve().parent.parent


def _write_csv(path, dates):
    pd.DataFrame({"Date": dates, "Open": 1.0, "High": 1.0, "Low": 1.0,
                  "Close": 1.0, "Volume": 10}).to_csv(path, index=False)


# ── last_complete_day ────────────────────────────────────────────────────────

def test_last_complete_day_ignores_todays_bar_before_india_close_on_pacific_clock():
    # Mon 14:30 IST = Mon 01:00 PST: the PC already says Monday, the market is still open.
    now = dt.datetime(2026, 11, 16, 1, 0, tzinfo=PST)
    assert inc.last_complete_day(now) == SUN


def test_last_complete_day_includes_today_after_india_close_on_pacific_clock():
    # Mon 16:30 IST = Mon 03:00 PST.
    now = dt.datetime(2026, 11, 16, 3, 0, tzinfo=PST)
    assert inc.last_complete_day(now) == MON


def test_last_complete_day_uses_india_date_when_pacific_date_is_still_yesterday():
    # Tue 10:00 IST = Mon 20:30 PST: Monday's close is complete.
    now = dt.datetime(2026, 11, 16, 20, 30, tzinfo=PST)
    assert inc.last_complete_day(now) == MON


def test_last_complete_day_defaults_to_current_india_time():
    before = inc.last_complete_day(dt.datetime.now(IST))
    got = inc.last_complete_day()
    after = inc.last_complete_day(dt.datetime.now(IST))
    assert got in {before, after}      # safe if the calls straddle 15:45 IST


def test_saturday_evening_does_not_plan_a_fetch_when_friday_is_stored(tmp_path):
    p = tmp_path / "AAA.NS.csv"
    _write_csv(p, ["2026-11-13"])
    day = inc.last_complete_day(dt.datetime(2026, 11, 14, 18, 0, tzinfo=IST))
    assert inc.plan_fetch(p, day).kind == "skip"


def test_step1_window_ends_before_unfinished_india_day():
    import step1_download_data as s1
    # Mon 14:30 IST = Mon 01:00 PST; yfinance end is exclusive, so end=Mon keeps Monday out.
    start, end = s1.download_window(dt.datetime(2026, 11, 16, 1, 0, tzinfo=PST))
    assert end == MON
    assert start == MON - dt.timedelta(days=3 * 365)


def test_step1_window_includes_india_day_after_close():
    import step1_download_data as s1
    _, end = s1.download_window(dt.datetime(2026, 11, 16, 16, 0, tzinfo=IST))
    assert end == dt.date(2026, 11, 17)


def test_plan_does_not_fetch_unfinished_monday_bar(tmp_path):
    p = tmp_path / "AAA.NS.csv"
    _write_csv(p, ["2026-11-12", "2026-11-13"])
    day = inc.last_complete_day(dt.datetime(2026, 11, 16, 14, 30, tzinfo=IST))
    assert inc.plan_fetch(p, day).kind == "skip"


def test_plan_fetches_monday_after_close(tmp_path):
    p = tmp_path / "AAA.NS.csv"
    _write_csv(p, ["2026-11-12", "2026-11-13"])
    day = inc.last_complete_day(dt.datetime(2026, 11, 16, 16, 0, tzinfo=IST))
    plan = inc.plan_fetch(p, day)
    assert (plan.kind, plan.start, plan.end) == ("gap", dt.date(2026, 11, 14), dt.date(2026, 11, 17))


# ── nse_bse_downloader ───────────────────────────────────────────────────────

def test_nse_bse_plans_gap_for_file_written_recently_but_behind(tmp_path):
    import nse_bse_downloader as dl
    _write_csv(tmp_path / "AAA.NS.csv", ["2026-11-12", "2026-11-13"])   # mtime = now
    fresh, full, gap_starts, gap_end = dl.plan_symbols(["AAA.NS"], tmp_path, MON)
    assert fresh == [] and full == []
    assert gap_starts == {"AAA.NS": dt.date(2026, 11, 14)}
    assert gap_end == dt.date(2026, 11, 17)


def test_nse_bse_plans_skip_when_last_complete_day_is_stored(tmp_path):
    import nse_bse_downloader as dl
    _write_csv(tmp_path / "AAA.NS.csv", ["2026-11-13"])
    fresh, full, gap_starts, gap_end = dl.plan_symbols(["AAA.NS", "NEW.NS"], tmp_path, SUN)
    assert fresh == ["AAA.NS"] and full == ["NEW.NS"] and gap_starts == {}


def test_nse_bse_benchmark_fetches_when_recent_file_is_behind(tmp_path, monkeypatch):
    import nse_bse_downloader as dl
    _write_csv(tmp_path / f"{dl.BENCHMARK_SYM}.csv", ["2026-11-13"])   # mtime = now
    calls = []
    monkeypatch.setattr(dl, "download_single", lambda s, a, b: calls.append((s, a, b)))
    dl.download_benchmark(tmp_path, MON)
    assert calls == [(dl.BENCHMARK_SYM, dt.date(2026, 11, 14), dt.date(2026, 11, 17))]


def test_nse_bse_benchmark_skips_when_current(tmp_path, monkeypatch):
    import nse_bse_downloader as dl
    _write_csv(tmp_path / f"{dl.BENCHMARK_SYM}.csv", ["2026-11-13"])
    calls = []
    monkeypatch.setattr(dl, "download_single", lambda s, a, b: calls.append(s))
    dl.download_benchmark(tmp_path, SUN)
    assert calls == []


# ── refresh path ─────────────────────────────────────────────────────────────

def test_refresh_strategy_fetches_up_to_last_complete_day(tmp_path, monkeypatch):
    monkeypatch.setitem(refresh.STRATEGY_CFG, "test", {
        "folder": str(tmp_path), "tickers_fn": lambda: ["AAA"], "precompute": []})
    monkeypatch.setattr(refresh.incremental, "last_complete_day", lambda now=None: SENTINEL)
    seen = {}

    def fake_refresh_tickers(tickers, data_folder, today, fetch_fn, **kw):
        seen["today"] = today
        return {"AAA": "skipped"}

    monkeypatch.setattr(refresh.incremental, "refresh_tickers", fake_refresh_tickers)
    monkeypatch.setattr(refresh.subprocess, "run", lambda *a, **k: None)
    refresh.refresh_strategy("test")
    assert seen["today"] == SENTINEL


def test_price_downloaders_never_use_the_computer_date():
    # The PC clock is not India time; every price fetch must go through last_complete_day.
    import re
    banned = re.compile(r"date\s*\.\s*today\s*\(\s*\)|datetime\s*\.\s*now\s*\(\s*\)\s*\.\s*date\s*\(")
    files = ["nse_bse_downloader.py", "momentum_edge_downloader.py",
             "ipo_edge_downloader.py", "core/refresh.py", "step1_download_data.py",
             "step3_dashboard.py", "ipo_edge_dashboard.py"]
    for name in files:
        text = (ROOT / name).read_text(encoding="utf-8")
        assert not banned.search(text), f"{name} uses the computer date"
    s1 = (ROOT / "step1_download_data.py").read_text(encoding="utf-8")
    assert "end_date = datetime.now()" not in s1
