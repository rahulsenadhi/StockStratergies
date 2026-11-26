import json
from dataclasses import replace
from datetime import datetime, timezone

import pytest

from core.fundamentals_http import WorkerLock
from core.fundamentals_reparse import reparse_archived
from core.fundamentals_store import load
from core.fundamentals_writer import save_company, write_state
from core.screener_history import PARSER_VERSION, POLICY_VERSION
from tests.test_screener_history import NOW, parsed

CURRENT = PARSER_VERSION + ':' + POLICY_VERSION
LATER = datetime(2026, 11, 26, tzinfo=timezone.utc)


def seed(root, symbol='TEST.NS', aliases=()):
    """Save a page under an older extraction generation, as an earlier parser would have."""
    page = replace(parsed(), parser_version='old')
    save_company(root, symbol, [page], NOW)
    for alias in aliases:
        save_company(root, alias, [replace(page, symbol=alias)], NOW)
    write_state('companies', {symbol: {'source_digests': [page.digest], 'error': None}}, root=root)
    return page


def own(root, symbol='TEST.NS'):
    rows = load(symbol, root=root)  # load() returns every alias of the issuer
    return rows[rows['symbol'] == symbol]


def test_reparse_adds_current_generation_and_keeps_old_rows(tmp_path):
    page = seed(tmp_path)
    report = reparse_archived(tmp_path, LATER)
    assert report['reparsed'] == ['TEST.NS'] and report['failed'] == {}
    rows = own(tmp_path)
    assert set(rows['generation']) == {'old:1', CURRENT}
    new = rows[rows['generation'] == CURRENT]
    assert set(new['collected_at']) == {page.fetched_at.isoformat()}  # collection time kept
    assert set(new['extracted_at']) == {LATER.isoformat()}
    assert len(rows[rows['generation'] == 'old:1']) == len(new)


def test_reparse_twice_adds_nothing(tmp_path):
    seed(tmp_path)
    reparse_archived(tmp_path, LATER)
    before = len(own(tmp_path))
    report = reparse_archived(tmp_path, LATER)
    assert report['unchanged'] == ['TEST.NS']
    assert len(own(tmp_path)) == before


def test_reparse_covers_aliases_of_the_same_issuer(tmp_path):
    seed(tmp_path, aliases=('TEST2.NS',))
    report = reparse_archived(tmp_path, LATER)
    # Observations belong to the issuer, so the alias shares the new rows instead of duplicating them.
    assert report == {'reparsed': ['TEST.NS'], 'unchanged': ['TEST2.NS'], 'failed': {}, 'stopped_reason': ''}
    assert CURRENT in set(load('TEST2.NS', root=tmp_path)['generation'])


def test_missing_archive_is_reported_not_raised(tmp_path):
    page = seed(tmp_path)
    (tmp_path / 'raw' / (page.digest + '.html.gz')).unlink()
    report = reparse_archived(tmp_path, LATER)
    assert report['reparsed'] == []
    assert 'archive' in report['failed']['TEST.NS']
    assert set(own(tmp_path)['generation']) == {'old:1'}


def test_reparse_refuses_while_a_worker_runs(tmp_path):
    seed(tmp_path)
    with WorkerLock(tmp_path):
        report = reparse_archived(tmp_path, LATER)
    assert report['stopped_reason'] == 'A company-history worker is already running'
    assert report['reparsed'] == []


def test_cli_reparse_runs_offline(tmp_path, monkeypatch, capsys):
    import download_fundamentals as cli
    seed(tmp_path)
    monkeypatch.setattr(cli, 'universe_manifest', lambda *a, **k: pytest.fail('universe read'))
    monkeypatch.setattr(cli.requests, 'Session', lambda: pytest.fail('network used'))
    assert cli.main(['--data-dir', str(tmp_path), '--reparse']) == 0
    assert json.loads(capsys.readouterr().out)['reparsed'] == ['TEST.NS']
