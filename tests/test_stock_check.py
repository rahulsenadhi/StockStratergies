import numpy as np
import pandas as pd

from core.fundamentals_store import HistorySnapshot
from core.stock_check import price_checks, report_checks

QUARTER_ENDS = ['2024-09-30', '2024-12-31', '2025-03-31', '2025-06-30',
                '2025-09-30', '2025-12-31', '2026-03-31', '2026-06-30']


def history(rows):
    return HistorySnapshot(pd.DataFrame(rows), {}, [], [], {}, 'estimated', 'test')


def row(table, item, end, value, kind=None):
    kind = kind or {'quarters': 'quarterly', 'balance_sheet': 'instant'}.get(table,
                                                                           'instant' if table.startswith('shareholding') else 'annual')
    months = {'quarterly': 3, 'annual': 12}.get(kind, 0)
    return dict(table=table, item=item, period_end=end, basis='consolidated', value=value, quality='ok',
                period_kind=kind, duration_months=months, duration_evidence='explicit_source')


def quarters(item, values):
    return [row('quarters', item, end, v) for end, v in zip(QUARTER_ENDS, values)]


def outcome(checks, key):
    return next(c.outcome for c in checks if c.key == key)


def no_price(end):
    return None


def test_quarterly_ttm_growth():
    rows = quarters('sales', [10] * 4 + [12] * 4) + quarters('net_profit', [5] * 4 + [4] * 4)
    checks = report_checks(history(rows), 100, price_at=no_price)
    assert outcome(checks, 'ttm_sales_grew') == 'pass'
    assert outcome(checks, 'ttm_profit_grew') == 'fail'


def test_roe_and_low_debt():
    rows = [row('ratios', 'roe', '2026-03-31', 18), row('balance_sheet', 'borrowings', '2026-03-31', 40),
            row('balance_sheet', 'equity_capital', '2026-03-31', 10), row('balance_sheet', 'reserves', '2026-03-31', 90)]
    checks = report_checks(history(rows), 100, price_at=no_price)
    assert outcome(checks, 'roe_15') == 'pass'
    assert outcome(checks, 'low_debt') == 'pass'


def test_bank_low_debt_unknown():
    rows = [row('balance_sheet', 'borrowing', '2026-03-31', 400), row('balance_sheet', 'equity_capital', '2026-03-31', 10),
            row('balance_sheet', 'reserves', '2026-03-31', 90), row('profit_loss', 'financing_profit', '2026-03-31', 5)]
    assert outcome(report_checks(history(rows), 100, price_at=no_price), 'low_debt') == 'unknown'


def test_no_history_report_checks_unknown():
    checks = report_checks(history([]), 100, price_at=no_price)
    assert {c.outcome for c in checks} == {'unknown'}
    assert {c.group for c in checks} == {'strength', 'ownership', 'value'}


def test_ownership_checks():
    rows = [row('shareholding_quarterly', 'fiis', '2026-06-30', 10), row('shareholding_quarterly', 'fiis', '2026-09-30', 11),
            row('shareholding_quarterly', 'diis', '2026-06-30', 5), row('shareholding_quarterly', 'diis', '2026-09-30', 5),
            row('shareholding_quarterly', 'promoters', '2026-06-30', 50), row('shareholding_quarterly', 'promoters', '2026-09-30', 49.6)]
    checks = report_checks(history(rows), 100, price_at=no_price)
    assert outcome(checks, 'funds_buying') == 'pass'
    assert outcome(checks, 'promoter_steady') == 'pass'


def test_pe_below_own_median():
    rows = [row('profit_loss', 'eps_in_rs', f'{y}-03-31', 10) for y in range(2020, 2027)]
    rows += [row('profit_loss', 'net_profit', '2026-03-31', 100)]
    checks = report_checks(history(rows), 150, price_at=lambda end: 200.0)   # now P/E 15, past P/E 20
    assert outcome(checks, 'pe_below_own_median') == 'pass'
    assert outcome(checks, 'makes_profit') == 'pass'
    assert outcome(report_checks(history(rows), 250, price_at=lambda end: 200.0), 'pe_below_own_median') == 'fail'


def test_price_trend_checks():
    idx = pd.bdate_range('2025-01-01', periods=300)
    prices = pd.DataFrame({'Close': np.linspace(100, 400, 300)}, index=idx)
    nifty = pd.Series(100.0, index=idx)
    checks = price_checks(prices, nifty)
    assert {c.key: c.outcome for c in checks} == {'above_short': 'pass', 'above_long': 'pass',
                                                  'near_high': 'pass', 'beats_nifty_6m': 'pass'}
    assert {c.group for c in checks} == {'trend'}


def test_short_price_history_unknown():
    idx = pd.bdate_range('2026-01-01', periods=30)
    checks = price_checks(pd.DataFrame({'Close': np.linspace(100, 120, 30)}, index=idx), pd.Series(100.0, index=idx))
    assert {c.outcome for c in checks} == {'unknown'}
