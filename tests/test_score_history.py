"""Daily record of the Stock check scores and P/B, kept so they can be tested later."""
import pandas as pd

from core import score_history as sh


def doc(day='2026-11-30', **row_over):
    base = {'symbol': 'AAA.NS', 'industry': 'Banks', 'close': 100.0, 'price_date': day, 'prices_stale': False,
            'scores': {'strength': 80, 'value': 50, 'trend': 20}, 'pass_pct': 60, 'passed': 6, 'failed': 4,
            'pe': 12.5, 'pb': 1.8, 'book_value_per_share': 55.56}
    return {'generated_at': f'{day}T16:30:00+05:30', 'snapshot_id': 'snap1', 'prices_as_of': day,
            'research_generated_at': '2026-11-28T10:00:00+05:30', 'rows': [{**base, **row_over}]}


def test_records_one_row_per_stock_for_the_price_day(tmp_path):
    assert sh.record(doc(), tmp_path) == 1
    df = sh.load(tmp_path)
    assert df.to_dict('records')[0] == {
        'date': '2026-11-30', 'symbol': 'AAA.NS', 'strength': 80, 'value': 50, 'trend': 20, 'pass_pct': 60,
        'passed': 6, 'failed': 4, 'close': 100.0, 'pe': 12.5, 'pb': 1.8, 'book_value_per_share': 55.56,
        'industry': 'Banks', 'snapshot_id': 'snap1', 'research_generated_at': '2026-11-28T10:00:00+05:30',
        'recorded_at': '2026-11-30T16:30:00+05:30'}
    assert (tmp_path / 'scores_2026.parquet').exists()


def test_first_value_of_a_day_is_kept(tmp_path):
    sh.record(doc(), tmp_path)
    assert sh.record(doc(pb=9.9), tmp_path) == 0
    assert sh.load(tmp_path)['pb'].tolist() == [1.8]


def test_new_days_are_added(tmp_path):
    sh.record(doc('2026-11-30'), tmp_path)
    sh.record(doc('2026-12-01'), tmp_path)
    assert sh.load(tmp_path)['date'].tolist() == ['2026-11-30', '2026-12-01']


def test_each_year_has_its_own_file(tmp_path):
    sh.record(doc('2026-12-31'), tmp_path)
    sh.record(doc('2027-01-01'), tmp_path)
    assert sorted(p.name for p in tmp_path.iterdir()) == ['scores_2026.parquet', 'scores_2027.parquet']
    assert len(sh.load(tmp_path)) == 2


def test_old_or_stale_prices_are_not_recorded(tmp_path):
    d = doc()
    d['rows'] += [{**d['rows'][0], 'symbol': 'OLD.NS', 'price_date': '2026-10-01'},
                  {**d['rows'][0], 'symbol': 'STALE.NS', 'prices_stale': True},
                  {**d['rows'][0], 'symbol': 'NONE.NS', 'price_date': None}]
    assert sh.record(d, tmp_path) == 1
    assert sh.load(tmp_path)['symbol'].tolist() == ['AAA.NS']


def test_missing_scores_are_kept_as_blanks(tmp_path):
    sh.record(doc(scores={'strength': None, 'value': None, 'trend': 30}, pb=None, pass_pct=None), tmp_path)
    r = sh.load(tmp_path).iloc[0]
    assert pd.isna(r['strength']) and pd.isna(r['pb']) and r['trend'] == 30


def test_no_price_day_records_nothing(tmp_path):
    d = doc()
    d['prices_as_of'] = None
    assert sh.record(d, tmp_path) == 0
    assert sh.load(tmp_path).empty


def test_no_temp_file_left_behind(tmp_path):
    sh.record(doc(), tmp_path)
    assert [p.name for p in tmp_path.iterdir()] == ['scores_2026.parquet']


def test_run_on_a_later_day_is_not_recorded(tmp_path):
    d = doc('2026-11-27')                              # Friday prices, run on Saturday
    d['generated_at'] = '2026-11-28T10:00:00+05:30'
    assert sh.record(d, tmp_path) == 0
    assert not list(tmp_path.iterdir())


def test_all_blank_text_columns_keep_one_schema(tmp_path):
    sh.record(doc('2026-11-30', industry=None), tmp_path)
    sh.record(doc('2026-12-01'), tmp_path)
    df = sh.load(tmp_path)
    assert str(df['industry'].dtype) == 'string' and df['industry'].tolist()[1] == 'Banks'
