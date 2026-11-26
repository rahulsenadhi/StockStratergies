from dataclasses import replace
from datetime import date

import pandas as pd

from core.fundamentals_quality import input_readiness, coverage_for_events, validate_pilot
from core.fundamentals_store import HistorySnapshot
from core.screener_history import PARSER_VERSION, POLICY_VERSION

GENERATION = PARSER_VERSION + ':' + POLICY_VERSION


def history(rows):
    return HistorySnapshot(pd.DataFrame(rows), {}, [], [], {}, 'estimated', 'test')


def row(item, year, basis='consolidated', **kwargs):
    return dict(id=year, item=item, table='profit_loss', period_end=f'{year}-03-31', basis=basis,
                value=100, quality='ok', duration_evidence='explicit_source', duration_months=12,
                period_kind='annual', **kwargs)


def result(rows, name='sales_growth'):
    return next(r for r in input_readiness(history(rows)) if r.group == name)


def test_real_inputs_and_comparability():
    assert result([row('sales', 2023), row('sales', 2024)]).status == 'ready'
    assert result([row('sales', 2023, 'standalone'), row('sales', 2024)]).status == 'incompatible'
    r = row('sales', 2023)
    r['duration_months'] = 6
    assert result([r, row('sales', 2024)]).status == 'incompatible'


def test_inferred_periods_and_missing_inputs_are_not_scores():
    r = row('sales', 2023)
    r['duration_evidence'] = 'inferred_cadence'
    assert result([r, row('sales', 2024)]).status == 'ambiguous'
    all_groups = input_readiness(history([row('operating_profit', 2024), row('borrowings', 2024)]))
    assert next(x for x in all_groups if x.group == 'piotroski_gross_margin').status == 'missing'
    assert next(x for x in all_groups if x.group == 'piotroski_leverage').status == 'missing'
    assert next(x for x in all_groups if x.group == 'price_book').status != 'ready'


def test_coverage_keeps_all_events(tmp_path):
    from core.fundamentals_writer import create_snapshot
    sid = create_snapshot(tmp_path, mode='estimated', generation_id=GENERATION)
    events = [{'strategy': 'IPO', 'symbol': 'MISSING.NS', 'date': '2024-01-01'},
              {'strategy': 'IPO', 'symbol': 'OTHER.NS', 'date': 'bad'}]
    report = coverage_for_events(events, mode='estimated', snapshot_id=sid, root=tmp_path)
    assert report == coverage_for_events(events, mode='estimated', snapshot_id=sid, root=tmp_path)
    for group in report:
        assert sum(group[s] for s in ('ready', 'missing', 'ambiguous', 'incompatible')) == group['total']
    assert any(g['year'] == 'unknown' for g in report)


def test_pilot_refuses_short_or_missing_sample(tmp_path):
    from core.fundamentals_writer import create_snapshot
    sid = create_snapshot(tmp_path, mode='estimated', generation_id=GENERATION)
    r = validate_pilot(['TEST.NS'], snapshot_id=sid, mode='estimated', root=tmp_path)
    assert not r['passed']
    assert r['errors']


def test_consecutive_column_duration_counts_as_established():
    rows = [row('sales', 2023), row('sales', 2024)]
    for r in rows:
        r['duration_evidence'] = 'consecutive_columns'
    assert result(rows).status == 'ready'


def test_failed_pilot_clears_an_earlier_pass(tmp_path):
    from core.fundamentals_writer import create_snapshot, write_state
    from core.fundamentals_store import read_state
    write_state('pilot_validated', {'passed': True}, root=tmp_path)
    sid = create_snapshot(tmp_path, mode='estimated', generation_id=GENERATION)
    assert not validate_pilot(['TEST.NS'], snapshot_id=sid, mode='estimated', root=tmp_path)['passed']
    assert read_state('pilot_validated', None, root=tmp_path) is None


def test_period_end_must_sit_in_the_labelled_month():
    from core.fundamentals_quality import period_matches_label
    assert period_matches_label('2024-03-31', 'Mar 2024')
    assert period_matches_label('2026-11-05', 'Nov 2026')
    assert period_matches_label('2025-03-31', 'Mar 2025 10m (S)')
    assert not period_matches_label('2024-06-30', 'Mar 2024')
