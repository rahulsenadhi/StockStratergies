"""Momentum Edge: does buying BEFORE the 52-week-high breakout win more and lose less?

  .venv/Scripts/python.exe research_prebreakout.py     # writes prebreakout_research.json

An "approach" event for a distance X (1..15%): on day T the stock passes the strategy's trend
and setup checks (F1-F6, the dip-and-recovery pattern, the market filter) and its close moves up
to within X% of its 52-week high (yesterday's 52-week high, closes only) without breaking it.
Bought at the next open. Each event is followed for 60 trading days:
  reached     the close went above that 52-week high (the breakout the strategy waits for)
  safe        reached it before the close fell 5% / 8% below the buy price
  worst drop  lowest close before reaching the high (or in 60 days)
  quick trade sell on the breakout close, or on an 8% fall (close), or after 60 days
  own exits   hold with the strategy's exits (15% stop on the close, 220-day line break next open)
Baseline: the strategy's own breakout buys (current rules) with the same measures.

Values on day T use only data up to T. Returns are after charges and slippage. Run by hand.
"""
from __future__ import annotations

import json
import math
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

from core import factor_signals as fs
from core import sell_rules as sr
from research_factors import _costs

ROOT = Path(__file__).resolve().parent
OUT = ROOT / 'prebreakout_research.json'
DISTANCES = (1, 2, 3, 4, 5, 6, 8, 10, 15)
BANDS = ((0, 2), (2, 4), (4, 6), (6, 8), (8, 10), (10, 15))
HORIZON = 60
COOLDOWN = 20                      # one event per stock and distance within 20 trading days
SAFE_FALLS = (5, 8)
QUICK_STOP = 8.0
BIG_LOSS_PCT = -15.0
SPLIT = date(2022, 1, 1)
MIN_GROUP = 25


def setup_mask(ind: pd.DataFrame, cfg: dict) -> np.ndarray:
    """F1-F6 of momentum_edge_backtest (same as _entry_eligibility without volume and breakout)."""
    def num(k: str) -> np.ndarray:
        return ind[k].to_numpy(dtype=float)
    c, s50, s150, e, low = num('close'), num('sma50'), num('sma150'), num('ema220'), num('low52w')
    chop = num('choppiness_s')
    dip = ind['had_ema_dip_s'].to_numpy().astype(bool) if 'had_ema_dip_s' in ind else np.zeros(len(c), bool)
    with np.errstate(invalid='ignore'):
        ok = ~(np.isnan(s50) | np.isnan(s150) | np.isnan(e) | np.isnan(low) | np.isnan(c))
        ok &= (s150 > e) & (c > s50) & (s50 > s150) & (c >= cfg['min_price_vs_low'] * low) & dip
        ok &= ~((~np.isnan(chop)) & (chop > cfg['choppiness_threshold']))
    return ok


def follow(o: np.ndarray, c: np.ndarray, e: np.ndarray, i: int, level: float, costs, stop_pct: float) -> dict | None:
    """Outcomes of a buy at the open after bar i (None when there is no next bar)."""
    j0 = i + 1
    if j0 >= len(c):
        return None
    entry = c[j0] if math.isnan(o[j0]) else o[j0]
    if not entry > 0:
        return None
    end = min(j0 + HORIZON, len(c))
    path = c[j0:end]
    above = np.where(path > level)[0]
    reach = int(above[0]) if len(above) else None
    upto = path[:reach + 1] if reach is not None else path
    worst = float(np.nanmin(upto) / entry - 1) * 100
    out = {'entry': float(entry), 'reached': reach is not None, 'days_to_reach': reach,
           'worst_before': worst, 'complete': end - j0 == HORIZON or reach is not None,
           'gap_to_high': (level / entry - 1) * 100}
    for f in SAFE_FALLS:
        falls = np.where(path <= entry * (1 - f / 100))[0]
        out[f'safe_{f}'] = reach is not None and (not len(falls) or falls[0] > reach)
    # quick trade: breakout close, 8% fall on the close, or the last day
    stop_hit = np.where(path <= entry * (1 - QUICK_STOP / 100))[0]
    events = [(reach, 'reach')] if reach is not None else []
    if len(stop_hit):
        events.append((int(stop_hit[0]), 'stop'))
    k, why = min(events) if events else (len(path) - 1, 'time')
    out['quick_ret'] = sr.net_return(entry, float(path[k]), costs)
    out['quick_why'] = why
    out['own_ret'] = own_exits(o, c, e, j0, entry, costs, stop_pct)
    return out


def own_exits(o, c, e, j0: int, entry: float, costs, stop_pct: float) -> float | None:
    """Strategy exits as core.factor_signals: stop on the close; a close under the 220-day line sells next open."""
    for j in range(j0, len(c)):
        if c[j] < entry * (1 - stop_pct):
            return sr.net_return(entry, float(c[j]), costs)
        if c[j] < e[j]:
            if j + 1 >= len(c):
                return None
            px = c[j + 1] if math.isnan(o[j + 1]) else o[j + 1]
            return sr.net_return(entry, float(px), costs)
    return None                                     # still open


def ticker_events(ticker: str, ind: pd.DataFrame, cfg: dict, bull: dict, costs) -> list[dict]:
    first = fs._first_valid_date(ind, cfg)
    if first is None:
        return []
    o, c, e = (ind[k].to_numpy(dtype=float) for k in ('open', 'close', 'ema220'))
    h = ind['high52w_s'].to_numpy(dtype=float)
    ath = ind['ath_prev'].to_numpy(dtype=float)
    vol = ind['volatility_20d'].to_numpy(dtype=float) if 'volatility_20d' in ind else np.full(len(c), np.nan)
    with np.errstate(invalid='ignore', divide='ignore'):
        dist = (c / h - 1) * 100
    ok = setup_mask(ind, cfg) & (ind.index >= first) & np.array([bull.get(d, True) for d in ind.index])
    out = []
    for x in DISTANCES:
        last = -10 ** 9
        for i in np.where(ok[1:] & (dist[1:] >= -x) & (dist[1:] <= 0) & (dist[:-1] < -x))[0] + 1:
            if i - last < COOLDOWN:
                continue
            r = follow(o, c, e, i, float(h[i]), costs, cfg['stop_loss_pct'])
            if r is None:
                continue
            last = i
            out.append({'ticker': ticker, 'day': ind.index[i].date(), 'x': x, 'dist': float(dist[i]),
                        'high_is_ath': bool(h[i] >= ath[i] * 0.999), 'vol20': float(vol[i]), **r})
    return out


def breakout_events(signals, indicators, costs, cfg) -> list[dict]:
    """The strategy's own buys with the same measures (level = the 52-week high it broke)."""
    out = []
    for s in signals:
        ind = indicators[s.ticker]
        i = ind.index.get_loc(pd.Timestamp(s.signal_date))
        o, c, e = (ind[k].to_numpy(dtype=float) for k in ('open', 'close', 'ema220'))
        r = follow(o, c, e, i, float(ind['high52w_s'].iloc[i]), costs, cfg['stop_loss_pct'])
        if r is not None:
            out.append({'ticker': s.ticker, 'day': s.signal_date, **r, 'own_ret': s.net_return_pct})
    return out


def summary(df: pd.DataFrame) -> dict:
    own = df['own_ret'].dropna()
    done = df[df['complete']]
    q = df['quick_ret'].dropna()
    res = {'n': int(len(df))}
    if len(done):
        res.update({'reached_pct': round(done['reached'].mean() * 100, 1),
                    'safe5_pct': round(done['safe_5'].mean() * 100, 1),
                    'safe8_pct': round(done['safe_8'].mean() * 100, 1),
                    'worst_drop_median': round(done['worst_before'].median(), 1),
                    'worst_drop_p25': round(done['worst_before'].quantile(0.25), 1),
                    'days_to_reach_median': (round(float(done.loc[done['reached'], 'days_to_reach'].median()), 0)
                                             if done['reached'].any() else None)})
    if len(q):
        res.update({'quick_win_pct': round((q > 0).mean() * 100, 1), 'quick_avg': round(q.mean(), 2)})
    if len(own):
        losses = own[own <= 0]
        res.update({'own_n': int(len(own)), 'own_win_pct': round((own > 0).mean() * 100, 1),
                    'own_avg': round(own.mean(), 2), 'own_median': round(own.median(), 2),
                    'own_avg_loss': round(losses.mean(), 2) if len(losses) else 0.0,
                    'own_big_loss_pct': round((own <= BIG_LOSS_PCT).mean() * 100, 1)})
    return res


def halves(df: pd.DataFrame) -> dict:
    early, late = df[df['day'] < SPLIT], df[df['day'] >= SPLIT]
    return {'early': summary(early) if len(early) >= MIN_GROUP else {'n': int(len(early))},
            'late': summary(late) if len(late) >= MIN_GROUP else {'n': int(len(late))}}


def report(pre: pd.DataFrame, brk: pd.DataFrame) -> dict:
    rep = {'baseline_breakout': {**summary(brk), **halves(brk)}, 'by_distance': [], 'by_band': [],
           'by_band_not_ath': [], 'by_band_calm': []}
    for x in DISTANCES:
        g = pre[pre['x'] == x]
        rep['by_distance'].append({'within_pct': x, **summary(g), **halves(g)})
    full = pre.drop_duplicates(['ticker', 'day'])     # an event day is counted once in the bands
    for lo, hi in BANDS:
        g = full[(full['dist'] < -lo) & (full['dist'] >= -hi)] if lo else full[full['dist'] >= -hi]
        rep['by_band'].append({'band': f'{lo}-{hi}% below', **summary(g), **halves(g)})
        rep['by_band_not_ath'].append({'band': f'{lo}-{hi}% below', **summary(g[~g['high_is_ath']])})
        rep['by_band_calm'].append({'band': f'{lo}-{hi}% below', **summary(g[g['vol20'] <= 0.55])})
    return rep


def _clean(o):
    if isinstance(o, dict):
        return {k: _clean(v) for k, v in o.items()}
    if isinstance(o, list):
        return [_clean(v) for v in o]
    if isinstance(o, (np.floating, np.integer)):
        return _clean(o.item())
    if isinstance(o, float) and not math.isfinite(o):
        return None
    return o


def main() -> int:
    costs = _costs()
    indicators, regime, cfg = fs.load_momentum_inputs()
    dates = sorted(set(d for ind in indicators.values() for d in ind.index))
    bull = fs._bull_by_date(regime, dates, cfg)
    rows = []
    for k, (t, ind) in enumerate(sorted(indicators.items())):
        rows += ticker_events(t, ind, cfg, bull, costs)
        if k % 200 == 0:
            print(f'{k}/{len(indicators)} stocks, {len(rows)} events', flush=True)
    pre = pd.DataFrame(rows)
    signals = fs.momentum_signals(indicators, regime, cfg, costs)
    brk = pd.DataFrame(breakout_events(signals, indicators, costs, cfg))
    rep = report(pre, brk)
    rep['generated'] = date.today().isoformat()
    rep['notes'] = ['Per event, not a cash-limited portfolio; events overlap across distances.',
                    "Uses today's list of liquid stocks for every past year (faded stocks are missing).",
                    f'Early = before {SPLIT}, late = from {SPLIT}.']
    OUT.write_text(json.dumps(_clean(rep), indent=1, default=str), encoding='utf-8')
    pre.to_parquet(ROOT / 'prebreakout_events.parquet', index=False)
    print(json.dumps(_clean({'baseline': rep['baseline_breakout'], 'bands': rep['by_band']}), indent=1, default=str))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
