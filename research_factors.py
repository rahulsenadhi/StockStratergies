"""Factor research: did company-report checks help each strategy's past signals?

  .venv/Scripts/python.exe research_factors.py [--snapshot-id ID]   # writes factor_research.json

Every signal the strategy rules produced (core/factor_signals.py) is tagged with fixed
checks from the frozen company-history snapshot as of its date (core/factor_checks.py)
and judged by fixed rules (core/factor_scoring.py). Run by hand; it never touches prices.
"""
from __future__ import annotations

import argparse
import json
import sys
import traceback
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

import pandas as pd

from core import sell_rules as sr
from core.exit_monitor import IST
from core.factor_checks import CHECKS, evaluate
from core.factor_scoring import pe_groups, score_check
from core.factor_signals import Signal
from core.fundamentals_store import DEFAULT_ROOT, as_of_many, reader
from core.portfolio import DEFAULT_SETTINGS, _atomic_write
from core.screener_history import PARSER_VERSION, POLICY_VERSION

ROOT = Path(__file__).resolve().parent
OUT_NAME = 'factor_research.json'
STRATEGIES = ('momentum_edge', 'monthly_rotation', 'ipo_edge')
NAMES = {'momentum_edge': 'Momentum', 'monthly_rotation': 'Monthly', 'ipo_edge': 'IPO'}
CHECK_LABELS = {
    'sales_grew': 'Sales grew', 'profit_grew': 'Profit grew', 'profitable': 'Made a profit',
    'roa_improved': 'Return on assets improved', 'cash_flow_positive': 'Cash from operations positive',
    'cash_above_profit': 'Cash from operations above profit',
    'asset_turnover_improved': 'Sales per rupee of assets improved',
    'borrowing_fell': 'Borrowing fell compared with assets', 'margin_improved': 'Operating margin improved',
    'quality_count': 'Quality count: 6-8 of 8 checks vs 0-3', 'pe': 'Valuation: cheapest third of P/E vs dearest third',
}
LIMITS = [
    'Report dates are estimates (filing deadlines), not the real day each report came out.',
    'Screener shows today\'s numbers, which may include later corrections to old years.',
    'Companies that were delisted are mostly missing, which can make old years look better.',
    'Monthly uses today\'s list of stocks for every past month.',
    'Signals are every buy the rules allowed, not only the trades there was cash for.',
]
PEAD_NOTE = 'Checked separately in research_pead_rules.py (pead_rule_research.json); PEAD buys only quality 6+ of 8'
LUCK_NOTE = ('Eleven checks were tested on each strategy, so one of them can look good by luck. '
             'Trust a check more when it helped in most years for more than one strategy.')
NOT_AVAILABLE = ['Price to book', 'Piotroski current ratio', 'Piotroski long-term debt',
                 'Piotroski gross margin', 'Piotroski share issue', 'Return on equity']


def _costs() -> tuple[float, float]:
    import research_sell_rules as rs
    return sr.cost_pcts(DEFAULT_SETTINGS['charges'], rs.POSITION_RUPEES, rs.SLIPPAGE_PCT)


def default_loaders(root: Path) -> dict:
    from core import factor_signals as fs
    costs = _costs()

    def momentum():
        indicators, regime, cfg = fs.load_momentum_inputs()
        return fs.momentum_signals(indicators, regime, cfg, costs)

    def monthly():
        closes, bench = fs.load_monthly_inputs(root)
        return fs.monthly_signals(closes, bench, costs, top_n=10)

    def ipo():
        ohlcv, promoter, cfg = fs.load_ipo_inputs()
        return fs.ipo_signals(ohlcv, cfg, promoter, costs)

    return {'momentum_edge': momentum, 'monthly_rotation': monthly, 'ipo_edge': ipo}


def actual_keys(strategy: str, root: Path) -> set[tuple[str, str]]:
    """(ticker, ISO date) of what the strategy really held: entry dates, or Monthly's top 5 per month."""
    try:
        if strategy == 'monthly_rotation':
            log = pd.read_csv(root / 'rebalance_log.csv')
            return {(t.strip(), str(row.Date)[:10]) for row in log.itertuples()
                    for t in str(row.Top5_Stocks).split(',') if t.strip()}
        df = pd.read_csv(root / ('momentum_edge_trades.csv' if strategy == 'momentum_edge' else 'ipo_edge_trades.csv'))
        return {(str(r.Ticker), str(r.Entry_Date)[:10]) for r in df.itertuples()}
    except (OSError, ValueError, AttributeError, KeyError):
        return set()


def _key(strategy: str, s: Signal) -> tuple[str, str]:
    day = s.signal_date if strategy == 'monthly_rotation' else s.entry_date
    return s.ticker, day.isoformat()


def tag(signals: list[Signal], snapshot_id: str, history_root: Path) -> list:
    """One CheckResult per signal, reading each company's history once."""
    dates_by_ticker = defaultdict(set)
    for s in signals:
        dates_by_ticker[s.ticker].add(s.signal_date)
    snaps = {t: as_of_many(t, sorted(d), mode='estimated', snapshot_id=snapshot_id, root=history_root)
             for t, d in dates_by_ticker.items()}
    return [evaluate(snaps[s.ticker][s.signal_date], s.close_on_signal) for s in signals]


def _all_checks(signals: list[Signal], results: list) -> dict:
    out = {}
    for name in CHECKS:
        out[name] = score_check([(s, r.outcomes[name]) for s, r in zip(signals, results)])
    out['quality_count'] = score_check([(s, r.outcomes['quality_count']) for s, r in zip(signals, results)],
                                       pass_group='high', fail_group='low')
    groups = pe_groups([(i, s.signal_date.year, r.pe, r.loss_making) for i, (s, r) in enumerate(zip(signals, results))])
    out['pe'] = score_check([(s, groups[i]) for i, s in enumerate(signals)], pass_group='cheap', fail_group='expensive')
    return out


def strategy_report(strategy: str, signals: list[Signal], results: list, actual: set) -> dict:
    by_year = Counter(str(s.signal_date.year) for s in signals)
    taken = [i for i, s in enumerate(signals) if _key(strategy, s) in actual]
    return {
        'signals': {'total': len(signals), 'closed': sum(s.status == 'closed' for s in signals),
                    'open': sum(s.status == 'open' for s in signals), 'by_year': dict(sorted(by_year.items()))},
        'checks': _all_checks(signals, results),
        'actual_trades': _all_checks([signals[i] for i in taken], [results[i] for i in taken]),
        'actual_trades_matched': len(taken),
        'financial_signals': sum(r.financial for r in results),
        'unknown_history': sum(all(v == 'unknown' for v in r.outcomes.values()) for r in results),
    }


def run(root: Path, snapshot_id: str, *, loaders: dict | None = None, history_root: Path | None = None) -> dict:
    root = Path(root)
    history_root = Path(history_root) if history_root else DEFAULT_ROOT
    loaders = loaders or default_loaders(root)
    strategies = {}
    for name in STRATEGIES:
        try:
            signals = loaders[name]()
            results = tag(signals, snapshot_id, history_root)
            strategies[name] = strategy_report(name, signals, results, actual_keys(name, root))
        except Exception as exc:  # one strategy's problem must not stop the others
            strategies[name] = {'error': f'{type(exc).__name__}: {exc}', 'detail': traceback.format_exc(limit=3)}
    doc = {'version': 1, 'generated_at': datetime.now(IST).isoformat(timespec='seconds'), 'snapshot_id': snapshot_id,
           'mode': 'estimated', 'limits': LIMITS, 'luck_note': LUCK_NOTE, 'check_labels': CHECK_LABELS,
           'strategies': strategies, 'pead': PEAD_NOTE, 'not_available': NOT_AVAILABLE}
    _atomic_write(root / OUT_NAME, doc)
    return doc


def newest_snapshot(history_root: Path) -> str | None:
    generation = PARSER_VERSION + ':' + POLICY_VERSION
    with reader(history_root) as con:
        if con is None:
            return None
        for sid, manifest in con.execute('SELECT id, manifest FROM snapshots ORDER BY rowid DESC'):
            m = json.loads(manifest)
            if m.get('mode') == 'estimated' and m.get('generation') == generation:
                return sid
    return None


def _pct(x: float | None, signed: bool = False) -> str:
    return '-' if x is None else (f'{x:+.1f}%' if signed else f'{x * 100:.0f}%')


def summary_lines(doc: dict) -> list[str]:
    lines = []
    for name, rep in doc['strategies'].items():
        if 'error' in rep:
            lines.append(f"{NAMES[name]}: could not be researched ({rep['error']})")
            continue
        lines.append(f"{NAMES[name]}: {rep['signals']['total']} signals, {rep['unknown_history']} with no company history")
        for check, res in rep['checks'].items():
            groups = res['groups']
            passed, failed = ('high', 'low') if check == 'quality_count' else ('cheap', 'expensive') if check == 'pe' else ('pass', 'fail')
            p, f = groups.get(passed, {}), groups.get(failed, {})
            lines.append(f"  {CHECK_LABELS[check]}: {res['verdict_text']} "
                         f"(pass {_pct(p.get('win_rate'))} wins, avg {_pct(p.get('avg_return'), True)}; "
                         f"fail {_pct(f.get('win_rate'))}, avg {_pct(f.get('avg_return'), True)})")
    return lines


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--snapshot-id')
    ap.add_argument('--root', type=Path, default=ROOT, help=argparse.SUPPRESS)
    ap.add_argument('--history-root', type=Path, default=DEFAULT_ROOT, help=argparse.SUPPRESS)
    args = ap.parse_args(argv)
    sid = args.snapshot_id or newest_snapshot(args.history_root)
    if not sid:
        print('No company-history snapshot for the current parser. Run '
              'scripts/check_fundamentals_history.py --mode estimated first.')
        return 1
    doc = run(args.root, sid, history_root=args.history_root)
    print('\n'.join(summary_lines(doc)))
    print(f'\n{LUCK_NOTE}\nSaved {args.root / OUT_NAME}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
