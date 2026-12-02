"""research_bhavcopy_history: resumable download of NSE daily price files (bhavcopy) for long backtests."""
import io
import zipfile
from datetime import date

import research_bhavcopy_history as rbh


def zipped(text: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("x.csv", text)
    return buf.getvalue()


CSV = "SYMBOL,SERIES,OPEN,HIGH,LOW,CLOSE,PREVCLOSE,TOTTRDQTY\nABC,EQ,1,2,1,2,1,10\n"


def test_weekdays_only():
    assert rbh.weekdays(date(2026, 11, 27), date(2026, 12, 1)) == [date(2026, 11, 27), date(2026, 11, 30), date(2026, 12, 1)]


def test_downloads_saves_holidays_and_skips_what_is_cached(tmp_path):
    calls = []

    def fetch(url):
        calls.append(url)
        return None if "02DEC2016" in url else zipped(CSV)
    days = [date(2016, 12, 1), date(2016, 12, 2)]
    got = rbh.download_days(days, tmp_path, fetch, sleep=lambda s: None)
    assert got == {"saved": 1, "holiday": 1, "cached": 0, "failed": []}
    assert (tmp_path / "20161201.csv").read_text(encoding="utf-8") == CSV
    assert (tmp_path / "20161202.holiday").exists()
    again = rbh.download_days(days, tmp_path, fetch, sleep=lambda s: None)
    assert again == {"saved": 0, "holiday": 0, "cached": 2, "failed": []} and len(calls) == 2


def test_retries_then_reports_a_failed_day_and_keeps_going(tmp_path):
    tries = {"n": 0}

    def fetch(url):
        if "01DEC2016" in url:
            tries["n"] += 1
            raise OSError("blocked")
        return zipped(CSV)
    got = rbh.download_days([date(2016, 12, 1), date(2016, 12, 5)], tmp_path, fetch, sleep=lambda s: None)
    assert got["failed"] == ["2016-12-01"] and got["saved"] == 1 and tries["n"] == rbh.TRIES
    assert not (tmp_path / "20161201.csv").exists() and not (tmp_path / "20161201.holiday").exists()
