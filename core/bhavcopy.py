"""NSE's official daily price file (bhavcopy): parse it, cache it, and fill late price files.

Yahoo misses recent days for many small companies and leaves some splits unadjusted. The
bhavcopy has every NSE equity's daily prices and the previous close already adjusted for that
day's corporate actions, which tells us when a split or bonus happened.
See docs/superpowers/specs/2026-11-26-nse-bhavcopy-design.md.
"""
from __future__ import annotations

import io
import os
import tempfile
import zipfile
from datetime import date
from pathlib import Path
from typing import Callable

import pandas as pd

URL = 'https://nsearchives.nseindia.com/content/cm/BhavCopy_NSE_CM_0_0_0_{ymd}_F_0000.csv.zip'
OLD_URL = 'https://nsearchives.nseindia.com/content/historical/EQUITIES/{yyyy}/{mon}/cm{dd}{mon}{yyyy}bhav.csv.zip'
NEW_FORMAT_FROM = date(2024, 7, 8)      # NSE switched to the UDiFF file on this trading day
OLD_COLUMNS = {'OPEN': 'Open', 'HIGH': 'High', 'LOW': 'Low', 'CLOSE': 'Close', 'TOTTRDQTY': 'Volume',
               'PREVCLOSE': 'PrevClose'}
SERIES = ('EQ', 'BE', 'BZ', 'SM', 'ST')
TOLERANCE = 0.03          # previous-close gaps within 3% are dividends or rounding: ignored
SPLIT_RATIO_OUTSIDE = (0.8, 1.25)   # only split/bonus-sized ratios rewrite history; between = reported
PRICE_COLS = ('Open', 'High', 'Low', 'Close')
COLUMNS = {'OpnPric': 'Open', 'HghPric': 'High', 'LwPric': 'Low', 'ClsPric': 'Close',
           'TtlTradgVol': 'Volume', 'PrvsClsgPric': 'PrevClose'}


def url_for(day: date) -> str:
    if day >= NEW_FORMAT_FROM:
        return URL.format(ymd=day.strftime('%Y%m%d'))
    mon = day.strftime('%b').upper()
    return OLD_URL.format(yyyy=day.year, mon=mon, dd=day.strftime('%d'))


def parse(csv_text: str) -> pd.DataFrame:
    """Equity rows of one bhavcopy (either NSE file format), indexed by NSE symbol."""
    df = pd.read_csv(io.StringIO(csv_text), dtype=str)
    if 'TckrSymb' in df.columns:
        symbol, series, columns = 'TckrSymb', 'SctySrs', COLUMNS
    else:
        symbol, series, columns = 'SYMBOL', 'SERIES', OLD_COLUMNS
    df = df[df[series].str.strip().isin(SERIES)]
    out = df.rename(columns=columns).set_index(symbol)[list(columns.values())].astype(float)
    out.index = out.index.str.strip()
    return out[~out.index.duplicated(keep='first')]


class DayFiles:
    """One bhavcopy per trading day, downloaded once and kept in `folder`; 404 days are holidays."""

    def __init__(self, folder: Path, fetch: Callable[[str], bytes | None]):
        self.folder, self.fetch = Path(folder), fetch
        self._parsed: dict[date, pd.DataFrame | None] = {}   # each day's file parsed once per run

    def get(self, day: date) -> pd.DataFrame | None:
        if day not in self._parsed:
            self._parsed[day] = self._load(day)
        return self._parsed[day]

    def _load(self, day: date) -> pd.DataFrame | None:
        ymd = day.strftime('%Y%m%d')
        csv_path, holiday = self.folder / f'{ymd}.csv', self.folder / f'{ymd}.holiday'
        if holiday.exists():
            return None
        if not csv_path.exists():
            raw = self.fetch(url_for(day))
            self.folder.mkdir(parents=True, exist_ok=True)
            if raw is None:
                holiday.touch()
                return None
            with zipfile.ZipFile(io.BytesIO(raw)) as z:
                _atomic_write_bytes(csv_path, z.read(z.namelist()[0]))
        return parse(csv_path.read_text(encoding='utf-8'))


def _atomic_write_bytes(path: Path, data: bytes) -> None:
    fd, tmp = tempfile.mkstemp(dir=path.parent, suffix='.tmp')
    try:
        with os.fdopen(fd, 'wb') as fh:
            fh.write(data)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def rescale_before(df: pd.DataFrame, day: date, factor: float) -> pd.DataFrame:
    """Rows before `day` restated in after-split terms: prices times factor, volume divided by it."""
    out = df.copy()
    earlier = pd.to_datetime(out['Date']).dt.date < day
    for col in PRICE_COLS:
        out[col] = out[col].astype(float)
        out.loc[earlier, col] = out.loc[earlier, col] * factor
    out['Volume'] = out['Volume'].astype(float)
    out.loc[earlier, 'Volume'] = out.loc[earlier, 'Volume'] / factor
    return out


def fill_file(path: Path, symbol: str, days: list[tuple[date, pd.DataFrame]]) -> dict:
    """Append days after the last saved one; rescale history first when NSE confirms a split or bonus."""
    df = pd.read_csv(path)
    last = pd.to_datetime(df['Date']).dt.date.max()
    added, skipped, factor, mismatch = 0, 0, None, None
    for day, frame in sorted(days, key=lambda item: item[0]):
        if day <= last:
            continue
        if symbol not in frame.index:
            skipped += 1
            continue
        row = frame.loc[symbol]
        prev_saved = float(df['Close'].iloc[-1])
        ratio = float(row['PrevClose']) / prev_saved if prev_saved > 0 and row['PrevClose'] > 0 else 1.0
        low, high = SPLIT_RATIO_OUTSIDE
        if not low <= ratio <= high:
            df = rescale_before(df, day, ratio)
            factor = (factor or 1.0) * ratio
        elif abs(ratio - 1) > TOLERANCE:      # a bad close, rights issue or dividend: report, keep history
            mismatch = round(ratio, 6)
        new = {'Date': day.isoformat(), **{c: float(row[c]) for c in PRICE_COLS}, 'Volume': float(row['Volume'])}
        df = pd.concat([df, pd.DataFrame([new])], ignore_index=True)
        added += 1
    if added:
        buf = io.StringIO()
        df.to_csv(buf, index=False)
        _atomic_write_bytes(Path(path), buf.getvalue().encode('utf-8'))
    return {'added': added, 'factor': factor, 'skipped_days': skipped, 'mismatch': mismatch}
