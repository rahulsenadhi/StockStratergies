from datetime import date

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


def test_weekend_one_day_spikes_are_dropped(tmp_path):
    spike = [('2019-10-25', 100, 100, 100, 100, 10), ('2019-10-27', 40, 40, 40, 40, 1), ('2019-10-29', 101, 101, 101, 101, 10)]
    stays = [('2019-10-25', 100, 100, 100, 100, 10), ('2019-10-27', 40, 40, 40, 40, 1), ('2019-10-29', 42, 42, 42, 42, 10)]
    weekday = [('2019-10-24', 100, 100, 100, 100, 10), ('2019-10-25', 40, 40, 40, 40, 1), ('2019-10-28', 101, 101, 101, 101, 10)]
    for name, rows in (('AAA', spike), ('BBB', stays), ('CCC', weekday)):
        write_prices(tmp_path / f'{name}.NS.csv', rows)
    out = nbf.drop_weekend_spikes(tmp_path)
    assert out == {'AAA.NS': ['2019-10-27']}
    assert list(saved(tmp_path / 'AAA.NS.csv')['Date']) == ['2019-10-25', '2019-10-29']
    assert len(saved(tmp_path / 'BBB.NS.csv')) == 3 and len(saved(tmp_path / 'CCC.NS.csv')) == 3
