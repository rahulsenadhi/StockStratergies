"""Offline pilot validation and dated-input coverage; no factor scores or network."""
from __future__ import annotations

import argparse
import csv
import json
import pickle
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.fundamentals_quality import compare_value, coverage_for_events, input_readiness, validate_pilot
from core.fundamentals_store import DEFAULT_ROOT, as_of, read_state, reader
from core.fundamentals_writer import create_snapshot
from core.screener_history import PARSER_VERSION, POLICY_VERSION

PILOT_SYMBOLS = ['RELIANCE.NS', 'HDFCBANK.NS', 'SBIN.NS', 'BAJFINANCE.NS', 'ICICIBANK.NS',
                 'INFY.NS', 'TCS.NS', 'ITC.NS', 'HINDUNILVR.NS', 'WIPRO.NS', 'TATASTEEL.NS',
                 'M%26M.NS', '500009.BO', 'MIDWESTLTD.NS', 'OMFREIGHT.NS', 'OMNI.NS',
                 '20MICRONS.NS', 'MANAKCOAT.NS', 'APLAPOLLO.NS', 'TMCV.NS']


def frozen_events(root, manifest):
    events = []
    for name, source in (manifest.get('membership') or {}).get('sources', {}).items():
        if 'trades' not in name and name != 'rebalance_log.csv':
            continue
        if 'sha256' not in source:
            continue
        path = root / 'inputs' / (source['sha256'] + '.csv')
        import hashlib
        if hashlib.sha256(path.read_bytes()).hexdigest() != source['sha256']:
            raise ValueError('Frozen input digest mismatch: ' + name)
        with path.open(encoding='utf-8-sig', newline='') as f:
            for row in csv.DictReader(f):
                if name == 'rebalance_log.csv':
                    for symbol in (row.get('Top5_Stocks') or '').split(','):
                        events.append({'strategy': 'Monthly selection', 'symbol': symbol.strip(), 'date': row.get('Date')})
                else:
                    events.append({'strategy': name.split('_')[0], 'symbol': row.get('Ticker', row.get('ticker', '')),
                                   'date': row.get('Entry_Date', row.get('entry_date', ''))})
    return events


def compare_cached(root, symbols, snapshot_id, mode, repo_root):
    """Read only this repository's trusted pickle cache, never refresh it."""
    report = []
    for symbol in symbols:
        path = repo_root / 'pead_data/yf_cache' / (symbol + '.pkl')
        if not path.exists():
            report.append({'symbol': symbol, 'status': 'incomparable', 'reason': 'No saved Yahoo snapshot'})
            continue
        try:
            with path.open('rb') as stream:
                cached = pickle.load(stream)
            # Existing cache has no historical accounting-basis provenance. Values must
            # not be presented as a validated comparison by assuming consolidation.
            if cached.get('accounting_basis') not in ('consolidated', 'standalone'):
                report.append({'symbol': symbol, 'status': 'incomparable', 'reason': 'Yahoo cache does not establish accounting basis'})
                continue
            history = as_of(symbol, date.max, mode=mode, snapshot_id=snapshot_id,
                            basis=cached['accounting_basis'], root=root)
            statement = cached.get('income_stmt')
            for row in history.rows.to_dict('records'):
                if row['table'] != 'profit_loss' or row['item'] not in ('sales', 'net_profit'):
                    continue
                label = 'Total Revenue' if row['item'] == 'sales' else 'Net Income'
                matching = [c for c in statement.columns if str(c)[:10] == row['period_end']] if statement is not None else []
                other = float(statement.loc[label, matching[0]]) if matching and label in statement.index else None
                # Definitions must also have explicit provenance.
                match = (cached.get('line_item_definitions') or {}).get(label) == row['item']
                report.append({'symbol': symbol, 'period': row['period_end'], 'item': row['item'],
                               **compare_value(row['value'], other, same_basis=match)})
        except Exception as exc:
            report.append({'symbol': symbol, 'status': 'incomparable', 'reason': type(exc).__name__})
    return report


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--data-dir', type=Path, default=DEFAULT_ROOT)
    p.add_argument('--snapshot-id')
    p.add_argument('--mode', required=True, choices=['estimated', 'observed'])
    p.add_argument('--pilot', action='store_true')
    p.add_argument('--symbols', nargs='+', default=PILOT_SYMBOLS)
    args = p.parse_args(argv)
    sid = args.snapshot_id or create_snapshot(args.data_dir, mode=args.mode, generation_id=PARSER_VERSION + ':' + POLICY_VERSION)
    with reader(args.data_dir) as con:
        manifest = json.loads(con.execute('SELECT manifest FROM snapshots WHERE id=?', (sid,)).fetchone()[0])
    report = {'snapshot_id': sid, 'mode': args.mode}
    if args.pilot:
        report['pilot'] = validate_pilot(args.symbols, snapshot_id=sid, mode=args.mode, root=args.data_dir)
    report['coverage'] = coverage_for_events(frozen_events(args.data_dir, manifest), mode=args.mode, snapshot_id=sid, root=args.data_dir)
    report['comparison'] = compare_cached(args.data_dir, args.symbols, sid, args.mode, Path(__file__).resolve().parents[1])
    path = args.data_dir / ('quality-' + sid + '.json')
    path.write_text(json.dumps(report, indent=2), encoding='utf-8')
    print(json.dumps({'report': str(path), 'snapshot_id': sid,
                      'pilot': report.get('pilot'), 'coverage_groups': len(report['coverage']),
                      'comparison_records': len(report['comparison'])}, indent=2))
    return 1 if args.pilot and not report['pilot']['passed'] else 0


if __name__ == '__main__':
    raise SystemExit(main())
