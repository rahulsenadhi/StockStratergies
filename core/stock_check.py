"""Yes/no checks for the Stock check page, from saved company reports and prices.

Each check is 'pass', 'fail' or 'unknown' with the number behind it in plain words.
Unknown is never counted as pass or fail. Thresholds follow
docs/superpowers/specs/2026-11-26-stock-check-design.md.
"""
from __future__ import annotations

import math
import statistics
from dataclasses import dataclass
from typing import Callable

import pandas as pd

from core.factor_checks import CHECKS, FINANCIAL_ITEMS, evaluate
from core.fundamentals_store import HistorySnapshot

RESEARCH_LABELS = {
    'sales_grew': 'Sales grew last year', 'profit_grew': 'Profit grew last year', 'profitable': 'Made a profit last year',
    'roa_improved': 'Return on assets improved', 'cash_flow_positive': 'Cash from operations positive',
    'cash_above_profit': 'Cash from operations above profit', 'asset_turnover_improved': 'Sales per rupee of assets improved',
    'borrowing_fell': 'Borrowing fell compared with assets', 'margin_improved': 'Operating margin improved',
}


@dataclass
class Check:
    key: str
    group: str
    label: str
    outcome: str
    value: str | None = None


def _ok(r: dict) -> bool:
    v = r.get('value')
    return v is not None and not (isinstance(v, float) and math.isnan(v)) and r.get('quality') == 'ok'


def _series(rows: list[dict], table: str, *items: str) -> list[dict]:
    """Usable rows of the first item that has any, oldest first."""
    for item in items:
        found = sorted((r for r in rows if r['table'] == table and r['item'] == item and _ok(r)),
                       key=lambda r: r['period_end'])
        if found:
            return found
    return []


def _months_apart(a: str, b: str) -> int:
    return (int(b[:4]) - int(a[:4])) * 12 + int(b[5:7]) - int(a[5:7])


def _yes(cond: bool | None) -> str:
    return 'unknown' if cond is None else 'pass' if cond else 'fail'


def _ttm(rows: list[dict], items: tuple[str, ...]) -> tuple[str, str | None]:
    q = _series(rows, 'quarters', *items)[-8:]
    if len(q) < 8 or any(_months_apart(a['period_end'], b['period_end']) != 3 for a, b in zip(q, q[1:])):
        return 'unknown', None
    before, last = sum(float(r['value']) for r in q[:4]), sum(float(r['value']) for r in q[4:])
    return _yes(last > before), f'last 4 quarters {last:,.0f} vs {before:,.0f} before (Rs crore)'


def _latest(rows: list[dict], table: str, *items: str) -> dict | None:
    s = _series(rows, table, *items)
    return s[-1] if s else None


def _strength(rows: list[dict], history: HistorySnapshot, close: float | None, financial: bool) -> list[Check]:
    research = evaluate(history, close)
    out = [Check(k, 'strength', RESEARCH_LABELS[k], research.outcomes[k]) for k in CHECKS]
    q = research.outcomes['quality_count']
    out.append(Check('quality_count', 'strength', 'Quality count: 6 or more of 8 report checks pass',
                     {'high': 'pass', 'low': 'fail'}.get(q, 'unknown'), None if q == 'unknown' else q))
    sales_items = ('revenue', 'sales') if financial else ('sales', 'revenue')
    out.append(Check('ttm_sales_grew', 'strength', 'Sales grew over the last 8 quarters', *_ttm(rows, sales_items)))
    out.append(Check('ttm_profit_grew', 'strength', 'Profit grew over the last 8 quarters', *_ttm(rows, ('net_profit',))))
    roe = _latest(rows, 'ratios', 'roe')
    out.append(Check('roe_15', 'strength', 'Return on equity 15% or more',
                     _yes(None if roe is None else float(roe['value']) >= 15),
                     None if roe is None else f"ROE {float(roe['value']):.1f}%"))
    out.append(_low_debt(rows, financial))
    cash = _latest(rows, 'cash_flow', 'net_cash_flow')
    out.append(Check('net_cash_positive', 'strength', 'Net cash flow positive last year',
                     _yes(None if cash is None else float(cash['value']) > 0),
                     None if cash is None else f"{float(cash['value']):,.0f} Rs crore"))
    return out


def _low_debt(rows: list[dict], financial: bool) -> Check:
    label = 'Low debt: borrowing at most half of equity'
    if financial:
        return Check('low_debt', 'strength', label, 'unknown', 'Not used for banks and lenders')
    debt = {r['period_end']: float(r['value']) for r in _series(rows, 'balance_sheet', 'borrowings', 'borrowing')}
    cap = {r['period_end']: float(r['value']) for r in _series(rows, 'balance_sheet', 'equity_capital')}
    res = {r['period_end']: float(r['value']) for r in _series(rows, 'balance_sheet', 'reserves')}
    common = sorted(set(debt) & set(cap) & set(res))
    if not common:
        return Check('low_debt', 'strength', label, 'unknown')
    end = common[-1]
    equity = cap[end] + res[end]
    return Check('low_debt', 'strength', label, _yes(equity > 0 and debt[end] <= 0.5 * equity),
                 f'borrowing {debt[end]:,.0f} vs equity {equity:,.0f} Rs crore')


def _ownership(rows: list[dict]) -> list[Check]:
    def by_end(item: str) -> dict[str, float]:
        return {r['period_end']: float(r['value']) for r in _series(rows, 'shareholding_quarterly', item)}
    fii, dii, prom = by_end('fiis'), by_end('diis'), by_end('promoters')
    ends = sorted(set(fii) & set(dii))[-2:]
    funds = None if len(ends) < 2 else (fii[ends[1]] + dii[ends[1]] > fii[ends[0]] + dii[ends[0]])
    funds_val = None if len(ends) < 2 else f'{fii[ends[0]] + dii[ends[0]]:.1f}% to {fii[ends[1]] + dii[ends[1]]:.1f}%'
    p_ends = sorted(prom)[-2:]
    steady = None if len(p_ends) < 2 else prom[p_ends[1]] >= prom[p_ends[0]] - 0.5
    p_val = None if len(p_ends) < 2 else f'{prom[p_ends[0]]:.1f}% to {prom[p_ends[1]]:.1f}%'
    return [Check('funds_buying', 'ownership', 'Foreign and domestic funds raised their stake', _yes(funds), funds_val),
            Check('promoter_steady', 'ownership', 'Promoter stake steady or rising', _yes(steady), p_val)]


def _value(rows: list[dict], close: float | None, price_at: Callable[[str], float | None]) -> list[Check]:
    profit = _latest(rows, 'profit_loss', 'net_profit')
    out = [Check('makes_profit', 'value', 'Makes a profit', _yes(None if profit is None else float(profit['value']) > 0))]
    eps = _series(rows, 'profit_loss', 'eps_in_rs')
    label = 'P/E below its own usual level (5-year median)'
    if not eps or close is None:
        return out + [Check('pe_below_own_median', 'value', label, 'unknown')]
    now = float(eps[-1]['value'])
    if now <= 0:
        return out + [Check('pe_below_own_median', 'value', label, 'fail', 'Loss-making: no P/E')]
    past = []
    for r in eps[-6:-1]:
        px, e = price_at(r['period_end']), float(r['value'])
        if px is not None and e > 0:
            past.append(px / e)
    if len(past) < 3:
        return out + [Check('pe_below_own_median', 'value', label, 'unknown', f'P/E {close / now:.1f}')]
    usual = statistics.median(past)
    return out + [Check('pe_below_own_median', 'value', label, _yes(close / now < usual),
                        f'P/E {close / now:.1f} vs usual {usual:.1f}')]


def report_checks(history: HistorySnapshot, close: float | None, *,
                  price_at: Callable[[str], float | None]) -> list[Check]:
    rows = history.rows.to_dict('records') if not history.rows.empty else []
    financial = any(r.get('item') in FINANCIAL_ITEMS for r in rows)
    return _strength(rows, history, close, financial) + _ownership(rows) + _value(rows, close, price_at)


def price_checks(prices: pd.DataFrame, nifty: pd.Series) -> list[Check]:
    c = prices['Close'].dropna()
    n = len(c)
    last = float(c.iloc[-1]) if n else None

    def above(*windows: int) -> bool | None:
        if n < max(windows):
            return None
        return all(last > float(c.iloc[-w:].mean()) for w in windows)

    high = None if n < 126 else last >= 0.9 * float(c.iloc[-252:].max())
    beats = None
    if n >= 127:
        bench = nifty.reindex(c.index).ffill()
        start, end = bench.iloc[-127], bench.iloc[-1]
        if pd.notna(start) and pd.notna(end) and start > 0:
            beats = (last / float(c.iloc[-127]) - 1) > (end / start - 1)
    return [Check('above_short', 'trend', 'Price above its 20- and 50-day averages', _yes(above(20, 50))),
            Check('above_long', 'trend', 'Price above its 100- and 200-day averages', _yes(above(100, 200))),
            Check('near_high', 'trend', 'Within 10% of its 52-week high', _yes(high)),
            Check('beats_nifty_6m', 'trend', 'Beat Nifty over the last 6 months', _yes(beats))]
