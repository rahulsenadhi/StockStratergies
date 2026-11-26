from dataclasses import replace
from datetime import date, datetime, timedelta, timezone

import pytest

from core.fundamentals_writer import save_company, create_snapshot
from core.fundamentals_store import as_of, load, coverage
from tests.test_screener_history import parsed
from core.screener_history import PARSER_VERSION, POLICY_VERSION


def when(day):
    return datetime(2026, 11, day, tzinfo=timezone.utc)


def snap(root, mode='estimated', generation=PARSER_VERSION + ':' + POLICY_VERSION):
    return create_snapshot(root, mode=mode, generation_id=generation)


def values(root, sid, day='2024-08-01', mode='estimated', **kwargs):
    return as_of('TEST.NS', date.fromisoformat(day), mode=mode, snapshot_id=sid, root=root, **kwargs).rows


def test_bootstrap_modes_revisions_and_frozen_snapshot(tmp_path):
    save_company(tmp_path, 'TEST.NS', [parsed()], when(22))
    initial = snap(tmp_path)
    observed = snap(tmp_path, 'observed')
    assert list(values(tmp_path, initial)['value']) == [100, 100]
    assert values(tmp_path, observed, mode='observed').empty
    assert len(values(tmp_path, observed, '2026-11-23', 'observed')) == 2
    save_company(tmp_path, 'TEST.NS', [parsed('120')], when(23))
    second = snap(tmp_path)
    assert set(values(tmp_path, second, '2026-11-23')['value']) == {100}
    assert set(values(tmp_path, second, '2026-11-24')['value']) == {120}
    save_company(tmp_path, 'TEST.NS', [parsed('100')], when(24))
    assert set(values(tmp_path, snap(tmp_path), '2026-11-25')['value']) == {100}
    assert set(values(tmp_path, initial, '2026-11-25')['value']) == {100}
    assert len(load('TEST.NS', root=tmp_path)) == 6


def test_idempotent_null_and_disappearing_period(tmp_path):
    page = parsed()
    save_company(tmp_path, 'TEST.NS', [page], when(22))
    assert save_company(tmp_path, 'TEST.NS', [page], when(23)).unchanged == 2
    short = replace(parsed(''), rows=[parsed('').rows[-1]])
    save_company(tmp_path, 'TEST.NS', [short], when(24))
    result = values(tmp_path, snap(tmp_path), '2026-11-25')
    assert result.iloc[0]['value'] == 100
    assert result.iloc[1:]['value'].isna().all()


def test_new_old_row_and_new_basis_not_backdated(tmp_path):
    save_company(tmp_path, 'TEST.NS', [parsed(basis='Standalone')], when(22))
    save_company(tmp_path, 'TEST.NS', [parsed('200')], when(23))
    sid = snap(tmp_path)
    assert set(values(tmp_path, sid)['basis']) == {'standalone'}
    assert set(values(tmp_path, sid, '2026-11-24')['basis']) == {'consolidated'}
    assert set(values(tmp_path, sid, '2026-11-24', basis='standalone')['value']) == {100}


def test_reparse_generation_preserves_collection_and_extraction(tmp_path):
    page = parsed()
    save_company(tmp_path, 'TEST.NS', [page], when(22))
    old = snap(tmp_path)
    corrected = replace(parsed('80'), fetched_at=page.fetched_at, parser_version='next')
    save_company(tmp_path, 'TEST.NS', [corrected], when(25))
    new_observed = snap(tmp_path, 'observed', 'next:1')
    assert values(tmp_path, new_observed, '2026-11-25', 'observed').empty
    assert set(values(tmp_path, new_observed, '2026-11-26', 'observed')['value']) == {80}
    assert set(values(tmp_path, old, '2026-11-26')['value']) == {100}


def test_invalid_second_page_rolls_back(tmp_path):
    valid = parsed()
    wrong = replace(parsed(basis='Standalone'), exchange_ids={'NSE': 'TEST', 'BSE': '999999'})
    with pytest.raises(ValueError, match='identity'):
        save_company(tmp_path, 'TEST.NS', [valid, wrong], when(22))
    assert load('TEST.NS', root=tmp_path).empty


def test_absent_reader_does_not_create_files(tmp_path):
    root = tmp_path / 'absent'
    assert load('TEST.NS', root=root).empty
    assert coverage(root=root).empty
    with pytest.raises(ValueError, match='snapshot'):
        as_of('TEST.NS', date.today(), mode='estimated', snapshot_id='bad', root=root)
    assert not root.exists()


def test_snapshot_mode_and_no_field_basis_fill(tmp_path):
    standalone = parsed('50', basis='Standalone')
    consolidated = replace(parsed(), rows=[parsed().rows[0]])
    save_company(tmp_path, 'TEST.NS', [standalone, consolidated], when(22))
    sid = snap(tmp_path)
    with pytest.raises(ValueError, match='mode'):
        values(tmp_path, sid, mode='observed')
    assert len(values(tmp_path, sid)) == 2
    assert len(coverage(root=tmp_path)) > 0


def test_unsafe_symbol_is_never_a_file_path(tmp_path):
    with pytest.raises(ValueError):
        save_company(tmp_path, '../evil', [parsed()], when(22))
    assert not (tmp_path.parent / 'evil').exists()


def test_column_position_alone_is_not_a_revision(tmp_path):
    page = parsed()
    save_company(tmp_path, 'TEST.NS', [page], when(22))
    shifted = replace(page, rows=[{**r, 'duration_evidence': 'inferred_cadence'} for r in page.rows])
    result = save_company(tmp_path, 'TEST.NS', [shifted], when(23))
    assert (result.inserted, result.revised) == (0, 0)


def test_standalone_page_owns_standalone_rows(tmp_path):
    from tests.test_screener_history import CONSOLIDATED_VIEW, NOW, page_html
    from core.screener_history import parse_company_page
    cons = parsed(basis='', extra=CONSOLIDATED_VIEW, headers=['Mar 2023 (S)', 'Mar 2024 (S)'])
    stand = parse_company_page(page_html(basis=''), 'TEST.NS', 'https://www.screener.in/company/TEST/', NOW)
    result = save_company(tmp_path, 'TEST.NS', [cons, stand], when(22))
    assert (result.inserted, result.revised) == (2, 0)


def test_as_of_many_matches_as_of(tmp_path):
    from core.fundamentals_store import as_of_many
    save_company(tmp_path, 'TEST.NS', [parsed()], when(22))
    save_company(tmp_path, 'TEST.NS', [parsed('120')], when(23))
    sid = snap(tmp_path)
    days = [date(2024, 8, 1), date(2026, 11, 23), date(2026, 11, 25)]
    many = as_of_many('TEST.NS', days, mode='estimated', snapshot_id=sid, root=tmp_path)
    for day in days:
        assert many[day].rows.equals(as_of('TEST.NS', day, mode='estimated', snapshot_id=sid, root=tmp_path).rows)


def test_report_counts_on_its_availability_day(tmp_path):
    from core.fundamentals_store import as_of_many
    save_company(tmp_path, 'TEST.NS', [parsed()], when(22))
    sid = snap(tmp_path)
    first = min(as_of('TEST.NS', date(2030, 1, 1), mode='estimated', snapshot_id=sid, root=tmp_path).rows['estimated_from'])
    day = date.fromisoformat(first)
    before = day - timedelta(days=1)
    many = as_of_many('TEST.NS', [day, before], mode='estimated', snapshot_id=sid, root=tmp_path)
    assert first in set(many[day].rows['estimated_from'])
    assert many[before].rows.empty
