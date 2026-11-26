import os
from datetime import date
from pathlib import Path

import pandas as pd
import pytest

from core import factor_signals as fs

CFG = {'max_ipo_age_days': 252}
NO_COSTS = (0.0, 0.0)
ROOT = Path(__file__).resolve().parents[1]


def prices(n=600):
    idx = pd.bdate_range('2020-01-01', periods=n)
    return pd.DataFrame({'Open': 100.0, 'High': 101.0, 'Low': 99.0, 'Close': 100.0, 'Volume': 1}, index=idx)


def trade(df, bar, status='Closed', pnl=5.0):
    return {'Ticker': 'X.NS', 'Entry_Date': df.index[bar].date(), 'Entry_Price': 100.0,
            'Exit_Date': df.index[bar + 5].date() if status == 'Closed' else None,
            'Exit_Price': 105.0 if status == 'Closed' else None, 'PnL_Pct': pnl, 'Status': status}


@pytest.fixture
def fake(monkeypatch):
    def install(trades, liquid=True):
        monkeypatch.setattr(fs, 'compute_base', lambda df, cfg: {'liquidity_ok': liquid})
        monkeypatch.setattr(fs, 'simulate_stock_trades', lambda ticker, df, base, cfg, promoter=None: trades)
    return install


def test_age_measured_at_signal_date(fake):
    df = prices(600)
    fake([trade(df, 100), trade(df, 300)])
    out = fs.ipo_signals({'X.NS': df}, CFG, {}, NO_COSTS)
    assert [s.entry_date for s in out] == [df.index[100].date()]
    assert out[0].signal_date == df.index[99].date()
    assert out[0].net_return_pct == pytest.approx(5.0)
    assert out[0].extra['return_basis'] == 'trade_pnl_pct'


def test_illiquid_skipped(fake):
    df = prices(300)
    fake([trade(df, 10)], liquid=False)
    assert fs.ipo_signals({'X.NS': df}, CFG, {}, NO_COSTS) == []


def test_open_trade_status(fake):
    df = prices(300)
    fake([trade(df, 10, status='Open')])
    out = fs.ipo_signals({'X.NS': df}, CFG, {}, NO_COSTS)
    assert out[0].status == 'open' and out[0].net_return_pct is None


def test_charges_come_off_the_trade_result(fake):
    df = prices(300)
    fake([trade(df, 10, pnl=5.0)])
    out = fs.ipo_signals({'X.NS': df}, CFG, {}, (0.1, 0.2))
    assert out[0].net_return_pct == pytest.approx(4.7)


@pytest.mark.slow
def test_actual_ipo_trades_are_signals():
    trades_file = ROOT / 'ipo_edge_trades.csv'
    if os.environ.get('RUN_SLOW') != '1' or not trades_file.exists():
        pytest.skip('set RUN_SLOW=1 with real data to run')
    os.chdir(ROOT)
    ohlcv, promoter, cfg = fs.load_ipo_inputs()
    found = {(s.ticker, s.entry_date) for s in fs.ipo_signals(ohlcv, cfg, promoter, NO_COSTS)}
    trades = pd.read_csv(trades_file)
    hits = sum((t.Ticker, date.fromisoformat(str(t.Entry_Date)[:10])) in found for t in trades.itertuples())
    print(f'ipo parity: {hits}/{len(trades)} trades found')
    assert hits >= 0.95 * len(trades)
