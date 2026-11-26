from datetime import date

import pytest

from core.factor_scoring import pe_groups, score_check
from core.factor_signals import Signal


def sig(year, ret, status='closed'):
    d = date(year, 6, 1)
    return Signal('s', 'X', d, d, 100.0, d if status == 'closed' else None, None,
                  ret if status == 'closed' else None, status, '', 100.0)


def year_rows(year, pass_rets, fail_rets, extra=()):
    return [(sig(year, r), 'pass') for r in pass_rets] + [(sig(year, r), 'fail') for r in fail_rets] + list(extra)


GOOD = ([5] * 7 + [-2] * 3, [5] * 4 + [-2] * 6)   # pass: 70% wins avg +2.9; fail: 40% wins avg +0.8
BAD = (GOOD[1], GOOD[0])


def test_year_qualifies_only_with_ten_each_and_quarter_open():
    nine = score_check(year_rows(2020, GOOD[0][:9], GOOD[1]))
    assert nine['years'][0]['qualifies'] is False
    opened = [(sig(2020, None, 'open'), 'pass')] * 9      # 9 of 29 still open = 31%
    crowded = score_check(year_rows(2020, *GOOD, extra=opened))
    assert crowded['years'][0]['open_share'] == pytest.approx(9 / 29, abs=1e-4)
    assert crowded['years'][0]['qualifies'] is False


def test_helped_needs_both_win_rate_and_return():
    # pass wins more often (60% vs 50%) but makes less on average (+0.1 vs +2.0)
    rows = year_rows(2020, [1] * 6 + [-1.2] * 4, [6] * 5 + [-2] * 5)
    year = score_check(rows)['years'][0]
    assert year['qualifies'] is True and year['helped'] is False


@pytest.mark.parametrize('years,verdict', [
    ([GOOD, BAD, GOOD, GOOD, GOOD], 'Helped'),     # 4 of 5, both halves pass > fail
    ([BAD] * 4 + [GOOD], 'Did not help'),
    ([GOOD] * 3, 'Too few cases'),
    ([GOOD, BAD, GOOD, BAD, GOOD], 'Mixed'),       # 3 of 5
])
def test_verdict_rules(years, verdict):
    rows = [r for i, (p, f) in enumerate(years) for r in year_rows(2015 + i, p, f)]
    assert score_check(rows)['verdict'] == verdict


def test_later_half_losing_blocks_helped():
    huge_loss = ([-30] * 3 + [5] * 7, [5] * 4 + [-2] * 6)   # pass wins more but avg -5.5 < fail +0.8
    rows = [r for i, (p, f) in enumerate([GOOD] * 4 + [huge_loss]) for r in year_rows(2015 + i, p, f)]
    out = score_check(rows)
    assert out['helped_years'] == 4 and out['halves']['later'] is False
    assert out['verdict'] == 'Mixed'


def test_unknown_never_votes():
    rows = year_rows(2020, *GOOD, extra=[(sig(2020, -50), 'unknown')] * 20)
    out = score_check(rows)
    assert out['groups']['unknown']['n'] == 20
    assert out['years'][0]['pass']['avg_return'] == pytest.approx(2.9)


def test_pe_thirds_per_year_and_loss_making():
    items = [(0, 2020, 10.0, False), (1, 2020, 20.0, False), (2, 2020, 30.0, False),
             (3, 2020, None, True), (4, 2020, None, None), (5, 2021, 50.0, False)]
    assert pe_groups(items) == {0: 'cheap', 1: 'middle', 2: 'expensive', 3: 'loss_making', 4: 'unknown', 5: 'cheap'}


def test_result_is_json_safe_with_numpy_returns():
    import json
    import numpy as np
    years = [GOOD, BAD, GOOD, GOOD, GOOD]       # the BAD year makes the win-rate comparison False
    rows = [(sig(2015 + i, np.float64(r)), g) for i, (p, f) in enumerate(years)
            for g, rets in (('pass', p), ('fail', f)) for r in rets]
    json.dumps(score_check(rows))
