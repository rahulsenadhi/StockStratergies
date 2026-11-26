"""Company-report checks for one signal, from a dated company-history snapshot.

Each check is 'pass', 'fail' or 'unknown'. Unknown means an input is missing, not a
usable number, or its reporting period is not established; it is never guessed.
Thresholds are fixed (see docs/superpowers/specs/2026-11-26-factor-research-design.md).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from core.fundamentals_quality import ESTABLISHED_DURATION
from core.fundamentals_store import HistorySnapshot

CHECKS = ('sales_grew', 'profit_grew', 'profitable', 'roa_improved', 'cash_flow_positive', 'cash_above_profit',
          'asset_turnover_improved', 'borrowing_fell', 'margin_improved')
QUALITY_INPUTS = CHECKS[:8]
FINANCIAL_ITEMS = ('deposits', 'financing_profit')
NOT_FOR_FINANCIALS = ('asset_turnover_improved', 'borrowing_fell', 'margin_improved')


@dataclass
class CheckResult:
    outcomes: dict[str, str]
    pe: float | None
    loss_making: bool | None
    financial: bool
    values: dict[str, float | None] = field(default_factory=dict)


def _usable(row: dict) -> bool:
    value = row.get('value')
    if value is None or (isinstance(value, float) and math.isnan(value)) or row.get('quality') != 'ok':
        return False
    if row.get('period_kind') == 'instant':
        return True
    return row.get('duration_months') == 12 and row.get('duration_evidence') in ESTABLISHED_DURATION


def _year_before(period_end: str) -> str:
    return f'{int(period_end[:4]) - 1}{period_end[4:]}'


def _compare(a: float | None, b: float | None, better: str = 'higher') -> str:
    if a is None or b is None:
        return 'unknown'
    return 'pass' if (a > b if better == 'higher' else a < b) else 'fail'


def _ratio(top: float | None, bottom: float | None) -> float | None:
    return top / bottom if top is not None and bottom is not None and bottom > 0 else None


def _quality(outcomes: dict[str, str]) -> str:
    parts = [outcomes[name] for name in QUALITY_INPUTS]
    if parts.count('unknown') > 2:
        return 'unknown'
    passed = parts.count('pass')
    return 'high' if passed >= 6 else 'middle' if passed >= 4 else 'low'


def _valuation(eps: float | None, close: float | None) -> tuple[float | None, bool | None]:
    if eps is None or close is None:
        return None, None
    return (close / eps, False) if eps > 0 else (None, True)


def evaluate(history: HistorySnapshot, close: float | None) -> CheckResult:
    rows = history.rows.to_dict('records') if not history.rows.empty else []
    financial = any(r.get('item') in FINANCIAL_ITEMS for r in rows)
    annual_ends = [r['period_end'] for r in rows if r['table'] == 'profit_loss' and r.get('period_kind') == 'annual']
    if not annual_ends:
        return CheckResult({name: 'unknown' for name in CHECKS + ('quality_count',)}, None, None, financial)
    by_key = {(r['table'], r['item'], r['period_end']): r for r in rows}
    latest = max(annual_ends)
    before = _year_before(latest)

    def val(table: str, item: str, end: str) -> float | None:
        row = by_key.get((table, item, end))
        return float(row['value']) if row is not None and _usable(row) else None

    sales_item = 'revenue' if financial else 'sales'
    v = {'sales': val('profit_loss', sales_item, latest), 'sales_before': val('profit_loss', sales_item, before),
         'profit': val('profit_loss', 'net_profit', latest), 'profit_before': val('profit_loss', 'net_profit', before),
         'assets': val('balance_sheet', 'total_assets', latest), 'assets_before': val('balance_sheet', 'total_assets', before),
         'cash': val('cash_flow', 'cash_from_operating_activity', latest),
         'borrowings': val('balance_sheet', 'borrowings', latest),
         'borrowings_before': val('balance_sheet', 'borrowings', before),
         'margin': val('profit_loss', 'opm', latest), 'margin_before': val('profit_loss', 'opm', before),
         'eps': val('profit_loss', 'eps_in_rs', latest)}
    outcomes = {
        'sales_grew': _compare(v['sales'], v['sales_before']),
        'profit_grew': _compare(v['profit'], v['profit_before']),
        'profitable': _compare(v['profit'], 0.0 if v['profit'] is not None else None),
        'roa_improved': _compare(_ratio(v['profit'], v['assets']), _ratio(v['profit_before'], v['assets_before'])),
        'cash_flow_positive': _compare(v['cash'], 0.0 if v['cash'] is not None else None),
        'cash_above_profit': _compare(v['cash'], v['profit']),
        'asset_turnover_improved': _compare(_ratio(v['sales'], v['assets']), _ratio(v['sales_before'], v['assets_before'])),
        'borrowing_fell': _compare(_ratio(v['borrowings'], v['assets']),
                                   _ratio(v['borrowings_before'], v['assets_before']), better='lower'),
        'margin_improved': _compare(v['margin'], v['margin_before']),
    }
    if financial:  # these mean something else for banks and lenders
        outcomes.update({name: 'unknown' for name in NOT_FOR_FINANCIALS})
    # Spec: a bank's count would mix checks that mean different things, so it stays unknown.
    outcomes['quality_count'] = 'unknown' if financial else _quality(outcomes)
    pe, loss = _valuation(v['eps'], close)
    return CheckResult(outcomes, pe, loss, financial, v)
