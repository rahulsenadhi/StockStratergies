import io
import zipfile
from datetime import date

import pandas as pd
import pytest

from core import bhavcopy as bc

HEADER = ('TradDt,BizDt,Sgmt,Src,FinInstrmTp,FinInstrmId,ISIN,TckrSymb,SctySrs,XpryDt,FininstrmActlXpryDt,StrkPric,'
          'OptnTp,FinInstrmNm,OpnPric,HghPric,LwPric,ClsPric,LastPric,PrvsClsgPric,UndrlygPric,SttlmPric,OpnIntrst,'
          'ChngInOpnIntrst,TtlTradgVol,TtlTrfVal,TtlNbOfTxsExctd,SsnId,NewBrdLotQty,Rmks,Rsvd1,Rsvd2,Rsvd3,Rsvd4')


def line(day, sym, series, close, prev, vol=1000):
    return (f'{day},{day},CM,NSE,STK,1,INE000000000,{sym},{series},,,,,{sym} LTD,{close},{close},{close},{close},'
            f'{close},{prev},,{close},,,{vol},1,1,F1,1,,,,,')


def csv_text(day, rows):
    return '\n'.join([HEADER] + [line(day, *r) for r in rows]) + '\n'


def frame(day, rows):
    return bc.parse(csv_text(day, rows))


def write_prices(path, rows):
    pd.DataFrame(rows, columns=['Date', 'Open', 'High', 'Low', 'Close', 'Volume']).to_csv(path, index=False)


def saved(path):
    return pd.read_csv(path)


def test_parse_keeps_equity_series():
    df = frame('2026-11-25', [('AAA', 'EQ', 10, 9), ('BOND', 'GB', 100, 99), ('CCC', 'SM', 5, 5)])
    assert sorted(df.index) == ['AAA', 'CCC']
    assert df.loc['AAA', 'Close'] == 10 and df.loc['AAA', 'PrevClose'] == 9 and df.loc['AAA', 'Volume'] == 1000


def test_day_files_cache_and_holiday(tmp_path):
    calls = []
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as z:
        z.writestr('x.csv', csv_text('2026-11-25', [('AAA', 'EQ', 10, 9)]))

    def fetch(url):
        calls.append(url)
        return buf.getvalue() if '20261125' in url else None
    files = bc.DayFiles(tmp_path, fetch)
    assert files.get(date(2026, 11, 25)).loc['AAA', 'Close'] == 10
    assert files.get(date(2026, 11, 25)) is not None
    assert files.get(date(2026, 11, 24)) is None and files.get(date(2026, 11, 24)) is None
    assert len(calls) == 2                                  # each day fetched once, holiday remembered
    assert (tmp_path / '20261124.holiday').exists()


def test_fill_appends_missing_days(tmp_path):
    p = tmp_path / 'AAA.NS.csv'
    write_prices(p, [('2026-11-19', 99, 99, 99, 99, 10), ('2026-11-20', 100, 100, 100, 100, 10)])
    out = bc.fill_file(p, 'AAA', [(date(2026, 11, 23), frame('2026-11-23', [('AAA', 'EQ', 101, 100)])),
                                  (date(2026, 11, 25), frame('2026-11-25', [('AAA', 'EQ', 102, 101)]))])
    assert out == {'added': 2, 'factor': None, 'skipped_days': 0, 'mismatch': None}
    assert list(saved(p)['Close']) == [99, 100, 101, 102]
    assert list(saved(p)['Date']) == ['2026-11-19', '2026-11-20', '2026-11-23', '2026-11-25']


def test_fill_skips_holiday_and_missing_symbol(tmp_path):
    p = tmp_path / 'AAA.NS.csv'
    write_prices(p, [('2026-11-20', 100, 100, 100, 100, 10)])
    out = bc.fill_file(p, 'AAA', [(date(2026, 11, 23), frame('2026-11-23', [('BBB', 'EQ', 5, 5)])),
                                  (date(2026, 11, 25), frame('2026-11-25', [('AAA', 'EQ', 101, 100)]))])
    assert out['added'] == 1 and out['skipped_days'] == 1


def test_fill_rescales_on_confirmed_split(tmp_path):
    p = tmp_path / 'AAA.NS.csv'
    write_prices(p, [('2026-11-19', 98, 98, 98, 98, 10), ('2026-11-20', 100, 100, 100, 100, 10)])
    out = bc.fill_file(p, 'AAA', [(date(2026, 11, 23), frame('2026-11-23', [('AAA', 'EQ', 51, 50)]))])   # 1:2 split
    assert out['factor'] == pytest.approx(0.5)
    df = saved(p)
    assert list(df['Close']) == [49, 50, 51]
    assert list(df['Volume'][:2]) == [20, 20]


def test_fill_ignores_dividend_sized_gap(tmp_path):
    p = tmp_path / 'AAA.NS.csv'
    write_prices(p, [('2026-11-20', 100, 100, 100, 100, 10)])
    out = bc.fill_file(p, 'AAA', [(date(2026, 11, 23), frame('2026-11-23', [('AAA', 'EQ', 99, 98)]))])
    assert out['factor'] is None and list(saved(p)['Close']) == [100, 99]


def test_fill_leaves_saved_days_alone(tmp_path):
    p = tmp_path / 'AAA.NS.csv'
    write_prices(p, [('2026-11-20', 100, 100, 100, 100, 10)])
    before = p.read_bytes()
    out = bc.fill_file(p, 'AAA', [(date(2026, 11, 20), frame('2026-11-20', [('AAA', 'EQ', 105, 100)]))])
    assert out == {'added': 0, 'factor': None, 'skipped_days': 0, 'mismatch': None} and p.read_bytes() == before


OLD = ('SYMBOL,SERIES,OPEN,HIGH,LOW,CLOSE,LAST,PREVCLOSE,TOTTRDQTY,TOTTRDVAL,TIMESTAMP,TOTALTRADES,ISIN,\n'
       'AAA,EQ,10,11,9,10.5,10.5,10,500,5000,15-MAR-2023,5,INE000000001,\n'
       '182D180523,TB,98,98,98,98,98,98,2000,1,15-MAR-2023,5,IN002022Y344,\n')


def test_parse_reads_the_pre_july_2024_format():
    df = bc.parse(OLD)
    assert list(df.index) == ['AAA']
    assert df.loc['AAA', 'Close'] == 10.5 and df.loc['AAA', 'PrevClose'] == 10 and df.loc['AAA', 'Volume'] == 500


def test_old_days_use_the_old_file_name():
    assert bc.url_for(date(2023, 3, 15)) == ('https://nsearchives.nseindia.com/content/historical/EQUITIES/'
                                             '2023/MAR/cm15MAR2023bhav.csv.zip')
    assert bc.url_for(date(2026, 11, 25)).endswith('BhavCopy_NSE_CM_0_0_0_20261125_F_0000.csv.zip')


def test_fill_reports_but_does_not_rescale_a_small_gap(tmp_path):
    # A 12% gap is a bad close, a rights issue or a dividend, not a split: never rewrite history for it.
    p = tmp_path / 'AAA.NS.csv'
    write_prices(p, [('2026-11-19', 98, 98, 98, 98, 10), ('2026-11-20', 100, 100, 100, 100, 10)])
    out = bc.fill_file(p, 'AAA', [(date(2026, 11, 23), frame('2026-11-23', [('AAA', 'EQ', 113, 112)]))])
    assert out['factor'] is None and out['mismatch'] == pytest.approx(1.12)
    assert list(saved(p)['Close']) == [98, 100, 113]


def test_day_files_parse_each_day_once(tmp_path, monkeypatch):
    calls = []
    real_parse = bc.parse
    monkeypatch.setattr(bc, 'parse', lambda text: calls.append(1) or real_parse(text))
    (tmp_path / '20261125.csv').write_text(csv_text('2026-11-25', [('AAA', 'EQ', 10, 9)]), encoding='utf-8')
    files = bc.DayFiles(tmp_path, lambda url: None)
    first, second = files.get(date(2026, 11, 25)), files.get(date(2026, 11, 25))
    assert len(calls) == 1 and first.loc['AAA', 'Close'] == second.loc['AAA', 'Close'] == 10
