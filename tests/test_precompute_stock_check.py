import json
from datetime import datetime, timezone

import numpy as np
import pandas as pd

import precompute_stock_check as psc
from core.fundamentals_writer import create_snapshot, save_company
from core.screener_history import PARSER_VERSION, POLICY_VERSION, parse_company_page
from tests.test_screener_history import NOW, page_html

RESEARCH = {'strategies': {
    'momentum_edge': {'checks': {'sales_grew': {'verdict': 'Helped'}, 'profit_grew': {'verdict': 'Did not help'},
                                 'pe': {'verdict': 'Mixed'}}},
    'monthly_rotation': {'checks': {'profit_grew': {'verdict': 'Did not help'}, 'roa_improved': {'verdict': 'Too few cases'}}},
    'ipo_edge': {'error': 'no prices'}}}


def test_weights_from_research():
    w = psc.weights(RESEARCH)
    assert w['sales_grew'] == (2, 'helped')
    assert w['profit_grew'] == (0, 'did_not_help')
    assert w['pe_below_own_median'] == (1, 'not_proven')
    assert w['pe_cheapest_third_industry'] == (1, 'not_proven')
    assert w['roa_improved'] == (1, 'not_proven')
    assert w['roe_15'] == (1, 'not_researched')


def test_weights_without_research():
    assert set(psc.weights(None).values()) == {(1, 'not_researched')}


def test_score_and_band():
    checks = [{'group': 'strength', 'outcome': 'pass', 'weight': 2}, {'group': 'strength', 'outcome': 'fail', 'weight': 1},
              {'group': 'strength', 'outcome': 'unknown', 'weight': 1}, {'group': 'strength', 'outcome': 'pass', 'weight': 0},
              {'group': 'trend', 'outcome': 'unknown', 'weight': 1}]
    assert psc.score(checks, 'strength') == 67
    assert psc.score(checks, 'trend') is None
    assert [psc.band(s) for s in (44, 45, 55, 56, None)] == ['low', 'middle', 'middle', 'high', None]


def test_candidates_tags(tmp_path):
    (tmp_path / 'momentum_edge_signals.csv').write_text('Ticker,Signal\nIDFCFIRSTB,Near Breakout\n', encoding='utf-8')
    rank = 'Rank,Ticker,RS_Score\n' + ''.join(f'{i},S{i}.NS,{10 - i}\n' for i in range(1, 8))
    (tmp_path / 'live_rankings.csv').write_text(rank, encoding='utf-8')
    (tmp_path / 'ui_portfolio.json').write_text(json.dumps({'positions': [{'symbol': 'S1.NS'}]}), encoding='utf-8')
    tags = psc.candidates(tmp_path)
    assert tags['IDFCFIRSTB.NS'] == ['Momentum setup: Near Breakout']
    assert tags['S1.NS'] == ['Monthly top 5', 'Holding']
    assert 'S6.NS' not in tags


def prices(path, n=300, start=100.0, end=200.0):
    idx = pd.bdate_range('2025-06-02', periods=n)
    pd.DataFrame({'Date': idx, 'Close': np.linspace(start, end, n)}).to_csv(path, index=False)


def test_build_writes_rows_with_tags_first(tmp_path):
    hroot = tmp_path / 'fundamentals'
    for sym, code in (('AAA', '500111'), ('TEST', '500222')):
        raw = page_html(symbol=sym).replace('500001', code)
        page = parse_company_page(raw, f'{sym}.NS', f'https://www.screener.in/company/{sym}/', NOW)
        save_company(hroot, f'{sym}.NS', [page], datetime(2026, 11, 22, tzinfo=timezone.utc))
    sid = create_snapshot(hroot, mode='estimated', generation_id=PARSER_VERSION + ':' + POLICY_VERSION)
    folder = tmp_path / 'data' / 'nse_bse'
    folder.mkdir(parents=True)
    for name in ('AAA.NS', 'TEST.NS', '^NSEI'):
        prices(folder / f'{name}.csv')
    (tmp_path / 'ui_portfolio.json').write_text(json.dumps({'positions': [{'symbol': 'TEST.NS'}]}), encoding='utf-8')
    doc = psc.build(tmp_path, hroot, sid)
    assert doc['version'] == 1 and doc['snapshot_id'] == sid
    assert [r['symbol'] for r in doc['rows']] == ['TEST.NS', 'AAA.NS']
    first = doc['rows'][0]
    assert first['tags'] == ['Holding'] and first['close'] == 200.0
    assert {c['group'] for c in first['checks']} == {'strength', 'ownership', 'value', 'trend'}
    assert all(c['evidence'] == 'not_researched' for c in first['checks'])
    assert first['passed'] + first['failed'] <= len(first['checks'])


def setup_two(tmp_path, aaa_bars=300, bo_alias=False):
    hroot = tmp_path / 'fundamentals'
    for sym, code in (('AAA', '500111'), ('TEST', '500222')):
        raw = page_html(symbol=sym).replace('500001', code)
        page = parse_company_page(raw, f'{sym}.NS', f'https://www.screener.in/company/{sym}/', NOW)
        save_company(hroot, f'{sym}.NS', [page], datetime(2026, 11, 22, tzinfo=timezone.utc))
        if bo_alias and sym == 'TEST':
            from dataclasses import replace
            save_company(hroot, 'TEST.BO', [replace(page, symbol='TEST.BO')], datetime(2026, 11, 22, tzinfo=timezone.utc))
    sid = create_snapshot(hroot, mode='estimated', generation_id=PARSER_VERSION + ':' + POLICY_VERSION)
    folder = tmp_path / 'data' / 'nse_bse'
    folder.mkdir(parents=True)
    prices(folder / 'AAA.NS.csv', n=aaa_bars)
    for name in ('TEST.NS', '^NSEI') + (('TEST.BO',) if bo_alias else ()):
        prices(folder / f'{name}.csv')
    return hroot, sid


def test_tags_follow_the_company_across_its_symbols(tmp_path):
    hroot, sid = setup_two(tmp_path, bo_alias=True)
    (tmp_path / 'ui_portfolio.json').write_text(json.dumps({'positions': [{'symbol': 'TEST.NS'}]}), encoding='utf-8')
    rows = psc.build(tmp_path, hroot, sid)['rows']
    test_row = next(r for r in rows if r['symbol'].startswith('TEST'))
    assert test_row['tags'] == ['Holding']


def test_stale_prices_make_trend_checks_unknown(tmp_path):
    hroot, sid = setup_two(tmp_path, aaa_bars=250)          # AAA stops 50 trading days before Nifty
    aaa = next(r for r in psc.build(tmp_path, hroot, sid)['rows'] if r['symbol'] == 'AAA.NS')
    assert aaa['prices_stale'] is True and aaa['price_date'] < '2026-08-01'
    assert {c['outcome'] for c in aaa['checks'] if c['group'] == 'trend'} == {'unknown'}


def test_candidate_without_company_data_is_still_listed(tmp_path):
    hroot, sid = setup_two(tmp_path)
    (tmp_path / 'ui_portfolio.json').write_text(json.dumps({'positions': [{'symbol': 'NEWIPO.NS'}]}), encoding='utf-8')
    row = next(r for r in psc.build(tmp_path, hroot, sid)['rows'] if r['symbol'] == 'NEWIPO.NS')
    assert row['tags'] == ['Holding'] and row['checks'] == [] and row['close'] is None
    assert 'No saved company data' in row['note']


def test_rows_carry_pe_and_pb_fields(tmp_path):
    hroot, sid = setup_two(tmp_path)
    (tmp_path / 'ui_portfolio.json').write_text(json.dumps({'positions': [{'symbol': 'NEWIPO.NS'}]}), encoding='utf-8')
    rows = psc.build(tmp_path, hroot, sid)['rows']
    for r in rows:                                   # the test pages have sales only, so no P/B
        assert {'pe', 'pb', 'book_value_per_share'} <= set(r) and r['pb'] is None


def test_main_saves_the_daily_record(tmp_path, monkeypatch):
    hroot, sid = setup_two(tmp_path)
    saved = []
    monkeypatch.setattr(psc, 'ROOT', tmp_path)
    monkeypatch.setattr(psc, 'DEFAULT_ROOT', hroot)
    monkeypatch.setattr(psc, 'record_scores', lambda doc: saved.append(doc['prices_as_of']) or 2)
    assert psc.main([]) == 0
    assert saved == [psc.json.loads((tmp_path / psc.OUT_NAME).read_text(encoding='utf-8'))['prices_as_of']]


def test_main_reports_a_failed_record(tmp_path, monkeypatch):
    hroot, sid = setup_two(tmp_path)
    monkeypatch.setattr(psc, 'ROOT', tmp_path)
    monkeypatch.setattr(psc, 'DEFAULT_ROOT', hroot)

    def boom(doc):
        raise OSError('disk full')
    monkeypatch.setattr(psc, 'record_scores', boom)
    assert psc.main([]) == 1
    assert (tmp_path / psc.OUT_NAME).exists()          # the page data is still written
