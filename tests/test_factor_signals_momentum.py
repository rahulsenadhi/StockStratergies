import os
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from core import factor_signals as fs

CFG = {'stop_loss_pct': 0.15, 'use_regime_filter': True}
NO_COSTS = (0.0, 0.0)
ROOT = Path(__file__).resolve().parents[1]


def frame(closes, opens=None, ema=0.0, start='2024-01-01'):
    idx = pd.bdate_range(start, periods=len(closes))
    opens = closes if opens is None else opens
    return pd.DataFrame({'open': opens, 'close': closes, 'ema220': ema}, index=idx)


@pytest.fixture
def always_eligible(monkeypatch):
    monkeypatch.setattr(fs, '_entry_eligibility', lambda ind, cfg: np.ones(len(ind), dtype=bool))
    monkeypatch.setattr(fs, '_first_valid_date', lambda ind, cfg: ind.index[0])


def day(ind, i):
    return ind.index[i].date()


def test_stop_exits_at_close_and_can_resignal_same_day(always_eligible):
    ind = frame([100, 100, 80, 90, 90, 90])
    out = fs.momentum_signals({'A': ind}, None, CFG, NO_COSTS)
    first, second = out[0], out[1]
    assert (first.signal_date, first.entry_date, first.entry_price) == (day(ind, 0), day(ind, 1), 100)
    assert (first.exit_date, first.exit_price, first.reason) == (day(ind, 2), 80, '15% Hard Stop')
    assert first.net_return_pct == pytest.approx(-20.0)
    assert second.signal_date == day(ind, 2) and second.entry_date == day(ind, 3)


def test_ema_break_exits_next_open_and_blocks_signals_until_then(always_eligible):
    ind = frame([100, 100, 99, 97, 97, 97], opens=[100, 100, 100, 98, 97, 97], ema=[0, 0, 100, 0, 0, 0])
    out = fs.momentum_signals({'A': ind}, None, CFG, NO_COSTS)
    assert (out[0].exit_date, out[0].exit_price, out[0].reason) == (day(ind, 3), 98, '220 EMA Break')
    assert out[1].signal_date == day(ind, 3)  # no signal at day 2 while the exit is queued


def test_bear_regime_blocks_new_signals(always_eligible):
    ind = frame([100, 100, 100, 100])
    regime = pd.Series([False, True, True, True], index=ind.index)
    out = fs.momentum_signals({'A': ind}, regime, CFG, NO_COSTS)
    assert out[0].signal_date == day(ind, 1)


def test_no_signal_on_last_date_and_open_status(always_eligible):
    ind = frame([100, 101, 102])
    out = fs.momentum_signals({'A': ind}, None, CFG, NO_COSTS)
    assert len(out) == 1
    assert out[0].status == 'open' and out[0].exit_date is None and out[0].net_return_pct is None


def test_entry_uses_next_open_or_close_when_open_missing(always_eligible):
    ind = frame([100, 105, 106, 107], opens=[100, np.nan, 106, 107])
    out = fs.momentum_signals({'A': ind}, None, CFG, NO_COSTS)
    assert out[0].entry_price == 105
    assert out[0].close_on_signal == 100


@pytest.mark.slow
def test_actual_momentum_trades_are_reproduced():
    trades_file = ROOT / 'momentum_edge_trades.csv'
    if os.environ.get('RUN_SLOW') != '1' or not trades_file.exists() or not (ROOT / 'data' / 'nse_bse').exists():
        pytest.skip('set RUN_SLOW=1 with real data to run')
    indicators, regime, cfg = fs.load_momentum_inputs()
    all_signals = fs.momentum_signals(indicators, regime, cfg, NO_COSTS)
    signals = {(s.ticker, s.entry_date): s for s in all_signals}
    trades = pd.read_csv(trades_file)
    found = exits_ok = held = 0
    unexplained = []
    for t in trades.itertuples():
        entry = date.fromisoformat(str(t.Entry_Date)[:10])
        s = signals.get((t.Ticker, entry))
        if s is None:
            # The only accepted miss: the replay already holds this stock from an earlier signal
            # the backtest had no cash for, so it cannot buy it again on this date.
            if any(o.ticker == t.Ticker and o.entry_date < entry and (o.exit_date is None or o.exit_date >= entry)
                   for o in all_signals):
                held += 1
            else:
                unexplained.append(f'{t.Ticker} {entry}')
            continue
        found += 1
        if s.exit_date == date.fromisoformat(str(t.Exit_Date)[:10]) and abs(s.exit_price - t.Exit_Price) < 0.01:
            exits_ok += 1
    print(f'momentum parity: {found}/{len(trades)} found ({exits_ok} same exit), {held} held from an untaken signal')
    assert unexplained == []
    assert exits_ok == found
