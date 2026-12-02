"""Momentum Edge: which way of buying before the breakout gives more profit and smaller losses?

  .venv/Scripts/python.exe research_prebreakout_variants.py          # writes prebreakout_variants.json
  .venv/Scripts/python.exe research_prebreakout_variants.py --check  # engine vs run_backtest, no charges

A copy of momentum_edge_backtest.run_backtest's day loop (same order: queued exits and entries at
the open, mark to market, stop / 220-day-line checks at the close, market filter, ranked entries)
with extra options per variant:
  entry       'breakout' (live rule) | 'early_or_breakout' (close 0..X% below the 52-week high,
              that high below the all-time high, 20-day volatility <= 55%, or the live breakout)
  first_frac  part of the Rs 1 lakh slot bought on an early entry (rest added at the next open
              after the close goes above the 52-week high); breakout entries buy the full slot
  pre_stop    stop below the first buy price until the breakout (then the normal 15% stop)
  time_limit  sell at the next open if no breakout within this many trading days
Charges and slippage (research_factors._costs) are paid on every buy and sell.

Decision rule, fixed before the results: highest yearly return / worst fall, and it must beat the
live rule in both halves of the years and have fewer 15%+ losses.
"""
from __future__ import annotations

import argparse
import json
from dataclasses import asdict, dataclass
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

import momentum_edge_backtest as meb
from core import factor_signals as fs
from research_factors import _costs
from research_prebreakout_portfolio import early_mask

ROOT = Path(__file__).resolve().parent
OUT = ROOT / 'prebreakout_variants.json'
SPLIT = pd.Timestamp('2022-01-01')
BIG_LOSS_PCT = -15.0


@dataclass(frozen=True)
class Variant:
    name: str
    entry: str = 'breakout'
    within: float = 4.0
    first_frac: float = 1.0
    pre_stop: float | None = None
    time_limit: int | None = None


VARIANTS = [
    Variant('live rule (breakout)'),
    Variant('early 2% or breakout', 'early_or_breakout', 2),
    Variant('early 4% or breakout', 'early_or_breakout', 4),
    Variant('half at 3%, rest at breakout', 'early_or_breakout', 3, 0.5),
    Variant('half at 4%, rest at breakout', 'early_or_breakout', 4, 0.5),
    Variant('early 4%, 6% stop until breakout', 'early_or_breakout', 4, 1.0, 0.06),
    Variant('early 4%, 8% stop until breakout', 'early_or_breakout', 4, 1.0, 0.08),
    Variant('early 4%, sell if no breakout in 20 days', 'early_or_breakout', 4, 1.0, None, 20),
    Variant('early 2%, 6% stop until breakout', 'early_or_breakout', 2, 1.0, 0.06),
    Variant('half at 4%, 8% stop until breakout', 'early_or_breakout', 4, 0.5, 0.08),
    Variant('half at 4%, 6% stop, 20 days', 'early_or_breakout', 4, 0.5, 0.06, 20),
]


# ---------------------------------------------------------------- per-stock arrays (built once)

def prepare(indicators: dict, cfg: dict) -> dict:
    print('  first valid dates...', flush=True)
    data = {}
    for t, ind in indicators.items():
        first = fs._first_valid_date(ind, cfg)
        if first is None:
            continue
        k0 = ind.index.get_loc(first) + 1
        _, label, _ = meb._validate_seq_arrays(ind['close'].to_numpy(dtype=float)[:k0],
                                               ind['ema220'].to_numpy(dtype=float)[:k0], cfg)
        sc = {c: ind[c].to_numpy(dtype=float) for c in ('momentum_6m_s', 'ath_prev', 'close_s', 'vol_avg50_s')
              if c in ind.columns}
        sc['volume'] = ind['volume'].to_numpy(dtype=float)
        data[t] = {'pos': {d: i for i, d in enumerate(ind.index)}, 'first': first, 'label': label,
                   'o': ind['open'].to_numpy(dtype=float), 'c': ind['close'].to_numpy(dtype=float),
                   'e': ind['ema220'].to_numpy(dtype=float), 'h': ind['high52w_s'].to_numpy(dtype=float),
                   'live': meb._entry_eligibility(ind, cfg), 'early': {}, 'score': sc, 'ind': ind}
    return data


def early_for(data: dict, cfg: dict, within: float) -> None:
    for d in data.values():
        if within not in d['early']:
            d['early'][within] = early_mask(d['ind'], cfg, within)


# ---------------------------------------------------------------- simulation

def _fill(o: float, c: float) -> float:
    return c if np.isnan(o) else o


def simulate(v: Variant, data: dict, dates: list, bull: dict, cfg: dict, costs: tuple[float, float]) -> dict:
    buy_k, sell_k = 1 + costs[0] / 100, 1 - costs[1] / 100
    slot, max_pos, stop15 = cfg['max_position_value'], cfg['max_positions'], cfg['stop_loss_pct']
    cash = float(cfg['initial_capital'])
    positions: dict[str, dict] = {}
    queue: dict[str, dict] = {}
    trades, curve = [], []
    tickers = sorted(data)

    def close_pos(t: str, px: float, d, reason: str) -> None:
        nonlocal cash
        p = positions.pop(t)
        got = p['shares'] * px * sell_k
        cash += got
        trades.append({'ticker': t, 'entry': p['entry_date'], 'exit': d, 'kind': p['kind'],
                       'broke_out': p['broken'], 'reason': reason, 'pnl': (got / p['spent'] - 1) * 100})

    for i, d in enumerate(dates):
        for t in [t for t, p in positions.items() if p['exit_q']]:          # 1. queued exits at the open
            k = data[t]['pos'].get(d)
            if k is not None:
                close_pos(t, _fill(data[t]['o'][k], data[t]['c'][k]), d, positions[t]['exit_q'])
        for t, p in positions.items():                                         # 1b. queued adds at the open
            k = data[t]['pos'].get(d)
            if p['add_q'] and k is not None:
                px = _fill(data[t]['o'][k], data[t]['c'][k])
                n = int(min(slot - p['spent'] / buy_k, cash) // (px * buy_k)) if px > 0 else 0
                if n > 0:
                    cash -= n * px * buy_k
                    p['spent'] += n * px * buy_k
                    p['shares'] += n
                    p['avg'] = p['spent'] / buy_k / p['shares']
                p['add_q'] = False
        for t, q in list(queue.items()):                                       # 2. queued entries at the open
            del queue[t]
            k = data[t]['pos'].get(d)
            if k is None or len(positions) >= max_pos:
                continue
            px = _fill(data[t]['o'][k], data[t]['c'][k])
            frac = 1.0 if q['kind'] == 'breakout' else v.first_frac
            n = int(min(slot * frac, cash) // (px * buy_k)) if px > 0 else 0
            if n == 0:
                continue
            cash -= n * px * buy_k
            positions[t] = {'shares': n, 'spent': n * px * buy_k, 'first': px, 'avg': px, 'k0': k,
                            'level': q['level'], 'broken': q['kind'] == 'breakout', 'kind': q['kind'],
                            'entry_date': d, 'exit_q': None, 'add_q': False, 'last': px}
        value = 0.0                                                            # 3. mark to market
        for t, p in positions.items():
            k = data[t]['pos'].get(d)
            if k is not None and not np.isnan(data[t]['c'][k]):
                p['last'] = data[t]['c'][k]
            value += p['shares'] * p['last']
        curve.append((d, cash + value))
        for t in list(positions):                                              # 4. checks at the close
            p = positions[t]
            k = data[t]['pos'].get(d)
            if p['exit_q'] or k is None:
                continue
            c, e = data[t]['c'][k], data[t]['e'][k]
            if not p['broken'] and c > p['level']:
                p['broken'] = True
                p['add_q'] = p['shares'] * p['first'] < slot * 0.75
            stop = (p['first'] * (1 - v.pre_stop) if (not p['broken'] and v.pre_stop)
                    else p['avg'] * (1 - stop15))
            if c < stop:
                close_pos(t, c, d, 'stop')
            elif c < e:
                p['exit_q'] = '220 EMA Break'
            elif not p['broken'] and v.time_limit and k - p['k0'] >= v.time_limit:
                p['exit_q'] = 'no breakout in time'
        if not bull.get(d, True) or i >= len(dates) - 1:                      # 5. market filter
            continue
        slots = max_pos - len(positions) - len(queue)                         # 6. ranked entries
        if slots <= 0:
            continue
        cands, moms = [], []
        for t in tickers:
            if t in positions or t in queue:
                continue
            s = data[t]
            k = s['pos'].get(d)
            if k is None or d < s['first']:
                continue
            live = bool(s['live'][k])
            early = v.entry != 'breakout' and bool(s['early'][v.within][k])
            if not (live or early):
                continue
            row = {c: a[k] for c, a in s['score'].items()}
            moms.append(row.get('momentum_6m_s') or 0)
            cands.append((t, row, s['label'], 'breakout' if live else 'early', float(s['h'][k])))
        ranked = sorted(((meb.score_signal_v2(row, label, moms), t, kind, lvl) for t, row, label, kind, lvl in cands),
                        key=lambda x: -x[0])
        for _, t, kind, lvl in ranked[:slots]:
            queue[t] = {'kind': kind, 'level': lvl}
    return {'trades': trades, 'curve': curve}


# ---------------------------------------------------------------- report

def _cagr(eq: pd.Series) -> float | None:
    yrs = (eq.index[-1] - eq.index[0]).days / 365.25
    return round(((eq.iloc[-1] / eq.iloc[0]) ** (1 / yrs) - 1) * 100, 1) if yrs > 0.5 else None


def _stats(tr: list[dict]) -> dict:
    if not tr:
        return {'trades': 0}
    p = pd.Series([t['pnl'] for t in tr])
    lose = p[p <= 0]
    return {'trades': len(p), 'win_pct': round((p > 0).mean() * 100, 1), 'avg': round(p.mean(), 1),
            'avg_loss': round(lose.mean(), 1) if len(lose) else 0.0,
            'big_loss_pct': round((p <= BIG_LOSS_PCT).mean() * 100, 1), 'worst': round(p.min(), 1)}


def summarise(v: Variant, res: dict) -> dict:
    eq = pd.Series(dict(res['curve']))
    dd = float(((eq - eq.cummax()) / eq.cummax()).min() * 100)
    cagr = _cagr(eq)
    tr = res['trades']
    reasons = pd.Series([t['reason'] for t in tr]).value_counts().to_dict() if tr else {}
    return {**asdict(v), 'cagr': cagr, 'max_dd': round(dd, 1),
            'return_per_fall': round(cagr / abs(dd), 2) if cagr is not None and dd else None,
            **_stats(tr), 'exit_reasons': reasons,
            'early_years': {'cagr': _cagr(eq[eq.index < SPLIT]), **_stats([t for t in tr if t['entry'] < SPLIT])},
            'late_years': {'cagr': _cagr(eq[eq.index >= SPLIT]), **_stats([t for t in tr if t['entry'] >= SPLIT])}}


def pick(rows: list[dict]) -> str | None:
    base = rows[0]
    ok = [r for r in rows[1:]
          if r['early_years']['cagr'] > base['early_years']['cagr'] and r['late_years']['cagr'] > base['late_years']['cagr']
          and r['big_loss_pct'] < base['big_loss_pct']]
    return max(ok, key=lambda r: r['return_per_fall'])['name'] if ok else None


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--check', action='store_true')
    args = ap.parse_args(argv)
    cfg = meb.CFG
    ohlcv, mtimes = meb.load_ohlcv(cfg)
    regime = meb.build_regime_series(meb.load_benchmark(cfg), cfg)
    indicators = meb.load_indicators_parallel(ohlcv, mtimes, cfg)
    dates = sorted(set(d for ind in indicators.values() for d in ind.index))
    bull = fs._bull_by_date(regime, dates, cfg)
    data = prepare(indicators, cfg)
    check = summarise(VARIANTS[0], simulate(VARIANTS[0], data, dates, bull, cfg, (0.0, 0.0)))
    print('check vs run_backtest (no charges):', json.dumps({k: check[k] for k in ('cagr', 'max_dd', 'trades', 'win_pct')}),
          flush=True)
    if args.check:
        return 0
    costs = _costs()
    rows = []
    for v in VARIANTS:
        if v.entry != 'breakout':
            early_for(data, cfg, v.within)
        rows.append(summarise(v, simulate(v, data, dates, bull, cfg, costs)))
        print(json.dumps({k: rows[-1][k] for k in ('name', 'cagr', 'max_dd', 'return_per_fall', 'trades',
                                                   'win_pct', 'big_loss_pct')}), flush=True)
    OUT.write_text(json.dumps({'generated': date.today().isoformat(), 'costs_pct': costs, 'engine_check': check,
                               'results': rows, 'winner': pick(rows)}, indent=1, default=str), encoding='utf-8')
    print('winner:', pick(rows))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
