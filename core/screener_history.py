"""Strict public-company table extraction. No HTTP, scores or trading decisions."""
from __future__ import annotations

import calendar
import hashlib
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from urllib.parse import unquote

from lxml import html as lhtml

PARSER_VERSION = '5'
POLICY_VERSION = '1'
TABLES = {'quarters': 'quarters', 'profit-loss': 'profit_loss', 'balance-sheet': 'balance_sheet',
          'cash-flow': 'cash_flow', 'ratios': 'ratios', 'shareholding': 'shareholding'}
MONEY_ITEMS = {'sales', 'revenue', 'expenses', 'operating_profit', 'other_income', 'interest',
               'depreciation', 'profit_before_tax', 'net_profit', 'equity_capital', 'reserves',
               'borrowings', 'other_liabilities', 'total_liabilities', 'fixed_assets', 'cwip',
               'investments', 'other_assets', 'total_assets', 'cash_from_operating_activity',
               'cash_from_investing_activity', 'cash_from_financing_activity', 'net_cash_flow',
               'deposits', 'financing_profit'}


class ParseError(ValueError):
    pass


@dataclass
class ParsedCompanyPage:
    symbol: str
    basis: str
    exchange_ids: dict[str, str]
    rows: list[dict]
    coverage: dict[str, str]
    facts: dict
    annual_period_count: int
    source_url: str
    fetched_at: datetime
    raw_html: str
    digest: str
    parser_version: str = PARSER_VERSION
    policy_version: str = POLICY_VERSION


def estimated_available_from(table: str, period_end: date, *, filing_class: str, evidence: str) -> date:
    lag = 123
    if evidence in ('explicit_source', 'consecutive_columns'):  # period length is established
        if filing_class == 'shareholding':
            lag = 30
        elif filing_class == 'quarterly' and period_end.month != 3:
            lag = 60
    result = period_end + timedelta(days=lag)
    if filing_class == 'shareholding' and period_end == date(2020, 3, 31):
        result = max(result, date(2020, 5, 16))
    elif filing_class in ('annual', 'quarterly', 'half_year'):
        if period_end == date(2020, 3, 31):
            result = max(result, date(2020, 8, 1))
        if period_end == date(2020, 6, 30):
            result = max(result, date(2020, 9, 16))
    return result


def text(node) -> str:
    return ' '.join(node.text_content().replace('\xa0', ' ').split())


def item_key(label: str) -> str:
    return re.sub(r'[^a-z0-9]+', '_', label.lower().rstrip(' +')).strip('_')


def number(raw: str) -> float | None:
    raw = raw.strip().replace(',', '').replace('%', '').replace('−', '-')
    if raw in ('', '-', '—', '–'):
        return None
    if raw.startswith('(') and raw.endswith(')'):
        raw = '-' + raw[1:-1]
    if not re.fullmatch(r'[+-]?(?:\d+(?:\.\d*)?|\.\d+)', raw):
        raise ParseError(f'Unreadable number: {raw[:50]}')
    return float(raw)


def _unit(item: str, label: str, table: str, cells: list[str]) -> str:
    if 'shareholder' in item:
        return 'count'
    if table.startswith('shareholding'):
        return 'percent'
    if '%' in label or 'growth' in item or any('%' in c for c in cells):
        return 'percent'
    if item.startswith('eps'):
        return 'INR_per_share'
    if 'days' in item or item == 'cash_conversion_cycle':
        return 'days'
    if item in MONEY_ITEMS:
        return 'INR_crore'
    return 'unknown'


def _period(header) -> tuple[str, str] | None:
    label = text(header)
    if label == 'TTM':
        return None
    match = re.fullmatch(r'([A-Za-z]{3}) (\d{4})(?: \([SC]\))?(?: \d{1,2}m)?', label)
    if not match:
        raise ParseError(f'Unknown period header: {label}')
    try:
        month = list(calendar.month_abbr).index(match[1].title())
        year = int(match[2])
        end = date(year, month, calendar.monthrange(year, month)[1])
    except (ValueError, IndexError) as exc:
        raise ParseError(f'Unknown period: {label}') from exc
    key = header.get('data-date-key')
    if key and key != end.isoformat():
        # An exact source date inside the labelled month wins (e.g. shareholding dated 2026-11-05).
        try:
            exact = date.fromisoformat(key)
        except ValueError as exc:
            raise ParseError('Contradictory period date') from exc
        if (exact.year, exact.month) != (year, month):
            raise ParseError('Contradictory period date')
        end = exact
    return end.isoformat(), label


def parse_company_page(html: str, symbol: str, source_url: str, fetched_at: datetime) -> ParsedCompanyPage:
    if fetched_at.tzinfo is None:
        raise ParseError('Collection time must include its timezone')
    try:
        doc = lhtml.fromstring(html)
    except (ValueError, lhtml.etree.ParserError) as exc:
        raise ParseError('Could not read company page') from exc
    ids = {}
    for anchor in doc.xpath('//a'):
        match = re.fullmatch(r'(NSE|BSE):\s*(\S+)', text(anchor))
        if match:
            if match[1] in ids and ids[match[1]] != match[2]:
                raise ParseError('Conflicting company identity')
            ids[match[1]] = unquote(match[2])
    expected = unquote(symbol.rsplit('.', 1)[0])
    exchange = 'BSE' if symbol.endswith('.BO') else 'NSE'
    if ids.get(exchange) != expected:
        raise ParseError(f'Company identity does not match {symbol}')
    rows, coverage, bases = [], {}, set()
    for section_id, name in TABLES.items():
        sections = doc.xpath(f'//section[@id="{section_id}"]')
        if not sections:
            for key in ([name + '_quarterly', name + '_yearly'] if name == 'shareholding' else [name]):
                coverage[key] = 'missing'
            continue
        section = sections[0]
        if name != 'shareholding':
            # The "(S): Standalone figures, shown where ..." note explains column marks; it is not a caption.
            captions = [text(c) for c in section.xpath('.//p[contains(@class,"sub")]')]
            captions = [c for c in captions if c and not c.startswith('(S)')]
            caption = captions[0].split(' /')[0] if captions else ''
            found = re.search(r'\b(Consolidated|Standalone)\b', caption)
            if found:
                bases.add(found[1].lower())
            elif not caption or caption.startswith('Figures in Rs.'):
                # Companies with one basis get no basis word; the page view says which one this is.
                bases.add('consolidated' if 'is_consolidated=1' in html else 'standalone')
            else:
                raise ParseError(f'Missing accounting basis in {name}')
            if name != 'ratios' and 'Rs. Crores' not in caption:
                raise ParseError(f'Unknown table currency/unit in {name}')
        tables = section.xpath('.//table[contains(concat(" ",normalize-space(@class)," ")," data-table ")]')
        for idx, table in enumerate(tables):
            table_name = name
            if name == 'shareholding':
                ancestors = table.xpath('ancestor::*[@id]')
                context = ' '.join(n.get('id', '') for n in ancestors)
                if 'yearly' in context:
                    suffix = 'yearly'
                elif 'quarterly' in context:
                    suffix = 'quarterly'
                else:
                    raise ParseError('Shareholding frequency is not labelled')
                table_name += '_' + suffix
            elif idx:
                raise ParseError(f'Duplicate table {name}')
            headers = table.xpath('.//thead/tr/th')
            if len(headers) < 2:
                coverage[table_name] = 'empty'
                continue
            periods = [_period(h) for h in headers[1:]]
            ends = [p[0] for p in periods if p]
            if ends != sorted(set(ends)):
                raise ParseError(f'Duplicate or unordered periods in {table_name}')
            coverage[table_name] = 'present'
            seen = set()
            for tr in table.xpath('./tbody/tr'):
                cells = tr.xpath('./td')
                if not cells:
                    continue
                label = text(cells[0])
                if label in ('Raw PDF', 'Result PDF'):
                    continue
                if len(cells) != len(headers):
                    raise ParseError(f'Shifted columns in {table_name}: {label}')
                item = item_key(label)
                if item in seen:
                    raise ParseError(f'Duplicate item {table_name}/{item}')
                seen.add(item)
                values = [text(c) for c in cells[1:]]
                unit = _unit(item, label, table_name, values)
                for i, period in enumerate(periods):
                    if period is None:
                        continue
                    end, source_label = period
                    kind = 'quarterly' if name == 'quarters' else 'annual'
                    duration, evidence = (3 if name == 'quarters' else 12), 'inferred_cadence'
                    if name == 'balance_sheet' or name == 'shareholding':
                        kind, duration, evidence = 'instant', 0, 'explicit_source'
                    elif i > 0 and periods[i - 1]:
                        prev = date.fromisoformat(periods[i - 1][0])
                        cur = date.fromisoformat(end)
                        months = (cur.year - prev.year) * 12 + cur.month - prev.month
                        if months != duration:
                            kind, duration, evidence = 'unknown', None, 'unknown'
                        else:  # columns are contiguous, so the gap is the reporting period
                            evidence = 'consecutive_columns'
                    duration_label = re.search(r'\b(\d{1,2})m\b', source_label)
                    explicit = headers[i + 1].get('data-duration-months') or (duration_label[1] if duration_label else None)
                    if explicit:
                        duration, evidence = int(explicit), 'explicit_source'
                        kind = {3: 'quarterly', 6: 'half_year', 12: 'annual'}.get(duration, 'unknown')
                    filing = 'shareholding' if name == 'shareholding' else kind
                    if kind == 'instant':
                        filing = 'unknown' if name != 'shareholding' else filing
                    available = estimated_available_from(table_name, date.fromisoformat(end),
                                                         filing_class=filing, evidence=evidence)
                    row_basis = ('standalone' if '(S)' in source_label else 'consolidated' if '(C)' in source_label
                                 else next(iter(bases)) if bases else 'standalone')
                    rows.append(dict(table=table_name, item=item, label=label, value=number(values[i]), basis=row_basis,
                                     unit=unit, period_end=end, period_label=source_label, period_kind=kind,
                                     duration_months=duration, duration_evidence=evidence,
                                     available_from=available.isoformat(), quality='ok' if unit != 'unknown' else 'unsupported_unit'))
        if name == 'shareholding':
            for suffix in ('quarterly', 'yearly'):
                coverage.setdefault(name + '_' + suffix, 'missing')
        else:
            coverage.setdefault(name, 'missing')
    if len(bases) != 1 or not any(r['table'] == 'profit_loss' for r in rows):
        raise ParseError('Missing financial reports or contradictory accounting basis')
    for end in {r['period_end'] for r in rows if r['table'] == 'balance_sheet'}:
        totals = {r['item']: r['value'] for r in rows if r['table'] == 'balance_sheet' and r['period_end'] == end}
        a, b = totals.get('total_assets'), totals.get('total_liabilities')
        if a is not None and b is not None and abs(a - b) > max(1, .001 * max(abs(a), abs(b))):
            raise ParseError(f'Unbalanced balance sheet: {end}')
    tags = [text(a) for a in doc.xpath('//section[@id="peers"]//a[contains(@href,"/market/")]')]
    facts = {'exchange_ids': ids, 'sector_tags_current': tags,
             'company_name': text(doc.xpath('//h1')[0]) if doc.xpath('//h1') else '',
             'facts_are_current': True}
    return ParsedCompanyPage(symbol, next(iter(bases)), ids, rows, coverage, facts,
                             len({r['period_end'] for r in rows if r['table'] == 'profit_loss' and r['period_kind'] == 'annual' and r['basis'] == next(iter(bases))}),
                             source_url, fetched_at, html, hashlib.sha256(html.encode()).hexdigest())
