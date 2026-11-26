"""Input availability and source validation, deliberately not factor scoring."""
from __future__ import annotations

import gzip
import hashlib
import json
import math
import re
from collections import defaultdict
from dataclasses import asdict, dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path

import pandas as pd
from lxml import html

from core.fundamentals_store import HistorySnapshot, as_of, reader, decode
from core.fundamentals_writer import write_state
from core.screener_history import PARSER_VERSION, POLICY_VERSION

# (table, exact item, number of years). No accounting proxies are silently inserted.
REQUIREMENTS = {
    'sales_growth': [('profit_loss', 'sales', 2)],
    'profit_growth': [('profit_loss', 'net_profit', 2)],
    'return_on_equity': [('profit_loss', 'net_profit', 1), ('balance_sheet', 'equity_owners', 2)],
    'debt_summary': [('balance_sheet', 'borrowings', 1)],
    'price_book': [('balance_sheet', 'book_value_per_share', 1), ('price', 'compatible_historical_price', 1)],
    'piotroski_roa': [('profit_loss', 'net_profit', 1), ('balance_sheet', 'total_assets', 1)],
    'piotroski_cash_positive': [('cash_flow', 'cash_from_operating_activity', 1)],
    'piotroski_roa_change': [('profit_loss', 'net_profit', 2), ('balance_sheet', 'total_assets', 2)],
    'piotroski_cash_vs_profit': [('cash_flow', 'cash_from_operating_activity', 1), ('profit_loss', 'net_profit', 1)],
    'piotroski_leverage': [('balance_sheet', 'long_term_debt', 2), ('balance_sheet', 'total_assets', 2)],
    'piotroski_liquidity': [('balance_sheet', 'current_assets', 2), ('balance_sheet', 'current_liabilities', 2)],
    'piotroski_no_issuance': [('balance_sheet', 'shares_outstanding', 2)],
    'piotroski_gross_margin': [('profit_loss', 'gross_profit', 2), ('profit_loss', 'sales', 2)],
    'piotroski_asset_turnover': [('profit_loss', 'sales', 2), ('balance_sheet', 'total_assets', 2)],
}


# Duration stated by the source, or proven by the gap to the previous contiguous column.
# 'inferred_cadence' (a table's first column) stays ambiguous.
ESTABLISHED_DURATION = ('explicit_source', 'consecutive_columns')


@dataclass
class InputReadiness:
    group: str
    status: str
    reasons: list[str]
    observation_ids: list[int]


def input_readiness(history: HistorySnapshot) -> list[InputReadiness]:
    rows = history.rows.to_dict('records')
    results = []
    for group, requirements in REQUIREMENTS.items():
        selected, missing = [], []
        periods = []
        for table, item, count in requirements:
            candidates = sorted([r for r in rows if r['table'] == table and r['item'] == item],
                                key=lambda r: r['period_end'], reverse=True)[:count]
            valid = [r for r in candidates if r['value'] is not None and not pd.isna(r['value'])]
            if len(valid) != count:
                missing.append(f'{item}: need {count} usable period(s)')
            selected.extend(valid)
            periods.append([r['period_end'] for r in valid])
        ids = sorted({int(r['id']) for r in selected})
        if missing:
            results.append(InputReadiness(group, 'missing', missing, ids))
            continue
        incompatible, ambiguous = [], []
        if len({r['basis'] for r in selected}) > 1:
            incompatible.append('Accounting bases differ across inputs or years')
        if len({p[0] for p in periods if p}) > 1:
            incompatible.append('Latest input periods do not align')
        for dates in periods:
            if len(dates) == 2:
                a, b = map(date.fromisoformat, dates)
                if a.year != b.year + 1 or (a.month, a.day) != (b.month, b.day):
                    incompatible.append('Comparison periods are not consecutive comparable years')
        for r in selected:
            if r['quality'] != 'ok':
                ambiguous.append('Input unit or definition is unsupported')
            if r['period_kind'] != 'instant' and r['duration_months'] != 12:
                incompatible.append('Reporting duration is not a full year')
            elif r['duration_evidence'] not in ESTABLISHED_DURATION:
                ambiguous.append('Reporting duration is inferred, not established by the source')
        if any(r['item'] in ('deposits', 'financing_profit') for r in rows):
            ambiguous.append('Financial-company reporting needs a separate definition check')
        status = 'incompatible' if incompatible else 'ambiguous' if ambiguous else 'ready'
        results.append(InputReadiness(group, status, sorted(set(incompatible + ambiguous)), ids))
    return results


def coverage_for_events(events: list[dict], *, mode: str, snapshot_id: str, root: Path) -> list[dict]:
    counts, cache = {}, {}
    for event in events:
        try:
            day = date.fromisoformat(event['date'])
            year = str(day.year)
        except (ValueError, TypeError, KeyError):
            day, year = None, 'unknown'
        key = (event.get('symbol'), day)
        if day and key not in cache:
            cache[key] = input_readiness(as_of(event.get('symbol', ''), day, mode=mode, snapshot_id=snapshot_id, root=root))
        checks = cache[key] if day else [InputReadiness(g, 'ambiguous', ['Missing or malformed event date'], []) for g in REQUIREMENTS]
        for check in checks:
            k = (event['strategy'], year, check.group)
            c = counts.setdefault(k, dict(strategy=k[0], year=year, group=k[2], total=0, ready=0, missing=0, ambiguous=0, incompatible=0, reasons={}))
            c['total'] += 1
            c[check.status] += 1
            for reason in check.reasons:
                c['reasons'][reason] = c['reasons'].get(reason, 0) + 1
    return [counts[k] for k in sorted(counts)]


def compare_value(crore, rupees, *, same_basis: bool):
    if not same_basis or crore is None or rupees is None or not math.isfinite(crore) or not math.isfinite(rupees):
        return {'status': 'incomparable'}
    absolute = abs(crore * 10_000_000 - rupees)
    pct = absolute / abs(rupees) * 100 if rupees else None
    return {'status': 'compared', 'absolute_difference_rupees': absolute, 'difference_pct': pct,
            'over_5_percent': pct > 5 if pct is not None else absolute > 0}


def _archive_cells(raw: str) -> dict:
    """Independent source-cell inventory: Decimal comparison, no parser/date inference."""
    doc, cells = html.fromstring(raw), {}
    section_names = {'profit-loss': 'profit_loss', 'balance-sheet': 'balance_sheet', 'cash-flow': 'cash_flow',
                     'quarters': 'quarters', 'ratios': 'ratios', 'shareholding': 'shareholding'}
    for section_id, name in section_names.items():
        for table in doc.xpath(f'//section[@id="{section_id}"]//table[contains(@class,"data-table")]'):
            table_name = name
            if name == 'shareholding':
                ancestors = ' '.join(n.get('id', '') for n in table.xpath('ancestor::*[@id]'))
                table_name += '_yearly' if 'yearly' in ancestors else '_quarterly'
            headers = [' '.join(h.text_content().split()) for h in table.xpath('.//thead/tr/th')][1:]
            for tr in table.xpath('./tbody/tr'):
                tds = tr.xpath('./td')
                if not tds:
                    continue
                label = ' '.join(tds[0].text_content().split())
                for header, td in zip(headers, tds[1:]):
                    s = ' '.join(td.text_content().split()).replace(',', '').replace('%', '').replace('−', '-')
                    if s in ('', '-', '—', '–'):
                        value = None
                    else:
                        if s.startswith('(') and s.endswith(')'):
                            s = '-' + s[1:-1]
                        try:
                            value = Decimal(s)
                        except Exception:
                            continue  # PDF/text rows are not numeric observations.
                    cells[(table_name, label, header)] = value
    return cells


def period_matches_label(period_end: str, label: str) -> bool:
    """True when the saved period end falls in the month and year the source column shows."""
    match = re.match(r'([A-Za-z]{3}) (\d{4})', label or '')
    if not match:
        return False
    end = date.fromisoformat(period_end)
    return (end.strftime('%b').lower(), end.year) == (match[1].lower(), int(match[2]))


def validate_pilot(symbols: list[str], *, snapshot_id: str, mode: str, root: Path) -> dict:
    errors, cells_checked, issuer_ids, digests = [], 0, set(), set()
    if len(set(symbols)) < 20:
        errors.append('Pilot needs 20 distinct companies')
    with reader(root) as con:
        meta = con.execute('SELECT manifest FROM snapshots WHERE id=?', (snapshot_id,)).fetchone() if con else None
        if not meta:
            raise ValueError('Unknown pilot snapshot')
        manifest = json.loads(meta[0])
        if manifest['mode'] != mode or manifest['generation'] != PARSER_VERSION + ':' + POLICY_VERSION:
            raise ValueError('Pilot snapshot mode or parser/policy version differs')
        records = [decode(r) for r in con.execute('SELECT o.* FROM observations o JOIN snapshot_rows s ON o.id=s.observation WHERE s.snapshot=?', (snapshot_id,))]
    inventory = {}
    for symbol in symbols:
        issuer = manifest['aliases'].get(symbol)
        rows = [r for r in records if r['issuer'] == issuer]
        if not rows:
            errors.append(symbol + ': no validated observations')
            continue
        issuer_ids.add(issuer)
        if not any(r['table'] == 'profit_loss' for r in rows):
            errors.append(symbol + ': missing profit/loss table')
        if not any(r['table'] == 'profit_loss' and r['item'] == 'net_profit' and r['quality'] == 'ok' for r in rows):
            errors.append(symbol + ': no usable net profit')
        if any(not period_matches_label(r['period_end'], r['period_label']) for r in rows):
            errors.append(symbol + ': period end outside its labelled month')
        for row in rows:
            digest = row['digest']
            digests.add(digest)
            if digest not in inventory:
                try:
                    raw = gzip.decompress((root / 'raw' / (digest + '.html.gz')).read_bytes())
                    if hashlib.sha256(raw).hexdigest() != digest:
                        raise ValueError('Digest mismatch')
                    inventory[digest] = _archive_cells(raw.decode())
                except Exception as exc:
                    errors.append(f'{symbol}: archive failed: {exc}')
                    inventory[digest] = {}
            key = (row['table'], row['label'], row['period_label'])
            source = inventory[digest].get(key, 'absent')
            value = Decimal(str(row['value'])) if row['value'] is not None else None
            if source == 'absent' or source != value:
                errors.append(f'{symbol}: source mismatch {key}')
            cells_checked += 1
    if len(issuer_ids) < 20:
        errors.append('Pilot has fewer than 20 verified issuer identities')
    report = {'passed': not errors, 'parser': PARSER_VERSION, 'policy': POLICY_VERSION,
              'snapshot_id': snapshot_id, 'symbols': symbols, 'digests': sorted(digests),
              'cells_checked': cells_checked, 'errors': sorted(set(errors))}
    write_state('pilot_report', report, root=root)
    # A failed re-run withdraws an earlier pass, so unattended downloads stop until it passes again.
    write_state('pilot_validated', report if report['passed'] else None, root=root)
    return report
