"""Compare signals that pass a check with those that fail it, and give a fixed-rule verdict.

Rules are fixed in advance (docs/superpowers/specs/2026-11-26-factor-research-design.md):
a year votes with >= 10 closed pass and >= 10 closed fail signals and <= 25% still open;
it "helped" when pass beats fail on both win rate and average return.
"""
from __future__ import annotations

import bisect
import math
import statistics
from collections import defaultdict

from core.factor_signals import Signal

MIN_EACH = 10
MAX_OPEN_SHARE = 0.25
MIN_YEARS = 4
HELPED_SHARE = 0.7
NOT_HELPED_SHARE = 0.3


def _stats(signals: list[Signal]) -> dict:
    # float(): returns may be numpy numbers, whose comparisons would leak numpy bools into the JSON
    rets = [float(s.net_return_pct) for s in signals if s.status == 'closed' and s.net_return_pct is not None]
    return {'n': len(signals), 'open': sum(s.status == 'open' for s in signals), 'closed': len(rets),
            'win_rate': round(sum(r > 0 for r in rets) / len(rets), 4) if rets else None,
            'avg_return': round(statistics.fmean(rets), 4) if rets else None,
            'median_return': round(statistics.median(rets), 4) if rets else None}


def _beats(a: dict, b: dict, key: str) -> bool:
    return bool(a[key] is not None and b[key] is not None and a[key] > b[key])


def _half(years: list[int], by_year: dict, pass_group: str, fail_group: str) -> bool | None:
    if not years:
        return None
    p = _stats([s for y in years for s in by_year[y][pass_group]])
    f = _stats([s for y in years for s in by_year[y][fail_group]])
    return _beats(p, f, 'avg_return')


def _verdict(helped: int, qualifying: int, halves: dict) -> str:
    if qualifying < MIN_YEARS:
        return 'Too few cases'
    share = helped / qualifying
    if share >= HELPED_SHARE and halves['earlier'] and halves['later']:
        return 'Helped'
    if share <= NOT_HELPED_SHARE:
        return 'Did not help'
    return 'Mixed'


def score_check(rows: list[tuple[Signal, str]], pass_group: str = 'pass', fail_group: str = 'fail') -> dict:
    groups: dict[str, list[Signal]] = defaultdict(list)
    by_year: dict[int, dict[str, list[Signal]]] = defaultdict(lambda: defaultdict(list))
    for s, group in rows:
        groups[group].append(s)
        by_year[s.signal_date.year][group].append(s)
    years_out, qualifying = [], []
    for year in sorted(by_year):
        g = by_year[year]
        total = sum(len(v) for v in g.values())
        open_share = sum(s.status == 'open' for v in g.values() for s in v) / total
        p, f = _stats(g[pass_group]), _stats(g[fail_group])
        qualifies = p['closed'] >= MIN_EACH and f['closed'] >= MIN_EACH and open_share <= MAX_OPEN_SHARE
        helped = qualifies and _beats(p, f, 'win_rate') and _beats(p, f, 'avg_return')
        years_out.append({'year': year, 'qualifies': qualifies, 'helped': helped, 'pass': p, 'fail': f,
                          'open_share': round(open_share, 4)})
        if qualifies:
            qualifying.append(year)
    split = math.ceil(len(qualifying) / 2)
    halves = {'earlier': _half(qualifying[:split], by_year, pass_group, fail_group),
              'later': _half(qualifying[split:], by_year, pass_group, fail_group)}
    helped_years = sum(y['helped'] for y in years_out)
    verdict = _verdict(helped_years, len(qualifying), halves)
    return {'groups': {name: _stats(v) for name, v in sorted(groups.items())}, 'years': years_out,
            'halves': halves, 'helped_years': helped_years, 'qualifying_years': len(qualifying),
            'verdict': verdict, 'verdict_text': f'{verdict}: helped in {helped_years} of {len(qualifying)} years'}


def pe_groups(items: list[tuple[int, int, float | None, bool | None]]) -> dict[int, str]:
    """(signal index, year, P/E, loss-making) -> cheap / middle / expensive thirds within each year."""
    out: dict[int, str] = {}
    by_year: dict[int, list[float]] = defaultdict(list)
    for idx, year, pe, loss in items:
        if loss:
            out[idx] = 'loss_making'
        elif pe is None or not math.isfinite(pe) or pe <= 0:
            out[idx] = 'unknown'
        else:
            by_year[year].append(pe)
    ordered = {year: sorted(v) for year, v in by_year.items()}
    for idx, year, pe, loss in items:
        if idx in out:
            continue
        values = ordered[year]
        rank = bisect.bisect_left(values, pe)          # ties go to the lower third
        n = len(values)
        out[idx] = 'cheap' if rank < n / 3 else 'middle' if rank < 2 * n / 3 else 'expensive'
    return out
