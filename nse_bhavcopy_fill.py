"""Fill late NSE price files from NSE's official daily price files (bhavcopy).

  .venv/Scripts/python.exe nse_bhavcopy_fill.py             # fill files behind the last trading day
  .venv/Scripts/python.exe nse_bhavcopy_fill.py --repair    # list old split/bonus errors (report only)

After each fill it also removes Yahoo's bogus one-day spike rows and puts stretches Yahoo stored in
the wrong unit (x10, x100; NSE shows no move that day) back on today's scale.

Runs after the Yahoo download. Appends missing days and adjusts history when NSE confirms a split or
bonus. Saved days change only for the two NSE-checked Yahoo errors above. Always exits 0: a failure is reported and
the Yahoo prices stay as they were. See docs/superpowers/specs/2026-11-26-nse-bhavcopy-design.md.
"""
from __future__ import annotations

import argparse
import io
import sys
import time
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import unquote

import pandas as pd

from core import incremental
from core.bhavcopy import DayFiles, _atomic_write_bytes, fill_file, rescale_before

ROOT = Path(__file__).resolve().parent
PRICES = ROOT / 'data' / 'nse_bse'
CACHE = ROOT / 'data' / 'nse_bhavcopy'
SPACING_SECONDS = 1.0
REPAIR_JUMP = 0.4                 # one-day moves this big are checked against NSE
SPLIT_RATIO_OUTSIDE = (0.8, 1.25)  # old Yahoo prices are dividend-adjusted, so only split-sized ratios count
_last_request = 0.0
# REPAIR_NOTE: applying repairs on real data (2026-11-26) made files worse. Most "splits" were Yahoo's bogus
# Diwali special-session rows (27 Oct 2019, 14 Nov 2020) that revert the next day; rescaling all earlier
# history created new jumps. Repair therefore only reports until one-day spikes are handled separately.
CHECK_ROWS_BEFORE = 10          # the second, earlier day used to confirm a repair
CHECK_TOLERANCE = 0.05          # dividends since then may move old prices a little


def http_fetch(url: str) -> bytes | None:
    """One NSE archive file; None when NSE has none for that day (holiday)."""
    import requests
    global _last_request
    wait = SPACING_SECONDS - (time.monotonic() - _last_request)
    if wait > 0:
        time.sleep(wait)
    _last_request = time.monotonic()
    headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)', 'Accept': '*/*',
               'Referer': 'https://www.nseindia.com/'}
    r = requests.get(url, headers=headers, timeout=30)
    if r.status_code == 404:
        return None
    r.raise_for_status()
    return r.content


def _nse_files(folder: Path, symbols: list[str] | None):
    wanted = set(symbols) if symbols else None
    for p in sorted(Path(folder).glob('*.NS.csv')):
        name = unquote(p.name[:-4])                     # 'M%26M.NS.csv' -> 'M&M.NS'
        if wanted is None or name in wanted:
            yield name, p


def _weekdays_after(start: date, end: date) -> list[date]:
    days, d = [], start + timedelta(days=1)
    while d <= end:
        if d.weekday() < 5:
            days.append(d)
        d += timedelta(days=1)
    return days


def fill_behind(folder: Path, last_day: date, files, max_gap_days: int = 30,
                symbols: list[str] | None = None) -> dict:
    out = {'filled': {}, 'adjusted': {}, 'mismatch': {}, 'too_old': [], 'error': None}
    behind = []
    for name, path in _nse_files(folder, symbols):
        last = incremental.last_stored_date(path)
        if last is None or last >= last_day:
            continue
        if (last_day - last).days > max_gap_days:
            out['too_old'].append(name)
            continue
        behind.append((name, path, last))
    if not behind:
        return out
    frames = {}
    try:
        for day in _weekdays_after(min(last for *_, last in behind), last_day):
            frame = files.get(day)
            if frame is not None:
                frames[day] = frame
    except Exception as exc:  # NSE unreachable: keep whatever days were read, report the rest
        out['error'] = f'NSE price files could not be read: {type(exc).__name__}: {exc}'
    for name, path, last in behind:
        days = [(d, f) for d, f in frames.items() if d > last]
        if not days:
            continue
        result = fill_file(path, name[:-3], days)
        if result['added']:
            out['filled'][name] = result['added']
        if result['factor']:
            out['adjusted'][name] = round(result['factor'], 6)
        if result['mismatch']:
            out['mismatch'][name] = result['mismatch']
    return out


SPIKE_MOVE = 0.4        # a row this far from the day before ...
SPIKE_RETURN = 0.2      # ... that is back within NSE's widest daily price band (20%) the next row is a bad Yahoo row
SPIKE_MIN_PRICE = 1.0   # below Rs 1 one 5-paise tick is a 5%+ move, so real one-day 40% swings happen


def _write(path: Path, df: pd.DataFrame) -> None:
    buf = io.StringIO()
    df.to_csv(buf, index=False)
    _atomic_write_bytes(path, buf.getvalue().encode('utf-8'))


def _nse_says_no_move(files, day_text: str, symbol: str) -> bool | None:
    """True when NSE's own close moved less than its price band that day; None when NSE has no row."""
    close, prev = _nse_close(files, day_text, symbol), _nse_close(files, day_text, symbol, 'PrevClose')
    if close is None or prev is None:
        return None
    return abs(close / prev - 1) < SPIKE_RETURN


def drop_spikes(folder: Path, files, symbols: list[str] | None = None) -> dict:
    """Remove Yahoo's bogus one-day rows: a 40%+ move that springs back the next row.

    Dropped only when NSE's own file shows no such move that day (NBIFIN 2017-12-06: one unadjusted row),
    or, with no NSE row, when the day is a weekend (Yahoo's Diwali special-session Sundays). Real moves,
    and weekdays NSE cannot check, are kept. Returns {symbol: [dropped dates]}.
    """
    out = {}
    for name, path in _nse_files(folder, symbols):
        df = pd.read_csv(path)
        if len(df) < 3 or 'Close' not in df:
            continue
        close = df['Close'].astype(float).to_numpy()
        shaped = [i for i in range(1, len(df) - 1)
                  if close[i - 1] >= SPIKE_MIN_PRICE
                  and abs(close[i] / close[i - 1] - 1) >= SPIKE_MOVE
                  and abs(close[i + 1] / close[i - 1] - 1) < SPIKE_RETURN]
        drop = []
        for i in shaped:
            no_move = _nse_says_no_move(files, df['Date'].iloc[i], name[:-3])
            weekend = pd.Timestamp(str(df['Date'].iloc[i])[:10]).weekday() >= 5
            if no_move or (no_move is None and weekend):
                drop.append(i)
        if not drop:
            continue
        out[name] = [str(df['Date'].iloc[i])[:10] for i in drop]
        _write(path, df.drop(index=df.index[drop]))
    return out


UNIT_FACTORS = (0.01, 0.1, 10.0, 100.0)   # Yahoo stores some stretches in the wrong unit (SILVERTUC 2023: 1/10)
UNIT_TOLERANCE = 0.05
UNIT_CHECK_ROWS = 5                      # second NSE day: this many rows back, inside the same stretch


def _nse_close(files, day_text: str, symbol: str, col: str = 'Close') -> float | None:
    try:
        frame = files.get(date.fromisoformat(str(day_text)[:10]))
    except Exception:  # cannot check this day
        return None
    if frame is None or symbol not in frame.index:
        return None
    try:
        value = float(frame.loc[symbol, col])
    except (KeyError, TypeError, ValueError):
        return None
    return value if value > 0 else None


def _unit_factor(df: pd.DataFrame, i: int, files, symbol: str) -> float | None:
    """The unit error Yahoo made at row i (prices before it times this factor), or None."""
    prev, close = float(df['Close'].iloc[i - 1]), float(df['Close'].iloc[i])
    nse_close, nse_prev = _nse_close(files, df['Date'].iloc[i], symbol), _nse_close(files, df['Date'].iloc[i], symbol, 'PrevClose')
    if prev <= 0 or nse_close is None or nse_prev is None or abs(nse_close / nse_prev - 1) >= SPIKE_RETURN:
        return None                      # NSE cannot confirm, or the stock really moved that much
    seen = (close / prev) / (nse_close / nse_prev)
    return next((f for f in UNIT_FACTORS if abs(seen / f - 1) <= UNIT_TOLERANCE), None)


def _same_scale(df: pd.DataFrame, i: int, factor: float, rows: list[int], files, symbol: str) -> bool:
    """After rescaling, Yahoo/NSE must be the same on row i and on each earlier check row."""
    target = float(df['Close'].iloc[i]) / (_nse_close(files, df['Date'].iloc[i], symbol) or float('nan'))
    for j in rows:
        nse = _nse_close(files, df['Date'].iloc[j], symbol)
        if nse is None or not abs(float(df['Close'].iloc[j]) * factor / nse / target - 1) <= UNIT_TOLERANCE:
            return False
    return True


def _unit_jump(prev: float, close: float) -> bool:
    return prev > 0 and any(abs((close / prev) / f - 1) <= UNIT_TOLERANCE for f in UNIT_FACTORS)


def _fix_units_in(df: pd.DataFrame, files, symbol: str) -> tuple[pd.DataFrame, list]:
    close = df['Close'].astype(float)
    jumps = [i for i in range(1, len(df)) if close.iloc[i - 1] > 0 and abs(close.iloc[i] / close.iloc[i - 1] - 1) >= SPIKE_MOVE]
    fixed = []
    for k in range(len(jumps) - 1, -1, -1):
        i = jumps[k]
        factor = _unit_factor(df, i, files, symbol)
        start = jumps[k - 1] if k else 0
        checks = sorted({i - 1, max(start, i - 1 - UNIT_CHECK_ROWS)})
        if factor is None or not _same_scale(df, i, factor, checks, files, symbol):
            continue
        day = date.fromisoformat(str(df['Date'].iloc[i])[:10])
        df = rescale_before(df, day, factor)
        fixed.append([day.isoformat(), factor])
    return df, fixed


def fix_unit_errors(folder: Path, files, symbols: list[str] | None = None, apply: bool = False) -> dict:
    """Find stretches Yahoo stored in the wrong unit (x10, x100) and put them on today's scale.

    A 40%+ jump counts only when NSE shows no such move that day, the ratio is a power of ten, and two NSE
    days before the jump agree once rescaled. Jumps are fixed newest first; each fix rescales every older
    row, so a file is written only when no power-of-ten jump is left afterwards (else 'unresolved').
    Files change only with apply=True. Unreadable files are listed under 'errors'.
    """
    out = {'fixed': {}, 'unresolved': [], 'errors': {}}
    for name, path in _nse_files(folder, symbols):
        try:
            df, fixed = _fix_units_in(pd.read_csv(path), files, name[:-3])
            if not fixed:
                continue
            close = df['Close'].astype(float).to_numpy()
            if any(_unit_jump(close[i - 1], close[i]) for i in range(1, len(close))):
                out['unresolved'].append(name)
                continue
            out['fixed'][name] = fixed
            if apply:
                _write(path, df)
        except Exception as exc:  # one bad file must not stop the others
            out['errors'][name] = f'{type(exc).__name__}: {exc}'
    return out


def _confirmed_ratio(df: pd.DataFrame, i: int, frame: pd.DataFrame | None, symbol: str) -> float | None:
    """NSE's ratio for a split or bonus on row i, or None when NSE does not confirm one."""
    prev, close = float(df['Close'].iloc[i - 1]), float(df['Close'].iloc[i])
    if frame is None or symbol not in frame.index or prev <= 0:
        return None
    ratio = float(frame.loc[symbol, 'PrevClose']) / prev
    low, high = SPLIT_RATIO_OUTSIDE
    if low <= ratio <= high:
        return None
    raw_move, adjusted_move = abs(close / prev - 1), abs(close / (prev * ratio) - 1)
    return ratio if adjusted_move < raw_move / 2 else None


def _earlier_day_agrees(df: pd.DataFrame, i: int, ratio: float, files, symbol: str) -> bool:
    """A second NSE day must agree: unchanged if Yahoo missed a split (ratio < 1), times the ratio if
    Yahoo's old prices are on the wrong scale (ratio > 1). One matching day could be chance."""
    j = max(0, i - CHECK_ROWS_BEFORE)
    if j >= i - 1:
        return False
    try:
        frame = files.get(date.fromisoformat(str(df['Date'].iloc[j])[:10]))
    except Exception:
        return False
    stored = float(df['Close'].iloc[j])
    if frame is None or symbol not in frame.index or stored <= 0:
        return False
    seen = float(frame.loc[symbol, 'Close']) / stored
    expected = 1.0 if ratio < 1 else ratio
    return abs(seen / expected - 1) <= CHECK_TOLERANCE


def repair(folder: Path, files, jump: float = REPAIR_JUMP, apply: bool = False) -> dict:
    """Find split/bonus errors NSE confirms; rewrite files only with apply=True (review the list first)."""
    out = {'fixed': {}, 'unconfirmed': []}
    for name, path in _nse_files(folder, None):
        df = pd.read_csv(path)
        if len(df) < 2:
            continue
        close = df['Close'].astype(float)
        jumps = [i for i in range(1, len(df)) if close.iloc[i - 1] > 0 and abs(close.iloc[i] / close.iloc[i - 1] - 1) >= jump]
        changed = False
        for i in jumps:
            day = date.fromisoformat(str(df['Date'].iloc[i])[:10])
            try:
                frame = files.get(day)
            except Exception:  # cannot check this day: leave it and report
                frame = None
            ratio = _confirmed_ratio(df, i, frame, name[:-3])
            if ratio is not None and not _earlier_day_agrees(df, i, ratio, files, name[:-3]):
                ratio = None
            if ratio is None:
                out['unconfirmed'].append([name, day.isoformat()])
                continue
            df = rescale_before(df, day, ratio)
            out['fixed'].setdefault(name, []).append([day.isoformat(), round(ratio, 6)])
            changed = True
        if changed and apply:
            _write(path, df)
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--repair', action='store_true', help='list old split/bonus errors NSE confirms')
    ap.add_argument('--symbols', nargs='+', help='only these files, e.g. MAHLOG.NS')
    args = ap.parse_args(argv)
    files = DayFiles(CACHE, http_fetch)
    try:
        if args.repair:
            r = repair(PRICES, files, apply=False)   # report only: see REPAIR_NOTE
            print(f"nse_bhavcopy_fill: {'candidates (not applied)'} {len(r['fixed'])} stocks; {len(r['unconfirmed'])} big moves left "
                  f"as they are (NSE shows no split): {r['fixed']}")
        else:
            r = fill_behind(PRICES, incremental.last_complete_day(), files, symbols=args.symbols)
            spikes = drop_spikes(PRICES, files, args.symbols)
            print(f'nse_bhavcopy_fill: removed {sum(map(len, spikes.values()))} bad one-day rows {spikes}')
            units = fix_unit_errors(PRICES, files, args.symbols, apply=True)
            print(f"nse_bhavcopy_fill: fixed wrong-unit price stretches in {len(units['fixed'])} stocks {units['fixed']}"
                  f"; left (could not fix every jump) {units['unresolved']}; unreadable {units['errors']}")
            print(f"nse_bhavcopy_fill: filled {len(r['filled'])} stocks ({sum(r['filled'].values())} days), "
                  f"adjusted {len(r['adjusted'])} for splits/bonuses {r['adjusted']}, "
                  f"{len(r['mismatch'])} where NSE's previous close differs (left as is) {r['mismatch']}, "
                  f"{len(r['too_old'])} stopped long ago"
                  + (f"; {r['error']}" if r['error'] else ''))
    except Exception as exc:  # never fail the price update
        print(f'nse_bhavcopy_fill: skipped: {type(exc).__name__}: {exc}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
