from datetime import date, datetime, timezone

import pytest

from core.screener_history import ParseError, estimated_available_from, parse_company_page

NOW = datetime(2026, 11, 22, tzinfo=timezone.utc)


def page_html(value='100', *, basis='Consolidated', symbol='TEST', extra='', headers=None):
    headers = headers or ['Mar 2023', 'Mar 2024']
    head = '<th></th>' + ''.join(f'<th>{h}</th>' for h in headers)
    vals = ''.join(f'<td>{value}</td>' for _ in headers)
    return (f'<html><h1>Test Ltd</h1><a>NSE: {symbol}</a><a>BSE: 500001</a>'
            f'<section id="profit-loss"><p class="sub">{basis} Figures in Rs. Crores</p>'
            f'<table class="data-table"><thead><tr>{head}</tr></thead>'
            f'<tbody><tr><td>Sales +</td>{vals}</tr></tbody></table></section>{extra}</html>')


def parsed(value='100', **kwargs):
    return parse_company_page(page_html(value, **kwargs), 'TEST.NS',
                              'https://www.screener.in/company/TEST/consolidated/', NOW)


@pytest.mark.parametrize('table,end,kind,expected', [
    ('profit_loss', '2024-03-31', 'annual', '2024-08-01'),
    ('quarters', '2024-06-30', 'quarterly', '2024-08-29'),
    ('quarters', '2020-03-31', 'quarterly', '2020-08-01'),
    ('quarters', '2020-06-30', 'quarterly', '2020-09-16'),
    ('shareholding_quarterly', '2020-03-31', 'shareholding', '2020-05-16'),
    ('balance_sheet', '2024-09-30', 'unknown', '2025-01-31'),
])
def test_availability(table, end, kind, expected):
    assert estimated_available_from(table, date.fromisoformat(end), filing_class=kind,
                                    evidence='explicit_source') == date.fromisoformat(expected)


def test_values_identity_and_missing_coverage():
    p = parsed('1,234.50')
    assert p.exchange_ids == {'NSE': 'TEST', 'BSE': '500001'}
    assert p.basis == 'consolidated'
    assert p.annual_period_count == 2
    assert p.rows[0]['value'] == 1234.5
    assert p.rows[0]['unit'] == 'INR_crore'
    assert p.coverage['cash_flow'] == 'missing'
    assert p.rows[0]['duration_evidence'] == 'inferred_cadence'


@pytest.mark.parametrize('raw,expected', [('', None), ('-', None), ('0', 0), ('(1.25)', -1.25), ('−2', -2)])
def test_missing_zero_and_negative(raw, expected):
    assert parsed(raw).rows[0]['value'] == expected


def test_ttm_excluded_and_non_march_kept():
    p = parsed(headers=['Dec 2022', 'Dec 2023', 'TTM'])
    assert len(p.rows) == 2
    assert p.rows[0]['period_end'] == '2022-12-31'


@pytest.mark.parametrize('headers', [['Mar 2024', 'Mar 2023'], ['Mar 2024', 'Mar 2024'], ['Oops 2024']])
def test_bad_headers_fail(headers):
    with pytest.raises(ParseError):
        parsed(headers=headers)


def test_wrong_issuer_and_shifted_rows_rejected():
    with pytest.raises(ParseError, match='identity'):
        parsed(symbol='OTHER')
    bad = page_html().replace('<td>100</td>', '', 1)
    with pytest.raises(ParseError, match='column'):
        parse_company_page(bad, 'TEST.NS', 'https://www.screener.in/company/TEST/', NOW)


def test_standalone_from_content_not_url_and_login_widget():
    assert parsed(basis='Standalone', extra='<div>Log in to view insights</div>').basis == 'standalone'
    with pytest.raises(ParseError):
        parse_company_page('<h1>Login</h1>', 'TEST.NS', 'https://www.screener.in/company/TEST/', NOW)


def test_unknown_row_unit_is_not_coerced():
    raw = page_html().replace('Sales +', 'Some new metric')
    p = parse_company_page(raw, 'TEST.NS', 'https://www.screener.in/company/TEST/', NOW)
    assert p.rows[0]['unit'] == 'unknown'
    assert p.rows[0]['quality'] == 'unsupported_unit'


def test_explicit_duration_and_balance_sheet_instant():
    extra = ('<section id="balance-sheet"><p class="sub">Consolidated Figures in Rs. Crores</p>'
             '<table class="data-table"><thead><tr><th></th><th>Sep 2024</th></tr></thead>'
             '<tbody><tr><td>Total Assets</td><td>100</td></tr>'
             '<tr><td>Total Liabilities</td><td>100</td></tr></tbody></table></section>')
    p = parsed(extra=extra)
    assert p.rows[-1]['period_kind'] == 'instant'
    with pytest.raises(ParseError, match='balance'):
        parsed(extra=extra.replace('<td>Total Liabilities</td><td>100', '<td>Total Liabilities</td><td>90'))


def test_real_fixture():
    from pathlib import Path
    raw = (Path(__file__).parent / 'fixtures/screener/reliance.html').read_text(encoding='utf-8')
    p = parse_company_page(raw, 'RELIANCE.NS', 'https://www.screener.in/company/RELIANCE/consolidated/', NOW)
    sales = next(r for r in p.rows if r['table'] == 'profit_loss' and r['item'] == 'sales' and r['period_end'] == '2015-03-31')
    assert sales['value'] == 374372
    assert p.coverage['shareholding_yearly'] == 'present'
    assert p.coverage['shareholding_quarterly'] == 'present'


def test_standalone_column_and_short_reporting_duration():
    p = parsed(headers=['Mar 2023 (S)', 'Mar 2024 10m'])
    assert p.rows[0]['basis'] == 'standalone'
    assert p.rows[1]['basis'] == 'consolidated'
    assert p.rows[1]['duration_months'] == 10
    assert p.rows[1]['duration_evidence'] == 'explicit_source'
    assert p.rows[1]['period_kind'] == 'unknown'
    assert p.annual_period_count == 0


def test_exact_source_date_inside_the_labelled_month_is_kept():
    # Shareholding can be reported on an event date, e.g. "Nov 2026" dated 2026-11-05.
    raw = page_html().replace('<th>Mar 2024</th>', '<th data-date-key="2024-03-15">Mar 2024</th>')
    p = parse_company_page(raw, 'TEST.NS', 'https://www.screener.in/company/TEST/', NOW)
    assert [r['period_end'] for r in p.rows] == ['2023-03-31', '2024-03-15']
    other_month = page_html().replace('<th>Mar 2024</th>', '<th data-date-key="2024-04-30">Mar 2024</th>')
    with pytest.raises(ParseError, match='Contradictory'):
        parse_company_page(other_month, 'TEST.NS', 'https://www.screener.in/company/TEST/', NOW)


def test_gap_to_previous_column_establishes_duration():
    p = parsed(headers=['Mar 2022', 'Mar 2023', 'Mar 2024'])
    assert [r['duration_evidence'] for r in p.rows] == ['inferred_cadence', 'consecutive_columns', 'consecutive_columns']
    assert {r['duration_months'] for r in p.rows} == {12}


def test_unconfirmed_quarter_uses_the_cautious_date():
    quarters = ('<section id="quarters"><p class="sub">Consolidated Figures in Rs. Crores</p>'
                '<table class="data-table"><thead><tr><th></th><th>Jun 2024</th><th>Sep 2024</th></tr></thead>'
                '<tbody><tr><td>Sales +</td><td>1</td><td>2</td></tr></tbody></table></section>')
    rows = [r for r in parsed(extra=quarters).rows if r['table'] == 'quarters']
    assert [(r['duration_evidence'], r['available_from']) for r in rows] == [
        ('inferred_cadence', '2024-10-31'),     # first column: length unconfirmed, + 123 days
        ('consecutive_columns', '2024-11-29')]  # confirmed quarter, + 60 days


CONSOLIDATED_VIEW = '<a href="/insights/company/1/quarter/?is_consolidated=1">Insights</a>'


def test_caption_without_basis_uses_the_page_view():
    # Companies reporting one basis get "Figures in Rs. Crores" with no basis word.
    cons = parsed(basis='', extra=CONSOLIDATED_VIEW, headers=['Mar 2023 (S)', 'Mar 2024 (S)'])
    assert cons.basis == 'consolidated'
    assert {r['basis'] for r in cons.rows} == {'standalone'}
    stand = parse_company_page(page_html(basis=''), 'TEST.NS', 'https://www.screener.in/company/TEST/', NOW)
    assert stand.basis == 'standalone' and {r['basis'] for r in stand.rows} == {'standalone'}
