"""Read-only, explicit-snapshot company history API."""
from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import pandas as pd

DEFAULT_ROOT = Path(__file__).resolve().parents[1] / 'data' / 'fundamentals'
SCHEMA_VERSION = 1
LIMITATIONS = [
    'Estimated history can contain restated numbers and late filings; it is not original-filing data.',
    'Observed history starts after collection and extraction, not at the original publication time.',
    'Missing former listings and missing reports can bias research.',
    'Current sector, face value and company facts are not historical inputs.',
    'Check accounting basis and reporting duration across every input and comparison year.',
]


@contextmanager
def reader(root: Path):
    path = Path(root) / 'history.sqlite3'
    if not path.exists():
        yield None
        return
    con = sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True, timeout=10)
    con.row_factory = sqlite3.Row
    try:
        if con.execute('PRAGMA user_version').fetchone()[0] != SCHEMA_VERSION:
            raise ValueError('Unsupported company-history schema')
        yield con
    finally:
        con.close()


def decode(row) -> dict:
    data = json.loads(row['payload'])
    data.update({key: row[key] for key in row.keys() if key != 'payload'})
    return data


def load(symbol: str, table: str | None = None, *, root: Path = DEFAULT_ROOT) -> pd.DataFrame:
    with reader(root) as con:
        if con is None:
            return pd.DataFrame()
        records = con.execute('SELECT o.* FROM observations o JOIN aliases a ON a.issuer=o.issuer '
                              'WHERE a.symbol=? ORDER BY o.id', (symbol,)).fetchall()
    rows = [decode(r) for r in records]
    return pd.DataFrame([r for r in rows if table is None or r['table'] == table])


@dataclass
class HistorySnapshot:
    rows: pd.DataFrame
    basis_by_period: dict
    period_metadata: list[dict]
    limitations: list[str]
    coverage: dict
    mode: str
    snapshot_id: str


def as_of(symbol: str, on_date: date, *, mode: str, snapshot_id: str,
          basis: str | None = None, root: Path = DEFAULT_ROOT) -> HistorySnapshot:
    if mode not in ('observed', 'estimated'):
        raise ValueError('Explicit observed or estimated mode is required')
    if basis not in (None, 'consolidated', 'standalone'):
        raise ValueError('Unknown accounting basis')
    with reader(root) as con:
        meta = con.execute('SELECT manifest FROM snapshots WHERE id=?', (snapshot_id,)).fetchone() if con else None
        if meta is None:
            raise ValueError('Unknown company-history snapshot')
        manifest = json.loads(meta[0])
        if manifest['mode'] != mode:
            raise ValueError('Snapshot mode does not match requested mode')
        issuer = manifest['aliases'].get(symbol)
        records = con.execute('SELECT o.* FROM observations o JOIN snapshot_rows s ON s.observation=o.id '
                              'WHERE s.snapshot=? AND o.issuer=? ORDER BY o.id', (snapshot_id, issuer)).fetchall()
    latest = {}
    for record in records:
        row = decode(record)
        if row[mode + '_from'] <= on_date.isoformat() and (basis is None or row['basis'] == basis):
            latest[row['identity']] = row
    chosen = list(latest.values())
    preferred = {}
    for row in chosen:
        key = (row['table'], row['period_end'])
        if key not in preferred or row['basis'] == 'consolidated':
            preferred[key] = row['basis']
    chosen = [r for r in chosen if r['basis'] == preferred[(r['table'], r['period_end'])]]
    chosen.sort(key=lambda r: (r['table'], r['period_end'], r['item']))
    periods = [{k: r[k] for k in ('table', 'period_end', 'basis', 'period_kind', 'duration_months', 'duration_evidence')}
               for r in chosen]
    return HistorySnapshot(pd.DataFrame(chosen), {f'{t}:{p}': b for (t, p), b in preferred.items()}, periods,
                           list(LIMITATIONS), {'observations': len(chosen), 'missing_symbol': issuer is None}, mode, snapshot_id)


def coverage(*, root: Path = DEFAULT_ROOT) -> pd.DataFrame:
    with reader(root) as con:
        if con is None:
            return pd.DataFrame()
        rows = [dict(r) for r in con.execute('SELECT * FROM companies ORDER BY symbol')]
    return pd.DataFrame(rows)


def read_state(key: str, default=None, *, root: Path = DEFAULT_ROOT):
    with reader(root) as con:
        row = con.execute('SELECT value FROM state WHERE key=?', (key,)).fetchone() if con else None
    return json.loads(row[0]) if row else default
