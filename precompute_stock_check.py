"""Build ui_stock_check.json for the web Stock check page.

  .venv/Scripts/python.exe precompute_stock_check.py

One row per company with saved reports and prices: yes/no checks (core/stock_check.py),
three evidence-weighted scores and today's candidate tags. Weights come from the factor
research (factor_research.json): Helped counts double, Did not help counts zero.
"""
from __future__ import annotations

import json
import sys
from collections import Counter, defaultdict
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

import pandas as pd

from core.exit_monitor import IST
from core.factor_checks import CHECKS, evaluate, price_to_book
from core.fundamentals_store import DEFAULT_ROOT, as_of, reader
from core.portfolio import _atomic_write
from core.score_history import record as record_scores
from core.stock_check import Check, price_checks, report_checks

ROOT = Path(__file__).resolve().parent
OUT_NAME = 'ui_stock_check.json'
SCORED_GROUPS = ('strength', 'value', 'trend')
INDUSTRY_MIN = 5
STALE_DAYS = 5          # a price file this many days behind Nifty has stopped updating
RESEARCH_KEY = {**{k: k for k in CHECKS}, 'quality_count': 'quality_count',
                'pe_below_own_median': 'pe', 'pe_cheapest_third_industry': 'pe'}
ALL_KEYS = list(CHECKS) + ['quality_count', 'ttm_sales_grew', 'ttm_profit_grew', 'roe_15', 'low_debt',
                           'net_cash_positive', 'sales_above_industry', 'profit_above_industry', 'funds_buying',
                           'promoter_steady', 'makes_profit', 'pe_below_own_median', 'pe_cheapest_third_industry',
                           'above_short', 'above_long', 'near_high', 'beats_nifty_6m']
NOT_AVAILABLE = ["Trendlyne's own Durability, Valuation and Momentum scores", 'P/BV buy zone (P/B is saved daily from 1 Dec 2026; too little history yet)',
                 'Promoter pledge', 'Insider selling', 'Bullish candlesticks']
JUDGED = ('Helped', 'Mixed', 'Did not help')


def weights(research: dict | None) -> dict[str, tuple[int, str]]:
    """Check key -> (weight, evidence). Helped anywhere: 2. Did not help everywhere it was judged: 0."""
    verdicts: dict[str, list[str]] = defaultdict(list)
    for rep in ((research or {}).get('strategies') or {}).values():
        for key, res in ((rep or {}).get('checks') or {}).items():
            if isinstance(res, dict) and res.get('verdict'):
                verdicts[key].append(res['verdict'])
    out = {}
    for key in ALL_KEYS:
        found = verdicts.get(RESEARCH_KEY.get(key, ''), [])
        judged = [v for v in found if v in JUDGED]
        if 'Helped' in judged:
            out[key] = (2, 'helped')
        elif judged and all(v == 'Did not help' for v in judged):
            out[key] = (0, 'did_not_help')
        elif found:
            out[key] = (1, 'not_proven')
        else:
            out[key] = (1, 'not_researched')
    return out


def score(checks: list[dict], group: str) -> int | None:
    known = [c for c in checks if c['group'] == group and c['outcome'] in ('pass', 'fail') and c['weight'] > 0]
    total = sum(c['weight'] for c in known)
    return round(100 * sum(c['weight'] for c in known if c['outcome'] == 'pass') / total) if total else None


def band(value: int | None) -> str | None:
    if value is None:
        return None
    return 'low' if value < 45 else 'middle' if value <= 55 else 'high'


def _read_csv(path: Path) -> pd.DataFrame | None:
    try:
        return pd.read_csv(path)
    except (OSError, ValueError):
        return None


def candidates(root: Path) -> dict[str, list[str]]:
    tags: dict[str, list[str]] = defaultdict(list)
    mom = _read_csv(root / 'momentum_edge_signals.csv')
    if mom is not None and {'Ticker', 'Signal'} <= set(mom.columns):
        for t, sig in zip(mom['Ticker'].astype(str), mom['Signal'].astype(str)):
            tags[t if t.endswith(('.NS', '.BO')) else t + '.NS'].append(f'Momentum setup: {sig}')
    ranks = _read_csv(root / 'live_rankings.csv')
    if ranks is not None and {'Rank', 'Ticker'} <= set(ranks.columns):
        rs = ranks['RS_Score'] if 'RS_Score' in ranks.columns else pd.Series(1, index=ranks.index)
        for t in ranks.loc[(ranks['Rank'] <= 5) & (rs > 0), 'Ticker'].astype(str):
            tags[t].append('Monthly top 5')
    try:
        for s in json.loads((root / 'ui_ipo.json').read_text(encoding='utf-8')).get('signals') or []:
            sym = (s.get('ticker') or s.get('Ticker')) if isinstance(s, dict) else None
            if sym:
                tags[str(sym)].append('IPO signal')
    except (OSError, ValueError, AttributeError):
        pass
    pead = _read_csv(root / 'pead_data' / 'live_signals.csv')
    if pead is not None:
        col = next((c for c in ('ticker', 'Ticker', 'symbol') if c in pead.columns), None)
        for t in (pead[col].astype(str) if col else []):
            tags[t].append('PEAD signal')
    try:
        for p in json.loads((root / 'ui_portfolio.json').read_text(encoding='utf-8')).get('positions') or []:
            tags[p['symbol']].append('Holding')
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return dict(tags)


def _prices(root: Path, symbol: str) -> pd.DataFrame | None:
    for path in (root / 'data' / 'nse_bse' / f'{symbol}.csv', root / 'data' / 'nse_bse' / f'{quote(symbol, safe=".-^")}.csv',
                 root / 'ipo_data' / f'{symbol}.csv'):
        if path.exists():
            try:
                df = pd.read_csv(path, index_col=0, parse_dates=True)
            except (OSError, ValueError):
                return None
            if 'Close' in df.columns and not df['Close'].dropna().empty:
                return df[['Close']].dropna().sort_index()
    return None


def _companies(history_root: Path, snapshot_id: str) -> tuple[dict[str, str], dict[str, dict]]:
    """Snapshot aliases (symbol -> issuer) and today's facts per symbol."""
    with reader(history_root) as con:
        manifest = json.loads(con.execute('SELECT manifest FROM snapshots WHERE id=?', (snapshot_id,)).fetchone()[0])
        facts = {sym: json.loads(f) for sym, f in con.execute('SELECT symbol, facts FROM companies')}
    return manifest['aliases'], facts


def _facts(facts: dict) -> tuple[str | None, list[str]]:
    for basis in ('consolidated', 'standalone'):
        f = facts.get(basis) or {}
        if f:
            return f.get('company_name'), list(dict.fromkeys(f.get('sector_tags_current') or []))
    return None, []


def _industries(rows: list[dict]) -> None:
    counts = Counter(t for r in rows for t in r['_tags'])
    for r in rows:
        r['industry'] = next((t for t in reversed(r['_tags']) if counts[t] >= INDUSTRY_MIN), None)


def add_industry_checks(rows: list[dict]) -> None:
    _industries(rows)
    by_ind: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        if r['industry']:
            by_ind[r['industry']].append(r)

    def median(ind: str, key: str) -> float | None:
        vals = sorted(x['_metrics'][key] for x in by_ind[ind] if x['_metrics'].get(key) is not None)
        return vals[len(vals) // 2] if len(vals) >= INDUSTRY_MIN else None

    for r in rows:
        ind, m = r['industry'], r['_metrics']
        for key, metric, label in (('sales_above_industry', 'sales_growth', 'Sales growth above its industry'),
                                   ('profit_above_industry', 'profit_growth', 'Profit growth above its industry')):
            med = median(ind, metric) if ind else None
            val = m.get(metric)
            outcome = 'unknown' if med is None or val is None else 'pass' if val > med else 'fail'
            r['_checks'].append(Check(key, 'strength', label, outcome,
                                      None if med is None or val is None else f'{val:+.1f}% vs industry {med:+.1f}%'))
        pes = sorted(x['_metrics']['pe'] for x in by_ind.get(ind, []) if x['_metrics'].get('pe')) if ind else []
        label = 'P/E in the cheapest third of its industry'
        if m.get('loss'):
            r['_checks'].append(Check('pe_cheapest_third_industry', 'value', label, 'fail', 'Loss-making: no P/E'))
        elif len(pes) < INDUSTRY_MIN or not m.get('pe'):
            r['_checks'].append(Check('pe_cheapest_third_industry', 'value', label, 'unknown'))
        else:
            cut = pes[len(pes) // 3]
            r['_checks'].append(Check('pe_cheapest_third_industry', 'value', label,
                                      'pass' if m['pe'] <= cut else 'fail', f"P/E {m['pe']:.1f} vs cheapest-third line {cut:.1f}"))


def _metrics(history, close: float) -> dict:
    v = evaluate(history, close)
    sv, sb, pv, pb = (v.values.get(k) for k in ('sales', 'sales_before', 'profit', 'profit_before'))
    p_b, book = price_to_book(v.values, close)
    return {'sales_growth': (sv / sb - 1) * 100 if sv is not None and sb and sb > 0 else None,
            'profit_growth': (pv / pb - 1) * 100 if pv is not None and pb and pb > 0 else None,
            'pe': v.pe, 'loss': v.loss_making, 'pb': p_b, 'book_value_per_share': book}


def _finish(r: dict, w: dict) -> dict:
    m = r['_metrics']
    checks = [{**asdict(c), 'weight': w.get(c.key, (1, 'not_researched'))[0],
               'evidence': w.get(c.key, (1, 'not_researched'))[1]} for c in r['_checks']]
    scores = {g: score(checks, g) for g in SCORED_GROUPS}
    passed = sum(c['outcome'] == 'pass' for c in checks)
    failed = sum(c['outcome'] == 'fail' for c in checks)
    return {'symbol': r['symbol'], 'name': r['name'], 'industry': r['industry'], 'tags': r['tags'], 'close': r['close'],
            'price_date': r['price_date'], 'prices_stale': r['prices_stale'], 'note': r.get('note'),
            'scores': scores, 'bands': {g: band(s) for g, s in scores.items()},
            'pass_pct': round(100 * passed / (passed + failed)) if passed + failed else None,
            'passed': passed, 'failed': failed, 'pe': None if m['pe'] is None else round(m['pe'], 2),
            'pb': m['pb'], 'book_value_per_share': m['book_value_per_share'], 'checks': checks}


def _bare_row(symbol: str, tags: list[str], prices: pd.DataFrame | None) -> dict:
    """A candidate or holding with no saved company data or prices: listed, never silently dropped."""
    none = {g: None for g in SCORED_GROUPS}
    return {'symbol': symbol, 'name': symbol, 'industry': None, 'tags': tags,
            'close': round(float(prices['Close'].iloc[-1]), 2) if prices is not None else None,
            'price_date': str(prices.index[-1].date()) if prices is not None else None, 'prices_stale': None,
            'note': 'No saved company data or prices yet, so no checks.', 'scores': none, 'bands': dict(none),
            'pass_pct': None, 'passed': 0, 'failed': 0, 'pe': None, 'pb': None, 'book_value_per_share': None,
            'checks': []}


def _stale_trend(checks: list[Check], price_date) -> list[Check]:
    return [Check(c.key, c.group, c.label, 'unknown', f'Prices stopped updating on {price_date}')
            if c.group == 'trend' else c for c in checks]


def build(root: Path, history_root: Path, snapshot_id: str) -> dict:
    root, history_root = Path(root), Path(history_root)
    try:
        research = json.loads((root / 'factor_research.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        research = None
    w = weights(research)
    tags = candidates(root)
    aliases, facts = _companies(history_root, snapshot_id)
    nifty_df = _prices(root, '^NSEI')
    nifty = nifty_df['Close'] if nifty_df is not None else pd.Series(dtype=float)
    today = datetime.now(IST).date()
    nifty_date = nifty.index[-1].date() if len(nifty) else None
    by_issuer: dict[str, list[str]] = defaultdict(list)
    for sym, iss in aliases.items():
        by_issuer[iss].append(sym)
    rows, seen = [], set()
    for symbol in sorted(aliases, key=lambda s: ('%' in s, s)):
        issuer = aliases[symbol]
        if issuer in seen:
            continue
        prices = _prices(root, symbol)
        if prices is None:
            continue
        seen.add(issuer)
        close = float(prices['Close'].iloc[-1])
        history = as_of(symbol, today, mode='estimated', snapshot_id=snapshot_id, root=history_root)

        def price_at(end: str, p=prices) -> float | None:
            s = p['Close'].loc[:pd.Timestamp(end)]
            return float(s.iloc[-1]) if len(s) else None

        name, sector_tags = _facts(facts.get(symbol, {}))
        price_date = prices.index[-1].date()
        stale = nifty_date is not None and (nifty_date - price_date).days > STALE_DAYS
        trend = price_checks(prices, nifty)
        # Tags may be recorded under any of the company's symbols (e.g. X.NS while X.BO sorts first).
        row_tags = list(dict.fromkeys(t for s in sorted(by_issuer[issuer]) for t in tags.get(s, [])))
        rows.append({'symbol': symbol, 'name': name or symbol, 'tags': row_tags, 'close': round(close, 2),
                     'price_date': str(price_date), 'prices_stale': stale,
                     '_tags': sector_tags, '_metrics': _metrics(history, close),
                     '_checks': report_checks(history, close, price_at=price_at) + (_stale_trend(trend, price_date) if stale else trend)})
    add_industry_checks(rows)
    done = [_finish(r, w) for r in rows]
    done += [_bare_row(sym, t, _prices(root, sym)) for sym, t in sorted(tags.items()) if aliases.get(sym) not in seen]
    tagged = sorted((r for r in done if r['tags']), key=lambda r: -(r['scores']['strength'] or -1))
    rest = sorted((r for r in done if not r['tags']), key=lambda r: r['symbol'])
    return {'version': 1, 'generated_at': datetime.now(IST).isoformat(timespec='seconds'), 'snapshot_id': snapshot_id,
            'prices_as_of': str(nifty.index[-1].date()) if len(nifty) else None,
            'research_generated_at': (research or {}).get('generated_at'), 'not_available': NOT_AVAILABLE,
            'rows': tagged + rest}


def main(argv: list[str] | None = None) -> int:
    from research_factors import newest_snapshot
    sid = newest_snapshot(DEFAULT_ROOT)
    if not sid:
        print('precompute_stock_check: no company-history snapshot yet; nothing written')
        return 0
    doc = build(ROOT, DEFAULT_ROOT, sid)
    _atomic_write(ROOT / OUT_NAME, doc)
    print(f"precompute_stock_check: {len(doc['rows'])} companies, "
          f"{sum(bool(r['tags']) for r in doc['rows'])} candidates or holdings")
    try:
        added = record_scores(doc)
    except Exception as exc:  # noqa: BLE001 - the page data is saved; report any record failure in the log
        print(f'precompute_stock_check: !! daily score record not saved: {type(exc).__name__}: {exc}')
        return 1
    print(f"precompute_stock_check: saved scores and P/B for {added} stocks on {doc['prices_as_of']}"
          if added else 'precompute_stock_check: no new daily scores saved (already saved, or not run on the price day)')
    return 0


if __name__ == '__main__':
    sys.exit(main())
