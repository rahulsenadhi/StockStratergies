"""Re-read archived company pages with the current parser, without the network.

Saves go through save_company, so rows land in the current extraction generation:
older generations and frozen snapshots stay unchanged, each page keeps its original
collection time, and `now` becomes the extraction time.  An unchanged reparse adds nothing.
"""
from __future__ import annotations

import gzip
import hashlib
from dataclasses import replace
from datetime import datetime
from pathlib import Path

from core.fundamentals_http import WorkerLock
from core.fundamentals_store import reader, read_state
from core.fundamentals_writer import save_company
from core.screener_history import ParsedCompanyPage, parse_company_page

BUSY = 'A company-history worker is already running'


def reparse_archived(root: Path, now: datetime) -> dict:
    """Reparse the last good pages of every downloaded company and its aliases.

    Returns {'reparsed': [...], 'unchanged': [...], 'failed': {symbol: reason}, 'stopped_reason': str}.
    Per-company problems are reported, never raised.
    """
    report = {'reparsed': [], 'unchanged': [], 'failed': {}, 'stopped_reason': ''}
    root = Path(root)
    try:
        with WorkerLock(root):
            for symbol, pages in _parsed_companies(root, report['failed']):
                result = save_company(root, symbol, pages, now)
                report['reparsed' if result.inserted + result.revised else 'unchanged'].append(symbol)
    except BlockingIOError:
        report['stopped_reason'] = BUSY
    return report


def _parsed_companies(root: Path, failed: dict) -> list[tuple[str, list[ParsedCompanyPage]]]:
    """Parse every company's archived pages first, so the read connection closes before saving."""
    states = read_state('companies', {}, root=root)
    out = []
    with reader(root) as con:
        if con is None:
            return out
        for symbol in sorted(states):
            digests = states[symbol].get('source_digests') or []
            if not digests:
                continue
            try:
                pages = [_page(con, root, symbol, d) for d in digests]
            except Exception as exc:  # one bad archive must not stop the others
                failed[symbol] = f'{type(exc).__name__}: {exc}'[:400]
                continue
            # Pages are checked against the downloaded symbol; aliases reuse them, as the downloader does.
            out += [(name, [replace(pg, symbol=name) for pg in pages]) for name in [symbol] + _aliases(con, symbol)]
    return sorted(out, key=lambda item: item[0])


def _aliases(con, symbol: str) -> list[str]:
    rows = con.execute('SELECT symbol FROM aliases WHERE issuer=(SELECT issuer FROM aliases WHERE symbol=?) '
                       'AND symbol<>? ORDER BY symbol', (symbol, symbol)).fetchall()
    return [r[0] for r in rows]


def _page(con, root: Path, symbol: str, digest: str) -> ParsedCompanyPage:
    meta = con.execute('SELECT source_url, collected_at FROM observations WHERE digest=? ORDER BY id LIMIT 1',
                       (digest,)).fetchone()
    if meta is None:
        raise ValueError(f'no saved rows for archive {digest[:12]}')
    path = root / 'raw' / (digest + '.html.gz')
    try:
        raw = gzip.decompress(path.read_bytes())
    except (OSError, EOFError) as exc:
        raise ValueError(f'archive {digest[:12]} unreadable: {exc}') from exc
    if hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError(f'archive {digest[:12]} digest mismatch')
    return parse_company_page(raw.decode('utf-8'), symbol, meta['source_url'],
                              datetime.fromisoformat(meta['collected_at']))
