"""Transactional writer. Raw archives and frozen manifests never overwrite history."""
from __future__ import annotations

import gzip
import hashlib
import json
import os
import re
import sqlite3
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from core.fundamentals_store import SCHEMA_VERSION
from core.screener_history import ParsedCompanyPage

IST = ZoneInfo('Asia/Kolkata')


def canonical(value) -> str:
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False)


@contextmanager
def writer(root: Path):
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(root / 'history.sqlite3', timeout=10)
    con.row_factory = sqlite3.Row
    try:
        version = con.execute('PRAGMA user_version').fetchone()[0]
        if version not in (0, SCHEMA_VERSION):
            raise ValueError('Unsupported company-history schema')
        con.execute('PRAGMA journal_mode=WAL')
        con.executescript('''
          CREATE TABLE IF NOT EXISTS observations (
            id INTEGER PRIMARY KEY, issuer TEXT NOT NULL, symbol TEXT NOT NULL,
            generation TEXT NOT NULL, identity TEXT NOT NULL, basis TEXT NOT NULL,
            payload TEXT NOT NULL, collected_at TEXT NOT NULL, extracted_at TEXT NOT NULL,
            first_seen TEXT NOT NULL, observed_from TEXT NOT NULL, estimated_from TEXT NOT NULL,
            digest TEXT NOT NULL, source_url TEXT NOT NULL);
          CREATE INDEX IF NOT EXISTS observation_lookup ON observations(issuer,generation,identity,id);
          CREATE TABLE IF NOT EXISTS aliases (symbol TEXT PRIMARY KEY, issuer TEXT NOT NULL);
          CREATE TABLE IF NOT EXISTS companies (symbol TEXT PRIMARY KEY, issuer TEXT NOT NULL,
            last_success TEXT NOT NULL, coverage TEXT NOT NULL, facts TEXT NOT NULL);
          CREATE TABLE IF NOT EXISTS bootstraps (issuer TEXT, generation TEXT, PRIMARY KEY(issuer,generation));
          CREATE TABLE IF NOT EXISTS snapshots (id TEXT PRIMARY KEY, manifest TEXT NOT NULL);
          CREATE TABLE IF NOT EXISTS snapshot_rows (snapshot TEXT, observation INTEGER,
            PRIMARY KEY(snapshot,observation));
          CREATE TABLE IF NOT EXISTS state (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        ''')
        con.execute(f'PRAGMA user_version={SCHEMA_VERSION}')
        con.execute('BEGIN IMMEDIATE')
        yield con
        con.commit()
    except BaseException:
        con.rollback()
        raise
    finally:
        con.close()


def write_state(key: str, value, *, root: Path):
    with writer(root) as con:
        con.execute('INSERT OR REPLACE INTO state VALUES (?,?)', (key, canonical(value)))


def archive(root: Path, page: ParsedCompanyPage):
    raw = page.raw_html.encode('utf-8')
    if hashlib.sha256(raw).hexdigest() != page.digest:
        raise ValueError('Raw page digest mismatch')
    folder = Path(root) / 'raw'
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / (page.digest + '.html.gz')
    if path.exists():
        return
    fd, tmp = tempfile.mkstemp(dir=folder, suffix='.tmp')
    try:
        with os.fdopen(fd, 'wb') as out:
            out.write(gzip.compress(raw, mtime=0))
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


# Depend only on whether a column has a left neighbour on today's page, which changes when the
# oldest year rolls off; such a change is not a source revision.
POSITIONAL = ('duration_evidence', 'available_from')


def _same_values(old_payload: str, new_payload: str) -> bool:
    if old_payload == new_payload:
        return True
    old, new = json.loads(old_payload), json.loads(new_payload)
    for key in POSITIONAL:
        old.pop(key, None)
        new.pop(key, None)
    return old == new


@dataclass
class SaveResult:
    inserted: int = 0
    revised: int = 0
    unchanged: int = 0


def save_company(root: Path, symbol: str, pages: list[ParsedCompanyPage], fetched_at: datetime) -> SaveResult:
    """fetched_at is extraction time; each page retains its actual collection time."""
    if not re.fullmatch(r'[A-Za-z0-9%&_.-]+\.(NS|BO)', symbol) or not pages:
        raise ValueError('Invalid symbol or no pages')
    if fetched_at.tzinfo is None:
        raise ValueError('Extraction time needs timezone')
    issuers = {('BSE:' + p.exchange_ids['BSE']) if 'BSE' in p.exchange_ids else 'NSE:' + p.exchange_ids['NSE'] for p in pages}
    if len(issuers) != 1 or any(p.symbol != symbol for p in pages):
        raise ValueError('Conflicting company identity')
    issuer = next(iter(issuers))
    generations = {p.parser_version + ':' + p.policy_version for p in pages}
    if len(generations) != 1:
        raise ValueError('Mixed extraction versions')
    generation = next(iter(generations))
    result = SaveResult()
    with writer(root) as con:
        existing = con.execute('SELECT issuer FROM aliases WHERE symbol=?', (symbol,)).fetchone()
        if existing and existing[0] != issuer:
            raise ValueError('Company identity changed; review mapping')
        bootstrap = not con.execute('SELECT 1 FROM bootstraps WHERE issuer=? AND generation=?', (issuer, generation)).fetchone()
        for page in pages:
            archive(root, page)
            for row in page.rows:
                row_basis = row.get('basis', page.basis)
                if row_basis != page.basis and any(p.basis == row_basis for p in pages):
                    continue  # "(S)" columns on the consolidated page: the standalone page owns those rows
                identity = canonical([row['table'], row['item'], row['period_end'], row_basis, row['period_kind']])
                payload = canonical(row)
                old = con.execute('SELECT * FROM observations WHERE issuer=? AND generation=? AND identity=? ORDER BY id DESC LIMIT 1',
                                  (issuer, generation, identity)).fetchone()
                if old and _same_values(old['payload'], payload):
                    result.unchanged += 1
                    continue
                known = max(fetched_at, page.fetched_at).astimezone(IST).date() + timedelta(days=1)
                observed = max(known.isoformat(), row['available_from'])
                estimated = row['available_from'] if bootstrap else observed
                first = old['first_seen'] if old else page.fetched_at.isoformat()
                con.execute('INSERT INTO observations (issuer,symbol,generation,identity,basis,payload,collected_at,extracted_at,first_seen,observed_from,estimated_from,digest,source_url) '
                            'VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)',
                            (issuer, symbol, generation, identity, row_basis, payload, page.fetched_at.isoformat(),
                             fetched_at.isoformat(), first, observed, estimated, page.digest, page.source_url))
                if old:
                    result.revised += 1
                else:
                    result.inserted += 1
        con.execute('INSERT OR IGNORE INTO bootstraps VALUES (?,?)', (issuer, generation))
        con.execute('INSERT OR REPLACE INTO aliases VALUES (?,?)', (symbol, issuer))
        con.execute('INSERT OR REPLACE INTO companies VALUES (?,?,?,?,?)',
                    (symbol, issuer, fetched_at.isoformat(), canonical({p.basis: p.coverage for p in pages}),
                     canonical({p.basis: p.facts for p in pages})))
    return result


def create_snapshot(root: Path, *, mode: str, generation_id: str) -> str:
    if mode not in ('observed', 'estimated'):
        raise ValueError('Unknown snapshot mode')
    with writer(root) as con:
        ids = [r[0] for r in con.execute('SELECT id FROM observations WHERE generation=? ORDER BY id', (generation_id,))]
        aliases = dict(con.execute('SELECT symbol,issuer FROM aliases'))
        membership = con.execute("SELECT value FROM state WHERE key='membership'").fetchone()
        manifest = {'mode': mode, 'generation': generation_id, 'schema': SCHEMA_VERSION,
                    'observations': ids, 'aliases': aliases, 'membership': json.loads(membership[0]) if membership else None}
        encoded = canonical(manifest)
        sid = hashlib.sha256(encoded.encode()).hexdigest()
        con.execute('INSERT OR IGNORE INTO snapshots VALUES (?,?)', (sid, encoded))
        con.executemany('INSERT OR IGNORE INTO snapshot_rows VALUES (?,?)', [(sid, i) for i in ids])
    return sid
