from datetime import date
import pandas as pd

import nse_bhavcopy_fill as nbf
from tests.test_bhavcopy import frame, saved, write_prices


class FakeFiles:
    def __init__(self, frames, fail=False):
        self.frames, self.fail, self.asked = frames, fail, []

    def get(self, day):
        self.asked.append(day)
        if self.fail:
            raise ConnectionError('NSE unreachable')
        return self.frames.get(day)


ROWS = [('AAA', 'EQ', 101, 100), ('BBB', 'EQ', 201, 200), ('CCC', 'EQ', 51, 50)]


def test_fill_behind_only_late_nse_files(tmp_path):
    write_prices(tmp_path / 'AAA.NS.csv', [('2026-11-20', 100, 100, 100, 100, 10)])
    write_prices(tmp_path / 'BBB.NS.csv', [('2026-11-25', 200, 200, 200, 200, 10)])
    write_prices(tmp_path / 'CCC.BO.csv', [('2026-11-20', 50, 50, 50, 50, 10)])
    files = FakeFiles({date(2026, 11, 23): frame('2026-11-23', ROWS), date(2026, 11, 25): frame('2026-11-25', ROWS)})
    out = nbf.fill_behind(tmp_path, date(2026, 11, 25), files)
    assert out['filled'] == {'AAA.NS': 2} and out['error'] is None
    assert list(saved(tmp_path / 'AAA.NS.csv')['Date']) == ['2026-11-20', '2026-11-23', '2026-11-25']
    assert len(saved(tmp_path / 'CCC.BO.csv')) == 1
    assert set(files.asked) == {date(2026, 11, 23), date(2026, 11, 24), date(2026, 11, 25)}   # 24th = holiday


def test_encoded_file_names_map_to_nse_symbols(tmp_path):
    write_prices(tmp_path / 'M%26M.NS.csv', [('2026-11-24', 100, 100, 100, 100, 10)])
    files = FakeFiles({date(2026, 11, 25): frame('2026-11-25', [('M&M', 'EQ', 101, 100)])})
    assert nbf.fill_behind(tmp_path, date(2026, 11, 25), files)['filled'] == {'M&M.NS': 1}


def test_too_old_gap_reported(tmp_path):
    write_prices(tmp_path / 'DDD.NS.csv', [('2026-09-01', 10, 10, 10, 10, 1)])
    out = nbf.fill_behind(tmp_path, date(2026, 11, 25), FakeFiles({}))
    assert out['too_old'] == ['DDD.NS'] and out['filled'] == {}


def test_network_failure_is_reported(tmp_path):
    write_prices(tmp_path / 'AAA.NS.csv', [('2026-11-20', 100, 100, 100, 100, 10)])
    out = nbf.fill_behind(tmp_path, date(2026, 11, 25), FakeFiles({}, fail=True))
    assert 'NSE unreachable' in out['error'] and out['filled'] == {}
    assert len(saved(tmp_path / 'AAA.NS.csv')) == 1


def test_only_named_symbols(tmp_path):
    for sym in ('AAA', 'BBB'):
        write_prices(tmp_path / f'{sym}.NS.csv', [('2026-11-24', 100, 100, 100, 100, 10)])
    files = FakeFiles({date(2026, 11, 25): frame('2026-11-25', ROWS)})
    assert set(nbf.fill_behind(tmp_path, date(2026, 11, 25), files, symbols=['BBB.NS'])['filled']) == {'BBB.NS'}


EARLIER = [('2026-11-06', 100, 100, 100, 100, 10), ('2026-11-17', 100, 100, 100, 100, 10),
           ('2026-11-18', 100, 100, 100, 100, 10)]
EARLIER_NSE = (date(2026, 11, 6), frame('2026-11-06', [('EEE', 'EQ', 100, 100), ('FFF', 'EQ', 100, 100)]))


def test_repair_confirms_split_and_leaves_crash(tmp_path):
    write_prices(tmp_path / 'EEE.NS.csv', EARLIER + [('2026-11-19', 100, 100, 100, 100, 10), ('2026-11-20', 50, 50, 50, 50, 20)])
    write_prices(tmp_path / 'FFF.NS.csv', EARLIER + [('2026-11-19', 100, 100, 100, 100, 10), ('2026-11-20', 50, 50, 50, 50, 20)])
    crash_before = (tmp_path / 'FFF.NS.csv').read_bytes()
    files = FakeFiles({date(2026, 11, 20): frame('2026-11-20', [('EEE', 'EQ', 50, 50), ('FFF', 'EQ', 50, 100)]),
                       EARLIER_NSE[0]: EARLIER_NSE[1]})
    out = nbf.repair(tmp_path, files, apply=True)
    assert out['fixed'] == {'EEE.NS': [['2026-11-20', 0.5]]}
    assert out['unconfirmed'] == [['FFF.NS', '2026-11-20']]
    assert list(saved(tmp_path / 'EEE.NS.csv')['Close']) == [50] * 5
    assert (tmp_path / 'FFF.NS.csv').read_bytes() == crash_before


def test_repair_reports_without_writing_unless_applied(tmp_path):
    write_prices(tmp_path / 'EEE.NS.csv', EARLIER + [('2026-11-19', 100, 100, 100, 100, 10), ('2026-11-20', 50, 50, 50, 50, 20)])
    before = (tmp_path / 'EEE.NS.csv').read_bytes()
    files = FakeFiles({date(2026, 11, 20): frame('2026-11-20', [('EEE', 'EQ', 50, 50)]), EARLIER_NSE[0]: EARLIER_NSE[1]})
    out = nbf.repair(tmp_path, files, apply=False)
    assert out['fixed'] == {'EEE.NS': [['2026-11-20', 0.5]]}
    assert (tmp_path / 'EEE.NS.csv').read_bytes() == before


def test_repair_needs_an_earlier_day_to_agree(tmp_path):
    rows = [('2026-11-06', 100, 100, 100, 100, 10)] + [(f'2026-11-{d}', 100, 100, 100, 100, 10) for d in (17, 18, 19)] \
        + [('2026-11-20', 50, 50, 50, 50, 20)]
    write_prices(tmp_path / 'GGG.NS.csv', rows)     # real 1:2 split on 20 Nov
    write_prices(tmp_path / 'HHH.NS.csv', rows)     # NSE's earlier close disagrees: Yahoo glitch, not a split
    files = FakeFiles({date(2026, 11, 20): frame('2026-11-20', [('GGG', 'EQ', 50, 50), ('HHH', 'EQ', 50, 50)]),
                       date(2026, 11, 6): frame('2026-11-06', [('GGG', 'EQ', 100, 100), ('HHH', 'EQ', 300, 300)])})
    out = nbf.repair(tmp_path, files, apply=False)
    assert out['fixed'] == {'GGG.NS': [['2026-11-20', 0.5]]}
    assert ['HHH.NS', '2026-11-20'] in out['unconfirmed']


def test_one_day_spikes_dropped_only_when_nse_disagrees(tmp_path):
    spike = [('2019-10-25', 100, 100, 100, 100, 10), ('2019-10-27', 40, 40, 40, 40, 1), ('2019-10-29', 101, 101, 101, 101, 10)]
    stays = [('2019-10-25', 100, 100, 100, 100, 10), ('2019-10-27', 40, 40, 40, 40, 1), ('2019-10-29', 42, 42, 42, 42, 10)]
    weekday = [('2019-10-24', 100, 100, 100, 100, 10), ('2019-10-25', 40, 40, 40, 40, 1), ('2019-10-28', 101, 101, 101, 101, 10)]
    # NBIFIN 2017-12: unadjusted row between adjusted ones; next day is 15% above the day before
    nbifin = [('2017-12-04', 1263, 1263, 1263, 1263, 10), ('2017-12-05', 1275, 1275, 1275, 1275, 10),
              ('2017-12-06', 2600, 2600, 2600, 2600, 10), ('2017-12-07', 1470, 1470, 1470, 1470, 10)]
    real = [('2019-10-24', 100, 100, 100, 100, 10), ('2019-10-25', 40, 40, 40, 40, 1), ('2019-10-28', 101, 101, 101, 101, 10)]
    unknown = real
    # Penny stock: one 5-paise tick is 50% at 10 paise (BLUECHIP 2020)
    penny = [('2020-03-31', 0.1, 0.1, 0.1, 0.1, 10), ('2020-04-01', 0.05, 0.05, 0.05, 0.05, 10), ('2020-04-02', 0.1, 0.1, 0.1, 0.1, 10)]
    for name, rows in (('AAA', spike), ('BBB', stays), ('CCC', weekday), ('DDD', nbifin), ('EEE', penny),
                       ('RRR', real), ('UUU', unknown)):
        write_prices(tmp_path / f'{name}.NS.csv', rows)
    files = FakeFiles({   # no NSE file for Sunday 27 Oct 2019; UUU missing from the 25 Oct file
        date(2019, 10, 25): frame('2019-10-25', [('CCC', 'EQ', 2500, 2490), ('RRR', 'EQ', 40, 100)]),
        date(2017, 12, 6): frame('2017-12-06', [('DDD', 'EQ', 2602.65, 2553)]),
        date(2020, 4, 1): frame('2020-04-01', [('EEE', 'EQ', 0.05, 0.1)])})
    out = nbf.drop_spikes(tmp_path, files)
    assert out == {'AAA.NS': ['2019-10-27'], 'CCC.NS': ['2019-10-25'], 'DDD.NS': ['2017-12-06']}
    assert list(saved(tmp_path / 'AAA.NS.csv')['Date']) == ['2019-10-25', '2019-10-29']
    for name in ('BBB', 'EEE', 'RRR', 'UUU'):
        assert len(saved(tmp_path / f'{name}.NS.csv')) == 3


def _flat(days, price):
    return [(d, price, price, price, price, 10) for d in days]


def _nse(day, close, prev):
    return frame(day, [('SSS', 'EQ', close, prev)])


def test_unit_errors_rescaled_newest_first(tmp_path):
    # Like SILVERTUC: a year stored at 1/10, then a split shown from the wrong day (NSE: no move that day)
    rows = (_flat(['2022-12-29', '2022-12-30'], 330) + _flat(['2023-01-02', '2023-01-03'], 35)
            + _flat(['2024-01-01', '2024-01-02'], 350) + _flat(['2026-01-01', '2026-01-02'], 35))
    write_prices(tmp_path / 'SSS.NS.csv', rows)
    nse = {date(2022, 12, 29): _nse('2022-12-29', 330, 330), date(2022, 12, 30): _nse('2022-12-30', 330, 330),
           date(2023, 1, 2): _nse('2023-01-02', 350, 330), date(2023, 1, 3): _nse('2023-01-03', 350, 350),
           date(2024, 1, 1): _nse('2024-01-01', 350, 350), date(2024, 1, 2): _nse('2024-01-02', 350, 350),
           date(2026, 1, 1): _nse('2026-01-01', 350, 350)}
    out = nbf.fix_unit_errors(tmp_path, FakeFiles(nse), apply=True)
    assert out['fixed'] == {'SSS.NS': [['2026-01-01', 0.1], ['2024-01-01', 10.0], ['2023-01-02', 0.1]]}
    assert [round(c, 6) for c in saved(tmp_path / 'SSS.NS.csv')['Close']] == [33.0] * 2 + [35.0] * 6


def test_unit_errors_skip_real_moves_and_other_ratios(tmp_path):
    write_prices(tmp_path / 'SSS.NS.csv', _flat(['2024-01-01', '2024-01-02'], 100) + _flat(['2024-01-03'], 10))
    write_prices(tmp_path / 'TTT.NS.csv', _flat(['2024-01-01', '2024-01-02'], 100) + _flat(['2024-01-03'], 39))
    before = {n: (tmp_path / f'{n}.NS.csv').read_bytes() for n in ('SSS', 'TTT')}
    files = FakeFiles({date(2024, 1, 3): frame('2024-01-03', [('SSS', 'EQ', 10, 100), ('TTT', 'EQ', 100, 100)]),
                       date(2024, 1, 2): frame('2024-01-02', [('SSS', 'EQ', 100, 100), ('TTT', 'EQ', 100, 100)])})
    out = nbf.fix_unit_errors(tmp_path, files, apply=True)
    assert out['fixed'] == {}          # SSS: NSE itself fell 90% that day; TTT: x0.39 is not a unit factor
    assert {n: (tmp_path / f'{n}.NS.csv').read_bytes() for n in ('SSS', 'TTT')} == before


def test_unit_errors_report_only_without_apply(tmp_path):
    write_prices(tmp_path / 'SSS.NS.csv', _flat(['2024-01-01', '2024-01-02'], 100) + _flat(['2024-01-03'], 10))
    before = (tmp_path / 'SSS.NS.csv').read_bytes()
    files = FakeFiles({date(2024, 1, 3): _nse('2024-01-03', 100, 100), date(2024, 1, 2): _nse('2024-01-02', 100, 100),
                       date(2024, 1, 1): _nse('2024-01-01', 100, 100)})
    out = nbf.fix_unit_errors(tmp_path, files, apply=False)
    assert out['fixed'] == {'SSS.NS': [['2024-01-03', 0.1]]}
    assert (tmp_path / 'SSS.NS.csv').read_bytes() == before


def test_unit_errors_not_written_when_an_older_jump_cannot_be_checked(tmp_path):
    rows = _flat(['2024-01-01', '2024-01-02'], 100) + _flat(['2024-01-03', '2024-01-04'], 10) + _flat(['2024-01-05'], 100)
    write_prices(tmp_path / 'SSS.NS.csv', rows)
    before = (tmp_path / 'SSS.NS.csv').read_bytes()
    nse = {date(2024, 1, d): _nse(f'2024-01-0{d}', 100, 100) for d in (2, 3, 4, 5)}   # no NSE file for 1 Jan: older jump unchecked
    out = nbf.fix_unit_errors(tmp_path, FakeFiles(nse), apply=True)
    assert out['fixed'] == {} and out['unresolved'] == ['SSS.NS']
    assert (tmp_path / 'SSS.NS.csv').read_bytes() == before


def test_unit_errors_leave_a_real_split_yahoo_missed(tmp_path):
    write_prices(tmp_path / 'SSS.NS.csv', _flat(['2024-01-01', '2024-01-02'], 330) + _flat(['2024-01-03'], 33))
    before = (tmp_path / 'SSS.NS.csv').read_bytes()
    nse = {date(2024, 1, 1): _nse('2024-01-01', 330, 330), date(2024, 1, 2): _nse('2024-01-02', 330, 330),
           date(2024, 1, 3): _nse('2024-01-03', 33, 33)}   # NSE's previous close is already split-adjusted
    out = nbf.fix_unit_errors(tmp_path, FakeFiles(nse), apply=True)
    assert out['fixed'] == {}
    assert (tmp_path / 'SSS.NS.csv').read_bytes() == before


def test_unit_errors_unreadable_file_reported_and_others_fixed(tmp_path):
    (tmp_path / 'BAD.NS.csv').write_text('not,a\nprice,file\n')
    write_prices(tmp_path / 'SSS.NS.csv', _flat(['2024-01-01', '2024-01-02'], 100) + _flat(['2024-01-03'], 10))
    files = FakeFiles({date(2024, 1, 3): _nse('2024-01-03', 100, 100), date(2024, 1, 2): _nse('2024-01-02', 100, 100),
                       date(2024, 1, 1): _nse('2024-01-01', 100, 100)})
    out = nbf.fix_unit_errors(tmp_path, files, apply=True)
    assert out['fixed'] == {'SSS.NS': [['2024-01-03', 0.1]]} and list(out['errors']) == ['BAD.NS']


def test_leading_zero_volume_filler_is_dropped(tmp_path):
    days = [d.date().isoformat() for d in pd.bdate_range('2016-06-03', periods=30)]
    filler = [(d, 104, 104, 104, 104, 0) for d in days[:25]] + [(d, 280, 280, 280, 280, 500) for d in days[25:]]
    short = [(d, 104, 104, 104, 104, 0) for d in days[:5]] + [(d, 280, 280, 280, 280, 500) for d in days[5:]]
    traded = [(d, 104, 104, 104, 104, 10) for d in days[:25]] + [(d, 280, 280, 280, 280, 500) for d in days[25:]]
    for name, rows in (('AHL', filler), ('SHT', short), ('TRD', traded)):
        write_prices(tmp_path / f'{name}.NS.csv', rows)
    out = nbf.drop_leading_filler(tmp_path)
    assert out == {'AHL.NS': 25}
    assert list(saved(tmp_path / 'AHL.NS.csv')['Close']) == [280] * 5
    assert len(saved(tmp_path / 'SHT.NS.csv')) == 30 and len(saved(tmp_path / 'TRD.NS.csv')) == 30


def test_routine_runs_check_only_recent_rows(tmp_path):
    """Old rows were checked once; routine updates look only at recent rows (no NSE downloads for old days)."""
    old_spike = [('2019-10-24', 100, 100, 100, 100, 10), ('2019-10-25', 40, 40, 40, 40, 1), ('2019-10-28', 101, 101, 101, 101, 10)]
    write_prices(tmp_path / 'OLD.NS.csv', old_spike)
    write_prices(tmp_path / 'SSS.NS.csv', _flat(['2019-01-01', '2019-01-02'], 100) + _flat(['2019-01-03'], 10))
    files = FakeFiles({date(2019, 10, 25): frame('2019-10-25', [('OLD', 'EQ', 100, 100)]),
                       date(2019, 1, 3): _nse('2019-01-03', 100, 100), date(2019, 1, 2): _nse('2019-01-02', 100, 100),
                       date(2019, 1, 1): _nse('2019-01-01', 100, 100)})
    assert nbf.drop_spikes(tmp_path, files, since=date(2026, 10, 1)) == {}
    assert nbf.fix_unit_errors(tmp_path, files, since=date(2026, 10, 1))['fixed'] == {}
    assert files.asked == []
    assert nbf.drop_spikes(tmp_path, files) == {'OLD.NS': ['2019-10-25']}


def test_leading_filler_blocks_in_a_row_all_go_in_one_run(tmp_path):
    days = [d.date().isoformat() for d in pd.bdate_range('2016-06-03', periods=60)]
    rows = ([(d, 438, 438, 438, 438, 0) for d in days[:25]] + [(d, 453, 453, 453, 453, 0) for d in days[25:50]]
            + [(d, 460, 460, 460, 460, 900) for d in days[50:]])
    write_prices(tmp_path / 'EXP.NS.csv', rows)
    assert nbf.drop_leading_filler(tmp_path) == {'EXP.NS': 50}
    assert nbf.drop_leading_filler(tmp_path) == {}


def test_clean_prices_reads_and_writes_each_file_once(tmp_path, monkeypatch):
    days = [d.date().isoformat() for d in pd.bdate_range('2026-09-01', periods=30)]
    rows = [(d, 104, 104, 104, 104, 0) for d in days[:22]] + [(d, 280, 280, 280, 280, 500) for d in days[22:]]
    rows[26] = (days[26], 900, 900, 900, 900, 1)            # one-day spike, NSE shows no move
    write_prices(tmp_path / 'AAA.NS.csv', rows)
    write_prices(tmp_path / 'BBB.NS.csv', [(d, 50, 50, 50, 50, 10) for d in days])
    before = (tmp_path / 'BBB.NS.csv').stat().st_mtime_ns
    files = FakeFiles({date.fromisoformat(days[26]): frame(days[26], [('AAA', 'EQ', 281, 280)])})
    writes = []
    real_write = nbf._write
    monkeypatch.setattr(nbf, '_write', lambda path, df: writes.append(path.name) or real_write(path, df))
    out = nbf.clean_prices(tmp_path, files, since=date(2026, 9, 1))
    assert out == {'filler': {'AAA.NS': 22}, 'spikes': {'AAA.NS': [days[26]]},
                   'units': {'fixed': {}, 'unresolved': [], 'errors': {}}}
    assert writes == ['AAA.NS.csv']
    assert list(saved(tmp_path / 'AAA.NS.csv')['Close']) == [280] * 7
    assert (tmp_path / 'BBB.NS.csv').stat().st_mtime_ns == before
