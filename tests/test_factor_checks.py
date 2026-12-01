import pandas as pd

from core.factor_checks import CHECKS, evaluate
from core.fundamentals_store import HistorySnapshot


def history(rows):
    return HistorySnapshot(pd.DataFrame(rows), {}, [], [], {}, 'estimated', 'test')


def row(table, item, year, value, **kwargs):
    base = dict(table=table, item=item, period_end=f'{year}-03-31', basis='consolidated', value=value,
                quality='ok', period_kind='instant' if table == 'balance_sheet' else 'annual',
                duration_months=0 if table == 'balance_sheet' else 12, duration_evidence='explicit_source')
    return {**base, **kwargs}


def company(sales=(100, 120), profit=(10, 8), assets=(200, 200), cash=15, borrow=(50, 40), opm=(10, 12), eps=20,
            sales_item='sales', extra=()):
    rows = []
    for year, s, p, a, b, o in zip((2023, 2024), sales, profit, assets, borrow, opm):
        rows += [row('profit_loss', sales_item, year, s), row('profit_loss', 'net_profit', year, p),
                 row('balance_sheet', 'total_assets', year, a), row('balance_sheet', 'borrowings', year, b),
                 row('profit_loss', 'opm', year, o)]
    rows += [row('cash_flow', 'cash_from_operating_activity', 2024, cash), row('profit_loss', 'eps_in_rs', 2024, eps)]
    return rows + list(extra)


def test_growth_and_cash_checks():
    r = evaluate(history(company()), close=400)
    assert {k: r.outcomes[k] for k in CHECKS} == {
        'sales_grew': 'pass', 'profit_grew': 'fail', 'profitable': 'pass', 'roa_improved': 'fail',
        'cash_flow_positive': 'pass', 'cash_above_profit': 'pass', 'asset_turnover_improved': 'pass',
        'borrowing_fell': 'pass', 'margin_improved': 'pass'}
    assert r.financial is False


def test_no_history_is_all_unknown():
    r = evaluate(history([]), close=400)
    assert set(r.outcomes.values()) == {'unknown'}
    assert r.pe is None and r.loss_making is None


def test_inferred_older_year_makes_growth_unknown():
    rows = company()
    for x in rows:
        if x['period_end'].startswith('2023') and x['table'] == 'profit_loss':
            x['duration_evidence'] = 'inferred_cadence'
    r = evaluate(history(rows), close=400)
    assert r.outcomes['sales_grew'] == 'unknown'
    assert r.outcomes['profitable'] == 'pass'


def test_financial_company():
    rows = company(sales_item='revenue', extra=[row('profit_loss', 'financing_profit', 2024, 5)])
    r = evaluate(history(rows), close=400)
    assert r.financial is True
    assert r.outcomes['sales_grew'] == 'pass'
    for name in ('asset_turnover_improved', 'borrowing_fell', 'margin_improved', 'quality_count'):
        assert r.outcomes[name] == 'unknown'


def test_pe_and_loss_making():
    r = evaluate(history(company(eps=20)), close=400)
    assert r.pe == 20.0 and r.loss_making is False
    r = evaluate(history(company(eps=-1)), close=400)
    assert r.pe is None and r.loss_making is True


def test_quality_count_groups():
    # 7 of the first 8 pass (profit grew too): high
    assert evaluate(history(company(profit=(10, 12))), close=400).outcomes['quality_count'] == 'high'
    rows = [x for x in company() if x['item'] != 'total_assets']  # roa, turnover, borrowing unknown
    assert evaluate(history(rows), close=400).outcomes['quality_count'] == 'unknown'


# ---------------------------------------------------------------- price to book (recorded daily from 2026-12-01)

def with_book(equity=10, reserves=190, profit=(10, 8), eps=20):
    return company(profit=profit, eps=eps, extra=[row('balance_sheet', 'equity_capital', 2024, equity),
                                                   row('balance_sheet', 'reserves', 2024, reserves)])


def test_price_to_book_from_equity_and_shares():
    from core.factor_checks import price_to_book
    r = evaluate(history(with_book(equity=4, reserves=196)), close=400)   # 8 / 20 = 0.4 crore shares
    assert price_to_book(r.values, 400) == (0.8, 500.0)                    # face value Rs 10; book 200 / 0.4


def test_price_to_book_for_a_loss_maker_uses_the_loss_and_eps_sign():
    from core.factor_checks import price_to_book
    r = evaluate(history(with_book(equity=4, reserves=196, profit=(10, -8), eps=-20)), close=400)
    assert price_to_book(r.values, 400) == (0.8, 500.0)


def test_price_to_book_unknown_when_inputs_are_unsafe():
    from core.factor_checks import price_to_book
    cases = [with_book(reserves=-50), with_book(eps=0.5, profit=(10, 0.2)), with_book(eps=20, profit=(10, -8)),
             company(), with_book(equity=1.4)]             # negative book, tiny EPS, signs differ, no equity rows,
                                                           # 1.4 / 0.4 = Rs 3.5: no standard face value
    for rows in cases:
        assert price_to_book(evaluate(history(rows), close=400).values, 400) == (None, None)
    assert price_to_book(evaluate(history(with_book()), close=400).values, None) == (None, None)


def test_share_count_snaps_to_the_face_value():
    from core.factor_checks import price_to_book
    r = evaluate(history(with_book(equity=4.2, reserves=195.8, profit=(10, 8.3), eps=20)), close=400)
    assert price_to_book(r.values, 400) == (0.84, 476.19)    # 4.2 / 0.415 = Rs 10.1, so 0.42 crore shares
