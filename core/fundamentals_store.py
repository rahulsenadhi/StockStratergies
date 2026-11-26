"""Read-only, explicit-snapshot company history API."""
from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date
from functools import lru_cache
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


def _check_args(mode: str, basis: str | None) -> None:
    if mode not in ('observed', 'estimated'):
        raise ValueError('Explicit observed or estimated mode is required')
    if basis not in (None, 'consolidated', 'standalone'):
        raise ValueError('Unknown accounting basis')


@lru_cache(maxsize=8)
def _manifest(root: str, snapshot_id: str) -> tuple[str, dict]:
    """(mode, aliases) of a snapshot. Snapshots never change once made, so one read is enough;
    the manifest also lists every observation ID, which is slow to parse on each call."""
    with reader(Path(root)) as con:
        meta = con.execute('SELECT manifest FROM snapshots WHERE id=?', (snapshot_id,)).fetchone() if con else None
    if meta is None:
        raise ValueError('Unknown company-history snapshot')
    manifest = json.loads(meta[0])
    return manifest['mode'], manifest['aliases']  # cached: only read here (one symbol lookup), never handed out


def _load(symbol: str, mode: str, snapshot_id: str, root: Path) -> tuple[list[dict], str | None]:
    """All of the issuer's observations frozen in the snapshot, decoded, in saved order."""
    snap_mode, aliases = _manifest(str(Path(root).resolve()), snapshot_id)
    if snap_mode != mode:
        raise ValueError('Snapshot mode does not match requested mode')
    issuer = aliases.get(symbol)
    with reader(root) as con:
        # Drive from the issuer's own rows (indexed), then check snapshot membership by primary key;
        # joining from snapshot_rows scanned every row of the snapshot for each company.
        records = con.execute('SELECT o.* FROM observations o WHERE o.issuer=? AND EXISTS (SELECT 1 FROM '
                              'snapshot_rows s WHERE s.snapshot=? AND s.observation=o.id) ORDER BY o.id',
                              (issuer, snapshot_id)).fetchall()
    return [decode(r) for r in records], issuer


def _select(records: list[dict], on_date: date, mode: str, basis: str | None) -> list[dict]:
    """Latest usable observation per identity on that date; consolidated preferred per table/period."""
    latest = {}
    for row in records:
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
    return chosen


def _snapshot(chosen: list[dict], issuer: str | None, mode: str, snapshot_id: str) -> HistorySnapshot:
    preferred = {(r['table'], r['period_end']): r['basis'] for r in chosen}
    periods = [{k: r[k] for k in ('table', 'period_end', 'basis', 'period_kind', 'duration_months', 'duration_evidence')}
               for r in chosen]
    return HistorySnapshot(pd.DataFrame(chosen), {f'{t}:{p}': b for (t, p), b in preferred.items()}, periods,
                           list(LIMITATIONS), {'observations': len(chosen), 'missing_symbol': issuer is None}, mode, snapshot_id)


def as_of(symbol: str, on_date: date, *, mode: str, snapshot_id: str,
          basis: str | None = None, root: Path = DEFAULT_ROOT) -> HistorySnapshot:
    _check_args(mode, basis)
    records, issuer = _load(symbol, mode, snapshot_id, root)
    return _snapshot(_select(records, on_date, mode, basis), issuer, mode, snapshot_id)


def as_of_many(symbol: str, dates: list[date], *, mode: str, snapshot_id: str,
               root: Path = DEFAULT_ROOT) -> dict[date, HistorySnapshot]:
    """as_of for many dates of one company, reading its observations once."""
    _check_args(mode, None)
    records, issuer = _load(symbol, mode, snapshot_id, root)
    return {d: _snapshot(_select(records, d, mode, None), issuer, mode, snapshot_id) for d in dates}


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
