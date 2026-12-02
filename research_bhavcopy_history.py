"""Download NSE's official daily price files (bhavcopy) back to 2005, for long backtests.

  .venv/Scripts/python.exe research_bhavcopy_history.py                 # 2005-01-03 to the last complete day
  .venv/Scripts/python.exe research_bhavcopy_history.py --from 2010-01-01

Each trading day's file has every NSE-listed stock that day, including companies that were later
delisted, so a backtest built from them is not limited to today's survivors. Files go into the same
cache the gap filler uses (data/nse_bhavcopy/YYYYMMDD.csv; a day NSE has no file for is saved as
YYYYMMDD.holiday). Already saved days are skipped, so the script can be stopped and run again.
One request per second (nse_bhavcopy_fill.http_fetch); a failing day is retried, then reported and
skipped. Progress goes to data/nse_bhavcopy/download.log. Research only.
"""
from __future__ import annotations

import argparse
import io
import sys
import time
import zipfile
from datetime import date, datetime, timedelta
from pathlib import Path

from core.bhavcopy import _atomic_write_bytes, url_for

ROOT = Path(__file__).resolve().parent
CACHE = ROOT / "data" / "nse_bhavcopy"
FIRST_DAY = date(2005, 1, 3)
TRIES = 3
BACKOFF_SECONDS = (5, 30, 120)
LOG_EVERY = 50


def weekdays(start: date, end: date) -> list[date]:
    out, d = [], start
    while d <= end:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out


def _log(folder: Path, text: str) -> None:
    line = f"{datetime.now().isoformat(timespec='seconds')} {text}"
    print(line, flush=True)
    with open(folder / "download.log", "a", encoding="utf-8") as f:
        f.write(line + "\n")


def download_days(days: list[date], folder: Path, fetch, sleep=time.sleep) -> dict:
    """Save each day's file once; returns counts and the days that still failed after retries."""
    folder.mkdir(parents=True, exist_ok=True)
    got = {"saved": 0, "holiday": 0, "cached": 0, "failed": []}
    for k, day in enumerate(days, start=1):
        ymd = day.strftime("%Y%m%d")
        csv_path, holiday = folder / f"{ymd}.csv", folder / f"{ymd}.holiday"
        if csv_path.exists() or holiday.exists():
            got["cached"] += 1
            continue
        for attempt in range(TRIES):
            try:
                raw = fetch(url_for(day))
                if raw is None:
                    holiday.touch()
                    got["holiday"] += 1
                else:
                    with zipfile.ZipFile(io.BytesIO(raw)) as z:
                        _atomic_write_bytes(csv_path, z.read(z.namelist()[0]))
                    got["saved"] += 1
                break
            except Exception as exc:          # network or bad file: wait and try again, then move on
                if attempt == TRIES - 1:
                    got["failed"].append(day.isoformat())
                    _log(folder, f"FAILED {day} after {TRIES} tries: {str(exc)[:120]}")
                else:
                    sleep(BACKOFF_SECONDS[attempt])
        if k % LOG_EVERY == 0:
            _log(folder, f"{k}/{len(days)} days checked, up to {day}: {got['saved']} saved, "
                         f"{got['holiday']} holidays, {got['cached']} already had, {len(got['failed'])} failed")
    return got


def main(argv: list[str] | None = None) -> int:
    from core import incremental
    from nse_bhavcopy_fill import http_fetch
    ap = argparse.ArgumentParser()
    ap.add_argument("--from", dest="start", default=FIRST_DAY.isoformat())
    args = ap.parse_args(argv)
    days = weekdays(date.fromisoformat(args.start), incremental.last_complete_day())
    _log(CACHE, f"start: {len(days)} weekdays from {days[0]} to {days[-1]}")
    got = download_days(days, CACHE, http_fetch)
    _log(CACHE, f"done: {got['saved']} saved, {got['holiday']} holidays, {got['cached']} already had, "
                f"{len(got['failed'])} failed {got['failed'][:20]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
