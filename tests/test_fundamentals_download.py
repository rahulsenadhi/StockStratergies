from datetime import datetime, timezone, timedelta
from pathlib import Path

import pytest

from core.fundamentals_download import DownloadConfig, CompanyTarget, run_download, build_universe
from core.fundamentals_http import PoliteClient, ProviderBlocked, WorkerLock
from core.fundamentals_store import coverage, read_state
from tests.test_screener_history import page_html


class Clock:
    def __init__(self):
        self.seconds = 0
    def monotonic(self):
        return self.seconds
    def now(self):
        return datetime(2026, 11, 22, tzinfo=timezone.utc) + timedelta(seconds=self.seconds)
    def sleep(self, seconds):
        self.seconds += seconds


class Response:
    def __init__(self, status=200, body='', headers=None):
        self.status_code, self.body, self.headers = status, body, headers or {}
        self.encoding = 'utf-8'
    def iter_content(self, chunk_size=65536):
        yield self.body.encode()
    def close(self):
        pass


class Session:
    def __init__(self, responses, clock):
        self.responses, self.calls, self.clock = list(responses), [], clock
    def get(self, url, **kwargs):
        self.calls.append((url, self.clock.seconds, kwargs))
        assert kwargs['allow_redirects'] is False
        return self.responses.pop(0)


def target():
    return CompanyTarget('TEST.NS', 'TEST', 'NSE', None, ['test'], ['TEST.NS'])


def test_spacing_retry_and_redirect():
    clock = Clock()
    session = Session([Response(200, 'User-agent: *\n'), Response(500),
                       Response(302, headers={'Location': '/company/TEST/'}), Response(200, page_html())], clock)
    client = PoliteClient(session, clock, clock.sleep)
    client.check_robots()
    _, url = client.fetch('https://www.screener.in/company/TEST/consolidated/')
    assert url.endswith('/TEST/')
    assert all(b[1] - a[1] >= 3 for a, b in zip(session.calls, session.calls[1:]))


@pytest.mark.parametrize('status', [403, 429])
def test_block_stops_and_persists_cooldown(tmp_path, status):
    clock = Clock()
    session = Session([Response(200, 'User-agent: *\n'), Response(status, headers={'Retry-After': '90000'})], clock)
    config = DownloadConfig(tmp_path, [target()], pilot=True)
    result = run_download(config, session=session, clock=clock, sleep=clock.sleep)
    assert 'blocked' in result.stopped_reason
    assert len(session.calls) == 2
    assert read_state('blocked_until', root=tmp_path) > clock.now().isoformat()
    result = run_download(config, session=session, clock=clock, sleep=clock.sleep)
    assert len(session.calls) == 2


def test_short_history_fallback_and_atomic_failure(tmp_path):
    clock = Clock()
    session = Session([Response(200, 'User-agent: *\n'), Response(200, page_html()), Response(404)], clock)
    result = run_download(DownloadConfig(tmp_path, [target()], pilot=True), session=session, clock=clock, sleep=clock.sleep)
    assert result.failed
    assert coverage(root=tmp_path).empty


def test_success_resume_and_fresh_skip(tmp_path):
    clock = Clock()
    session = Session([Response(200, 'User-agent: *\n'), Response(200, page_html()),
                       Response(200, page_html(basis='Standalone'))], clock)
    config = DownloadConfig(tmp_path, [target()], pilot=True)
    result = run_download(config, session=session, clock=clock, sleep=clock.sleep)
    assert result.fetched == 1
    assert len(coverage(root=tmp_path)) == 1
    result = run_download(config, session=session, clock=clock, sleep=clock.sleep)
    assert result.remaining == 0
    assert len(session.calls) == 3


def test_lock_release_and_exclusion(tmp_path):
    with WorkerLock(tmp_path):
        with pytest.raises(BlockingIOError):
            with WorkerLock(tmp_path):
                pass
    with WorkerLock(tmp_path):
        pass


def test_missing_pilot_marker_defers_without_network(tmp_path):
    clock = Clock()
    session = Session([], clock)
    r = run_download(DownloadConfig(tmp_path, [target()]), session=session, clock=clock, sleep=clock.sleep)
    assert 'pilot' in r.stopped_reason
    assert session.calls == []


def test_robots_and_cross_origin_redirect_rejected():
    clock = Clock()
    s = Session([Response(200, 'User-agent: *\nDisallow: /company/'), Response(200)], clock)
    client = PoliteClient(s, clock, clock.sleep)
    client.check_robots()
    with pytest.raises(ValueError, match='robots'):
        client.fetch('https://www.screener.in/company/TEST/')
    s = Session([Response(200, 'User-agent: *\n'), Response(302, headers={'Location': 'https://example.com/'})], clock)
    client = PoliteClient(s, clock, clock.sleep)
    client.check_robots()
    with pytest.raises(ValueError, match='redirect'):
        client.fetch('https://www.screener.in/company/TEST/')


def test_universe_includes_old_trades_and_encoding_alias(tmp_path):
    folder = tmp_path / 'data/universe'
    folder.mkdir(parents=True)
    (folder/'combined_universe.csv').write_text('Symbol,ISIN,Exchange\nM%26M.NS,ISIN1,NSE\n500009.BO,ISIN2,BSE\n')
    (tmp_path/'momentum_edge_trades.csv').write_text('Ticker,Entry_Date\nOLD.NS,2020-01-01\nM&M.NS,2020-01-01\n')
    targets = build_universe(tmp_path)
    assert {t.screener_code for t in targets} == {'OLD', 'M&M', '500009'}
    assert set(next(t for t in targets if t.screener_code == 'M&M').aliases) == {'M&M.NS', 'M%26M.NS'}


def test_forced_named_symbols_skip_the_failure_retry_delay(tmp_path):
    from core.fundamentals_writer import write_state
    clock = Clock()
    later = (clock.now() + timedelta(days=1)).isoformat()
    write_state('companies', {'TEST.NS': {'error': 'old parser', 'retry_after': later}}, root=tmp_path)
    waiting = Session([], clock)
    r = run_download(DownloadConfig(tmp_path, [target()], pilot=True), session=waiting, clock=clock, sleep=clock.sleep)
    assert r.remaining == 0 and waiting.calls == []  # a plain run still waits a day
    session = Session([Response(200, 'User-agent: *\n'), Response(200, page_html()),
                       Response(200, page_html(basis='Standalone'))], clock)
    r = run_download(DownloadConfig(tmp_path, [target()], pilot=True, force=True),
                     session=session, clock=clock, sleep=clock.sleep)
    assert r.fetched == 1 and r.failed == {}


def test_many_failures_in_a_row_pause_the_run(tmp_path):
    # A login/challenge page on every company is a block in disguise: stop, do not walk the universe.
    clock = Clock()
    targets = [CompanyTarget(f'T{i}.NS', f'T{i}', 'NSE', None, ['test'], [f'T{i}.NS']) for i in range(15)]
    session = Session([Response(200, 'User-agent: *\n')] + [Response(200, '<h1>Login</h1>')] * 15, clock)
    r = run_download(DownloadConfig(tmp_path, targets, limit=None, max_seconds=None, pilot=True),
                     session=session, clock=clock, sleep=clock.sleep)
    assert len(session.calls) == 1 + 10
    assert 'in a row' in r.stopped_reason
    assert read_state('blocked_until', root=tmp_path) > clock.now().isoformat()


def test_retry_after_is_clamped_to_a_finite_week():
    from core.fundamentals_http import ProviderBlocked
    assert ProviderBlocked(429, float('inf')).retry_after == 7 * 86400
    assert ProviderBlocked(429, float('nan')).retry_after == 86400
    assert ProviderBlocked(429, 10).retry_after == 86400
    assert ProviderBlocked(429, 3 * 86400).retry_after == 3 * 86400


def test_absent_company_page_waits_a_month(tmp_path):
    clock = Clock()
    session = Session([Response(200, 'User-agent: *\n'), Response(404), Response(404)], clock)
    run_download(DownloadConfig(tmp_path, [target()], pilot=True), session=session, clock=clock, sleep=clock.sleep)
    retry = datetime.fromisoformat(read_state('companies', root=tmp_path)['TEST.NS']['retry_after'])
    assert retry - clock.now() >= timedelta(days=30)


def test_fund_units_are_not_companies(tmp_path):
    from core.fundamentals_download import universe_manifest
    folder = tmp_path / 'data/universe'
    folder.mkdir(parents=True)
    (folder/'combined_universe.csv').write_text(
        'Symbol,ISIN,Exchange\n537007.BO,INF109K012R6,BSE\n500009.BO,INE001A01036,BSE\n')
    targets, manifest = universe_manifest(tmp_path)
    assert [t.symbol for t in targets] == ['500009.BO']
    assert manifest['excluded_funds'] == ['537007.BO']


def test_page_without_financial_reports_waits_a_month(tmp_path):
    clock = Clock()
    fund = ('<html><h1>Some ETF</h1><a>NSE: TEST</a><a>BSE: 500001</a></html>')
    session = Session([Response(200, 'User-agent: *\n'), Response(200, fund)], clock)
    run_download(DownloadConfig(tmp_path, [target()], pilot=True), session=session, clock=clock, sleep=clock.sleep)
    retry = datetime.fromisoformat(read_state('companies', root=tmp_path)['TEST.NS']['retry_after'])
    assert retry - clock.now() >= timedelta(days=30)
