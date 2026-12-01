"""Daily record of the Stock check scores and P/B, so they can be tested later.

Trendlyne's own scores have no history we may use, so we keep our own: each refresh adds one
row per stock for the price day the Stock check was built on (``prices_as_of``), only when the
run itself is on that day in India time. A weekend, holiday or catch-up run is skipped, so a
day's row never holds company reports or research that came out later. A row is what was known
on the evening of its date: use it for trades from the next session. The first value recorded
for a (date, symbol) is kept; a later run on the same day never changes it. Stocks whose prices
are stale or from another day are left out. One Parquet file per year in ``data/score_history/``.
"""
from __future__ import annotations

import os
from pathlib import Path

import pandas as pd

DEFAULT_FOLDER = Path(__file__).resolve().parents[1] / 'data' / 'score_history'
COLUMNS = ['date', 'symbol', 'strength', 'value', 'trend', 'pass_pct', 'passed', 'failed', 'close', 'pe', 'pb',
           'book_value_per_share', 'industry', 'snapshot_id', 'research_generated_at', 'recorded_at']
KEY = ['date', 'symbol']
TEXTS = ['date', 'symbol', 'industry', 'snapshot_id', 'research_generated_at', 'recorded_at']
NUMBERS = ['strength', 'value', 'trend', 'pass_pct', 'passed', 'failed', 'close', 'pe', 'pb', 'book_value_per_share']


def _rows(doc: dict) -> list[dict]:
    day = doc.get('prices_as_of')
    if not day or str(doc.get('generated_at') or '')[:10] != day:
        return []
    out = []
    for r in doc.get('rows') or []:
        if r.get('price_date') != day or r.get('prices_stale'):
            continue
        scores = r.get('scores') or {}
        out.append({'date': day, 'symbol': r.get('symbol'), **{g: scores.get(g) for g in ('strength', 'value', 'trend')},
                    **{k: r.get(k) for k in ('pass_pct', 'passed', 'failed', 'close', 'pe', 'pb',
                                             'book_value_per_share', 'industry')},
                    'snapshot_id': doc.get('snapshot_id'), 'research_generated_at': doc.get('research_generated_at'),
                    'recorded_at': doc.get('generated_at')})
    return out


def _frame(rows: list[dict]) -> pd.DataFrame:
    df = pd.DataFrame(rows, columns=COLUMNS)
    df[NUMBERS] = df[NUMBERS].apply(pd.to_numeric, errors='coerce').astype('Float64')
    df[TEXTS] = df[TEXTS].astype('string')
    return df


def _write(df: pd.DataFrame, path: Path) -> None:
    tmp = path.with_name(path.name + '.tmp')
    try:
        df.to_parquet(tmp, index=False)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def record(doc: dict, folder: Path = DEFAULT_FOLDER) -> int:
    """Add today's rows from a ui_stock_check document. Returns the number of new rows."""
    new = _frame(_rows(doc))
    if new.empty:
        return 0
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"scores_{new['date'].iloc[0][:4]}.parquet"
    old = _frame(pd.read_parquet(path).to_dict('records')) if path.exists() else _frame([])
    seen = set(zip(old['date'], old['symbol']))
    new = new[[(d, s) not in seen for d, s in zip(new['date'], new['symbol'])]].drop_duplicates(KEY)
    if new.empty:
        return 0
    _write(pd.concat([old, new], ignore_index=True).sort_values(KEY, ignore_index=True), path)
    return len(new)


def load(folder: Path = DEFAULT_FOLDER) -> pd.DataFrame:
    """Every recorded row, oldest first."""
    files = sorted(Path(folder).glob('scores_*.parquet'))
    if not files:
        return _frame([])
    return pd.concat([pd.read_parquet(f) for f in files], ignore_index=True).sort_values(KEY, ignore_index=True)
