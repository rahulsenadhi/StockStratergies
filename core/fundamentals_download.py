"""Resumable company-history collection; never writes prices or holdings."""
from __future__ import annotations

import ast
import csv
import hashlib
import io
import json
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import quote, unquote

from core.fundamentals_http import BudgetExpired, MissingPage, ORIGIN, PoliteClient, ProviderBlocked, WorkerLock
from core.fundamentals_store import read_state
from core.fundamentals_writer import IST, archive, save_company, write_state
from core.screener_history import PARSER_VERSION, POLICY_VERSION, parse_company_page


@dataclass
class CompanyTarget:
    symbol: str
    screener_code: str
    exchange: str
    isin: str | None
    included_by: list[str]
    aliases: list[str]
    identity_status: str = 'requires_page_validation'


SOURCE_COLUMNS = {
    'data/universe/combined_universe.csv': ['Symbol'], 'ipo_data/ipo_summary.csv': ['Ticker'],
    'momentum_edge_trades.csv': ['Ticker'], 'ipo_edge_trades.csv': ['Ticker'], 'pead_trades.csv': ['ticker'],
    'rebalance_log.csv': ['Top5_Stocks', 'Stocks_Bought', 'Stocks_Sold', 'Stocks_Held'],
}


def universe_manifest(repo_root: Path, archive_root: Path | None = None):
    targets, sources, funds = {}, {}, set()

    def add(symbol, source, isin=None):
        symbol = symbol.strip()
        if not symbol.endswith(('.NS', '.BO')) or symbol.startswith('^') or symbol in ('NIFTYBEES.NS',):
            return
        if isin and isin.startswith('INF'):  # mutual fund / ETF units: no company reports exist
            funds.add(symbol)
            return
        code, suffix = unquote(symbol).rsplit('.', 1)
        if any(c in code for c in '/\\?#') or not code:
            return
        key = code + '.' + suffix
        if key not in targets:
            targets[key] = CompanyTarget(symbol, code, 'BSE' if suffix == 'BO' else 'NSE', isin, [], [])
        target = targets[key]
        if isin and target.isin and target.isin != isin:
            raise ValueError('Conflicting ISIN for ' + symbol)
        target.isin = target.isin or isin
        if symbol not in target.aliases:
            target.aliases.append(symbol)
        if source not in target.included_by:
            target.included_by.append(source)

    for name, columns in SOURCE_COLUMNS.items():
        path = repo_root / name
        if not path.exists():
            sources[name] = {'missing': True}
            continue
        raw = path.read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        sources[name] = {'sha256': digest}
        if archive_root:
            folder = archive_root / 'inputs'
            folder.mkdir(parents=True, exist_ok=True)
            (folder / (digest + '.csv')).write_bytes(raw)
        for row in csv.DictReader(io.StringIO(raw.decode('utf-8-sig'))):
            for column in columns:
                for symbol in (row.get(column) or '').split(','):
                    add(symbol, name, row.get('ISIN') or None)
    path = repo_root / 'step1_download_data.py'
    if path.exists():
        raw = path.read_bytes()
        sources[path.name] = {'sha256': hashlib.sha256(raw).hexdigest()}
        # Read a literal without importing a downloader or executing side effects.
        for node in ast.parse(raw.decode('utf-8-sig')).body:
            if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == 'NIFTY_50_STOCKS' for t in node.targets):
                for symbol in ast.literal_eval(node.value):
                    add(symbol, path.name)
    ordered = sorted(targets.values(), key=lambda t: (not any('trades' in s or 'rebalance' in s for s in t.included_by), t.symbol))
    funds -= {alias for t in ordered for alias in t.aliases}
    return ordered, {'sources': sources, 'targets': [asdict(t) for t in ordered], 'excluded_funds': sorted(funds)}


def build_universe(repo_root: Path) -> list[CompanyTarget]:
    return universe_manifest(Path(repo_root))[0]


@dataclass
class DownloadConfig:
    root: Path
    targets: list[CompanyTarget]
    limit: int | None = 300
    max_seconds: int | None = 1200
    pilot: bool = False
    automatic: bool = False
    force: bool = False
    membership: dict | None = None


@dataclass
class RunSummary:
    fetched: int = 0
    unchanged: int = 0
    failed: dict = field(default_factory=dict)
    remaining: int = 0
    stopped_reason: str = ''
    started_at: str = ''
    finished_at: str = ''


def pilot_valid(root):
    marker = read_state('pilot_validated', {}, root=root)
    return marker.get('parser') == PARSER_VERSION and marker.get('policy') == POLICY_VERSION and marker.get('passed') is True


FAILURES_BEFORE_PAUSE = 10


class RepeatedFailures(ProviderBlocked):
    """Many companies failing in a row usually means a block in disguise (login pages, 5xx)."""

    def __init__(self, count: int):
        super().__init__('repeated failures')
        self.args = (f'{count} companies failed in a row; paused for 24 hours in case the site is blocking us',)


def run_download(config: DownloadConfig, *, session, clock, sleep) -> RunSummary:
    summary = RunSummary(started_at=clock.now().isoformat(), remaining=len(config.targets))
    try:
        with WorkerLock(config.root):
            return _run_locked(config, session, clock, sleep, summary)
    except BlockingIOError:
        summary.stopped_reason = 'A company-history worker is already running'
        summary.finished_at = clock.now().isoformat()
        return summary


def _run_locked(config, session, clock, sleep, summary):
    root = config.root
    stop_path = root / 'stop.request'
    states = read_state('companies', {}, root=root)
    now = clock.now()
    today = now.astimezone(IST).date().isoformat()
    try:
        if not config.pilot and not pilot_valid(root):
            summary.stopped_reason = 'Validate the company pilot before bulk or automatic collection'
            return summary
        blocked = read_state('blocked_until', None, root=root)
        if blocked and now < datetime.fromisoformat(blocked):
            summary.stopped_reason = 'Provider blocked requests; waiting until ' + blocked
            return summary
        if stop_path.exists():
            summary.stopped_reason = 'Stop requested; use --resume to continue'
            return summary
        if config.automatic and read_state('automatic_day', '', root=root) == today:
            summary.stopped_reason = 'An automatic batch already started today'
            return summary
        if config.automatic:
            write_state('automatic_day', today, root=root)
        if config.membership:
            write_state('membership', config.membership, root=root)
        eligible = []
        for t in config.targets:
            s = states.get(t.symbol, {})
            last = datetime.fromisoformat(s['last_success']) if s.get('last_success') else None
            retry = datetime.fromisoformat(s['retry_after']) if s.get('retry_after') else None
            # The retry delay protects rolling batches from one bad symbol; a forced run of
            # explicitly named symbols is an operator's choice and may retry at once.
            waiting = retry is not None and now < retry and not (config.pilot and config.force)
            if (config.force or last is None or (now - last).days >= 30) and not waiting:
                eligible.append(t)
        eligible.sort(key=lambda t: (bool(states.get(t.symbol, {}).get('last_success')),
                                     states.get(t.symbol, {}).get('last_success', ''),
                                     not any('trades' in s or 'rebalance' in s for s in t.included_by), t.symbol))
        summary.remaining = len(eligible)
        if not eligible:
            return summary
        deadline = clock.monotonic() + config.max_seconds if config.max_seconds else None
        client = PoliteClient(session, clock, sleep, deadline=deadline, stopped=stop_path.exists,
                              last_request=read_state('last_request_at', None, root=root),
                              on_request=lambda at: write_state('last_request_at', at, root=root))
        client.check_robots()
        in_a_row = 0
        for t in eligible[:config.limit] if config.limit else eligible:
            client._budget()
            previous = states.get(t.symbol, {})
            pages = []
            try:
                base = ORIGIN + '/company/' + quote(t.screener_code, safe='') + '/'
                try:
                    raw, url = client.fetch(base + 'consolidated/')
                    group = parse_company_page(raw, t.symbol, url, clock.now())
                    pages.append(group)
                    archive(root, group)
                except MissingPage:
                    group = None
                if group is None or (group.basis == 'consolidated' and (group.annual_period_count < 10 or 'standalone' in previous.get('bases', []))):
                    raw, url = client.fetch(base)
                    own = parse_company_page(raw, t.symbol, url, clock.now())
                    if own.basis != 'standalone':
                        raise ValueError('Standalone URL returned another accounting basis')
                    pages.append(own)
                    archive(root, own)
                result = save_company(root, t.symbol, pages, clock.now())
                for alias in t.aliases:
                    if alias != t.symbol:
                        save_company(root, alias, [replace(p, symbol=alias) for p in pages], clock.now())
                changed = result.inserted + result.revised
                summary.fetched += bool(changed)
                summary.unchanged += not changed
                summary.remaining -= 1
                states[t.symbol] = {'last_success': clock.now().isoformat(), 'last_attempt': clock.now().isoformat(),
                                    'bases': sorted({p.basis for p in pages}), 'isin': t.isin,
                                    'isin_source': 'saved universe; not independently verified on page',
                                    'source_digests': [p.digest for p in pages], 'error': None}
                in_a_row = 0
            except (ProviderBlocked, BudgetExpired):
                raise
            except Exception as exc:
                in_a_row += not isinstance(exc, MissingPage)  # an absent page says nothing about blocking
                summary.failed[t.symbol] = str(exc)[:400]
                # No page, a redirect to another company/fund, or a page without reports: unlikely to change soon.
                lasting = isinstance(exc, MissingPage) or any(
                    words in str(exc) for words in ('identity does not match', 'Missing financial reports'))
                states[t.symbol] = {**previous, 'last_attempt': clock.now().isoformat(), 'error': str(exc)[:400],
                                    'retry_after': (clock.now() + timedelta(days=30 if lasting else 1)).isoformat()}
            write_state('companies', states, root=root)
            write_state('run_summary', asdict(summary), root=root)
            print(f"Company reports: {summary.fetched} saved, {summary.unchanged} unchanged, {len(summary.failed)} failed, {summary.remaining} left", flush=True)
            if in_a_row >= FAILURES_BEFORE_PAUSE:
                raise RepeatedFailures(in_a_row)
    except ProviderBlocked as exc:
        write_state('blocked_until', (clock.now() + timedelta(seconds=exc.retry_after)).isoformat(), root=root)
        summary.stopped_reason = str(exc)
    except (BudgetExpired, ValueError, OSError) as exc:
        summary.stopped_reason = str(exc)
    except Exception as exc:
        summary.stopped_reason = f'Company download stopped: {type(exc).__name__}: {exc}'
    finally:
        summary.finished_at = clock.now().isoformat()
        write_state('run_summary', asdict(summary), root=root)
    return summary
