import os
from datetime import date
from pathlib import Path

import pandas as pd
import pytest

from core import factor_signals as fs

NO_COSTS = (0.0, 0.0)
ROOT = Path(__file__).resolve().parents[1]
ENDS = pd.to_datetime(['2024-01-31', '2024-02-29', '2024-03-29'])


def series(values, index=ENDS):
    return pd.Series(values, index=index, dtype=float)


def events(today=date(2024, 4, 15)):
    closes = {'A': series([100, 110, 121]), 'B': series([100, 105, 100]), 'C': series([100, 90, 95])}
    out = fs.monthly_signals(closes, series([100, 100, 100]), NO_COSTS, top_n=10, today=today)
    return [(s.signal_date, s.ticker, s.extra['rank'], s.status,
             None if s.net_return_pct is None else round(s.net_return_pct, 4)) for s in out]


def test_rank_and_next_month_return():
    assert events() == [
        (date(2024, 2, 29), 'A', 1, 'closed', 10.0),
        (date(2024, 2, 29), 'B', 2, 'closed', -4.7619),
        (date(2024, 3, 31), 'A', 1, 'open', None),
        (date(2024, 3, 31), 'C', 2, 'open', None)]


def test_negative_rs_excluded():
    assert not any(t == 'C' and d == date(2024, 2, 29) for d, t, *_ in events())


def test_unfinished_last_month_is_dropped():
    # Run on 25 Mar: March is unfinished, so February's signals cannot be judged yet
    out = events(today=date(2024, 3, 25))
    assert {d for d, *_ in out} == {date(2024, 2, 29)}
    assert {status for *_, status, _ in out} == {'open'}


@pytest.mark.slow
def test_monthly_order_matches_backtest(monkeypatch):
    if os.environ.get('RUN_SLOW') != '1' or not (ROOT / 'data' / 'nse_bse' / '^NSEI.csv').exists():
        pytest.skip('set RUN_SLOW=1 with real data to run')
    monkeypatch.chdir(ROOT)
    from step2_backtest_momentum import MomentumRotationBacktest
    bt = MomentumRotationBacktest()
    bt.load_data()
    bt.prepare_monthly_data()
    closes, bench = fs.load_monthly_inputs(ROOT)
    ours = {}
    for s in fs.monthly_signals(closes, bench, NO_COSTS, top_n=1000):
        ours.setdefault(s.signal_date.strftime('%Y-%m'), []).append(s.ticker)
    same = total = 0
    for k in range(1, len(bt.benchmark_monthly.index)):
        month = bt.benchmark_monthly.index[k].strftime('%Y-%m')
        if month not in ours:
            continue
        scores = bt.calculate_relative_strength(k)
        # Compare only stocks both price sources have that month: some short files stopped updating
        both = set(scores) & set(closes)
        theirs = [t for t, _ in sorted(((t, v['rs_score']) for t, v in scores.items() if t in both and v['rs_score'] > 0),
                                       key=lambda x: -x[1])][:5]
        mine = [t for t in ours[month] if t in both][:5]
        total += 1
        same += theirs == mine
        if theirs != mine:
            print('monthly mismatch', month, theirs, mine)
    print(f'monthly parity: {same}/{total} months identical')
    assert total > 0 and same >= 0.95 * total
