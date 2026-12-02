"""Entry-filter research for Momentum Edge and PEAD: which past signals won more and lost less?

  .venv/Scripts/python.exe research_edge_filters.py     # writes edge_filter_research.json

Every past signal is tagged with values known on its signal day (no later data):
  momentum   3/6/12-month return, return vs Nifty, distance above the 220-day average
  volume     breakout-day volume vs 50-day average, quiet volume before the breakout,
             daily traded value
  size       market cap (price x shares from company reports), large / mid / small
  valuation  P/E and P/B from the latest yearly report before the signal
  financials quality count (8 checks), sales grew, profit grew
  market     Nifty 3-month return and distance from its 1-year high
  PEAD only  surprise size, the price move from the day before the result to the buy price,
             result-day volume, EPS growth over the same quarter last year, previous surprise

Each value is split into five equal groups (or its own categories) and every group shows
win rate, average and median return, average loss of the losing trades and the share of
big losses. A group counts as reliable only when it beats the average in both halves of
the years. Then a simple rule search picks up to three filters on the early years and
checks them on the later years it never saw.

Run by hand; reads only saved data. Returns are after charges and slippage.
"""
from __future__ import annotations

import argparse
import json
import math
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

from core.factor_checks import _shares, evaluate, price_to_book
from core.fundamentals_store import DEFAULT_ROOT, as_of_many

ROOT = Path(__file__).resolve().parent
OUT = ROOT / 'edge_filter_research.json'
EVENTS = ROOT / 'pead_data' / 'events.parquet'
PRICES = ROOT / 'data' / 'nse_bse'
NIFTY_FILE = PRICES / '^NSEI.csv'
HOLD_TD = 60                       # PEAD holding period in trading days
BIG_LOSS_PCT = -15.0
STOPS = (0.08, 0.10, 0.12, 0.15)
# Size cut-offs near the 2024 AMFI lists (Nifty ~24,000); scaled by the Nifty level on each day
LARGE_CR, MID_CR, NIFTY_REF = 100_000, 33_000, 24_000
MIN_GROUP = 25
SPLIT = {'momentum_edge': date(2022, 1, 1), 'pead': date(2024, 1, 1)}
LIMITS = [
    'Many values were tested on the same signals, so some groups look good by luck. '
    'Trust a filter only when it held in both halves of the years and in the later years it never saw.',
    'Company-report dates are estimates (filing deadlines); market cap uses shares from the yearly report.',
    'Momentum Edge uses today\'s list of liquid stocks for every past year (stocks that faded away are missing).',
    'Returns are per signal, not a cash-limited portfolio.',
]


# ---------------------------------------------------------------- shared helpers

def _ret(a: float, b: float) -> float:
    return a / b - 1 if b and b > 0 and not math.isnan(a) and not math.isnan(b) else math.nan


def load_nifty() -> pd.DataFrame:
    df = pd.read_csv(NIFTY_FILE, index_col=0, parse_dates=True).sort_index()
    c = df['Close']
    return pd.DataFrame({'close': c, 'ret63': c.pct_change(63), 'ret126': c.pct_change(126),
                         'from_high': c / c.rolling(252, min_periods=60).max() - 1,
                         'above200': c > c.rolling(200).mean()})


def nifty_on(nifty: pd.DataFrame, day: date) -> pd.Series:
    pos = nifty.index.searchsorted(pd.Timestamp(day), side='right') - 1
    return nifty.iloc[max(pos, 0)]


def cap_group(mcap_cr: float | None, nifty_close: float) -> str:
    if mcap_cr is None or math.isnan(mcap_cr):
        return 'unknown'
    scale = nifty_close / NIFTY_REF
    return 'large' if mcap_cr >= LARGE_CR * scale else 'mid' if mcap_cr >= MID_CR * scale else 'small'


def company_values(rows: list[tuple[str, date, float]], snapshot_id: str) -> dict[tuple[str, date], dict]:
    """(ticker, day, close) -> P/E, P/B, market cap and report checks as of that day."""
    by_ticker: dict[str, set] = {}
    for tk, d, _ in rows:
        by_ticker.setdefault(tk, set()).add(d)
    snaps = {}
    for tk, days in by_ticker.items():
        try:
            snaps[tk] = as_of_many(tk, sorted(days), mode='estimated', snapshot_id=snapshot_id, root=DEFAULT_ROOT)
        except (ValueError, OSError):
            snaps[tk] = {}
    out = {}
    for tk, d, close in rows:
        snap = snaps.get(tk, {}).get(d)
        out[(tk, d)] = _values_from(snap, close) if snap is not None else {}
    return out


def _values_from(snap, close: float) -> dict:
    r = evaluate(snap, close)
    v = r.values
    pb, _ = price_to_book(v, close)
    shares = None
    if None not in (v.get('equity_capital'), v.get('profit'), v.get('eps')) and abs(v['eps']) >= 1:
        shares = _shares(v['equity_capital'], v['profit'], v['eps'])
    return {'pe': r.pe if r.pe is not None else (-1.0 if r.loss_making else None), 'pb': pb,
            'mcap_cr': close * shares if shares else None,
            'quality': r.outcomes.get('quality_count', 'unknown'),
            'sales_grew': r.outcomes.get('sales_grew', 'unknown'),
            'profit_grew': r.outcomes.get('profit_grew', 'unknown')}


# ---------------------------------------------------------------- group statistics

def stats(r: pd.Series) -> dict:
    r = r.dropna()
    if r.empty:
        return {'n': 0}
    losers = r[r < 0]
    return {'n': int(len(r)), 'win_rate': round(float((r > 0).mean()), 3),
            'avg': round(float(r.mean()), 2), 'median': round(float(r.median()), 2),
            'avg_loss': round(float(losers.mean()), 2) if len(losers) else 0.0,
            'big_loss_share': round(float((r <= BIG_LOSS_PCT).mean()), 3),
            'profit_factor': round(float(r[r > 0].sum() / -losers.sum()), 2) if len(losers) else None}


def _labels(s: pd.Series) -> pd.Series:
    if not pd.api.types.is_numeric_dtype(s) or s.dropna().nunique() < 5:
        return s.astype(str)
    valid = s.dropna()
    q = pd.qcut(valid, 5, duplicates='drop')
    labels = pd.Series('unknown', index=s.index, dtype=object)
    labels.loc[valid.index] = [f'{iv.left:.3g} to {iv.right:.3g}' for iv in q]
    return labels


def _reliable(row: dict, e: dict, l_: dict, base: dict, base_e: dict, base_l: dict, better: bool) -> bool:
    if row['n'] < MIN_GROUP or e.get('n', 0) < 8 or l_.get('n', 0) < 8:
        return False
    if better:
        return e['win_rate'] > base_e['win_rate'] and l_['win_rate'] > base_l['win_rate'] and row['avg'] >= base['avg']
    return e['win_rate'] < base_e['win_rate'] and l_['win_rate'] < base_l['win_rate'] and row['avg'] < base['avg']


def group_table(df: pd.DataFrame, col: str, split: date) -> list[dict]:
    """Five equal groups for numbers, own categories for labels; each with both halves."""
    labels = _labels(df[col])
    early = df['day'] < split
    base, base_e, base_l = stats(df['ret']), stats(df.loc[early, 'ret']), stats(df.loc[~early, 'ret'])
    rows = []
    for lab in _ordered(labels):
        m = labels == lab
        row = {'group': lab, **stats(df.loc[m, 'ret'])}
        e, l_ = stats(df.loc[m & early, 'ret']), stats(df.loc[m & ~early, 'ret'])
        row['early_win'], row['late_win'] = e.get('win_rate'), l_.get('win_rate')
        row['reliable_better'] = _reliable(row, e, l_, base, base_e, base_l, True)
        row['reliable_worse'] = _reliable(row, e, l_, base, base_e, base_l, False)
        rows.append(row)
    return rows


def _ordered(labels: pd.Series) -> list[str]:
    def key(lab: str):
        try:
            return (0, float(lab.split(' to ')[0]))
        except ValueError:
            return (1, lab)
    return sorted(labels.unique(), key=key)


# ---------------------------------------------------------------- rule search (train early, test late)

def candidate_filters(train: pd.DataFrame, numeric: list[str], labels: list[str]) -> list[tuple]:
    out = []
    for col in numeric:
        v = train[col].dropna()
        if len(v) < 50:
            continue
        for q in (0.2, 0.4, 0.6, 0.8):
            t = float(v.quantile(q))
            out.append((f'{col} >= {t:.3g}', lambda d, c=col, t=t: d[c] >= t))
            out.append((f'{col} <= {t:.3g}', lambda d, c=col, t=t: d[c] <= t))
    for col in labels:
        for lab in train[col].astype(str).unique():
            out.append((f'{col} = {lab}', lambda d, c=col, x=lab: d[c].astype(str) == x))
            out.append((f'{col} not {lab}', lambda d, c=col, x=lab: d[c].astype(str) != x))
    return out


def search_rule(df: pd.DataFrame, split: date, numeric: list[str], labels: list[str],
                min_keep: float = 0.35, steps: int = 3) -> dict:
    """Greedy: add the filter that raises the early-years win rate most without lowering the
    average return or keeping fewer than min_keep of the early signals."""
    train, test = df[df['day'] < split], df[df['day'] >= split]
    cands = candidate_filters(train, numeric, labels)
    chosen: list[str] = []
    mask_tr = pd.Series(True, index=train.index)
    mask_te = pd.Series(True, index=test.index)
    base_avg = stats(train['ret'])['avg']
    for _ in range(steps):
        cur = stats(train.loc[mask_tr, 'ret'])['win_rate']
        best = None
        for name, fn in cands:
            m = mask_tr & fn(train).fillna(False)
            if name in chosen or m.sum() < max(min_keep * len(train), 40):
                continue
            s = stats(train.loc[m, 'ret'])
            if s['avg'] >= base_avg and s['win_rate'] > cur + 0.01 and (best is None or s['win_rate'] > best[2]):
                best = (name, fn, s['win_rate'])
        if best is None:
            break
        chosen.append(best[0])
        mask_tr &= best[1](train).fillna(False)
        mask_te &= best[1](test).fillna(False)
    return {'filters': chosen, 'early_years': {'all': stats(train['ret']), 'kept': stats(train.loc[mask_tr, 'ret'])},
            'later_years_unseen': {'all': stats(test['ret']), 'kept': stats(test.loc[mask_te, 'ret'])}}


# ---------------------------------------------------------------- Momentum Edge

def momentum_frame(snapshot_id: str) -> pd.DataFrame:
    from core import factor_signals as fs
    from research_factors import _costs
    indicators, regime, cfg = fs.load_momentum_inputs()
    signals = [s for s in fs.momentum_signals(indicators, regime, cfg, _costs()) if s.status == 'closed']
    nifty = load_nifty()
    rows = [_momentum_row(s, indicators[s.ticker], nifty) for s in signals]
    df = pd.DataFrame(rows)
    comp = company_values([(r['ticker'], r['day'], r['close']) for r in rows], snapshot_id)
    return _add_company(df, comp)


def _momentum_row(s, ind: pd.DataFrame, nifty: pd.DataFrame) -> dict:
    i = ind.index.get_loc(pd.Timestamp(s.signal_date))
    c, v, e = (ind[k].to_numpy(dtype=float) for k in ('close', 'volume', 'ema220'))

    def back(n: int) -> float:
        return _ret(c[i], c[i - n]) if i >= n else math.nan
    below = np.where(c[:i] < e[:i])[0]
    rets = np.diff(np.log(c[max(i - 20, 0):i + 1]))
    nf = nifty_on(nifty, s.signal_date)
    avg50 = float(np.nanmean(v[max(i - 50, 0):i])) if i > 0 else math.nan
    return {'ticker': s.ticker, 'day': s.signal_date, 'close': float(c[i]), 'ret': s.net_return_pct,
            'hold_days': (s.exit_date - s.entry_date).days, 'exit_reason': s.reason,
            'mom_3m': back(63), 'mom_6m': back(126), 'mom_12m': back(252),
            'vs_nifty_6m': back(126) - float(nf['ret126']), 'above_ema220': _ret(c[i], e[i]),
            'from_52w_low': _ret(c[i], float(np.nanmin(c[max(i - 251, 0):i + 1]))),
            'days_since_below_ema': float(i - below[-1]) if len(below) else math.nan,
            'volatility_20d': float(np.std(rets) * math.sqrt(252)) if len(rets) > 5 else math.nan,
            'breakout_volume_x': v[i] / avg50 if avg50 else math.nan,
            'quiet_volume_before': float(np.nanmean(v[max(i - 10, 0):i])) / avg50 if avg50 else math.nan,
            'traded_value_cr': float(np.nanmedian(c[max(i - 50, 0):i] * v[max(i - 50, 0):i])) / 1e7,
            'entry_gap': _ret(s.entry_price, c[i]), 'entry_type': str(ind['entry_type'].iloc[i]),
            'nifty_3m': float(nf['ret63']), 'nifty_from_high': float(nf['from_high']),
            'nifty_close': float(nf['close'])}


def _add_company(df: pd.DataFrame, comp: dict) -> pd.DataFrame:
    keys = list(zip(df['ticker'], df['day']))
    out = df.copy()
    for col in ('pe', 'pb', 'mcap_cr'):
        out[col] = pd.to_numeric(pd.Series([comp.get(k, {}).get(col) for k in keys], index=df.index), errors='coerce')
    for col in ('quality', 'sales_grew', 'profit_grew'):
        out[col] = [comp.get(k, {}).get(col) or 'unknown' for k in keys]
    out['size'] = [cap_group(m, n) for m, n in zip(out['mcap_cr'], out['nifty_close'])]
    return out


MOMENTUM_NUMERIC = ['mom_3m', 'mom_6m', 'mom_12m', 'vs_nifty_6m', 'above_ema220', 'from_52w_low',
                    'days_since_below_ema', 'volatility_20d', 'breakout_volume_x', 'quiet_volume_before',
                    'traded_value_cr', 'entry_gap', 'nifty_3m', 'nifty_from_high', 'pe', 'pb', 'mcap_cr']
MOMENTUM_LABELS = ['size', 'quality', 'sales_grew', 'profit_grew', 'entry_type']


# ---------------------------------------------------------------- PEAD

def pead_frame(snapshot_id: str, costs: tuple[float, float]) -> pd.DataFrame:
    from core.data_io import load_ohlcv
    from core.sell_rules import net_return
    ev = pd.read_parquet(EVENTS)
    ev['result_date'] = pd.to_datetime(ev['result_date']).dt.date
    ev = ev.sort_values(['ticker', 'result_date']).reset_index(drop=True)
    ev['prev_decile'] = ev.groupby('ticker')['sue_decile'].shift(1)
    ev['next_result'] = ev.groupby('ticker')['result_date'].shift(-1)
    ohlcv, _ = load_ohlcv(str(PRICES), whitelist=set(ev['ticker']))
    nifty = load_nifty()
    rows = [row for r in ev.itertuples(index=False) if r.ticker in ohlcv
            for row in [_pead_row(r, ohlcv[r.ticker], nifty, costs, net_return)] if row]
    df = pd.DataFrame(rows)
    top = df[df['sue_decile'] >= 9]
    comp = company_values(list(zip(top['ticker'], top['day'], top['close'])), snapshot_id)
    return _add_company(df, comp)


def _hold_end(idx: pd.DatetimeIndex, entry_pos: int, next_result) -> int:
    last = min(entry_pos + HOLD_TD - 1, len(idx) - 1)
    if next_result is not None and not pd.isna(next_result):
        before_next = idx.searchsorted(pd.Timestamp(next_result), side='left') - 1
        last = max(min(last, before_next), entry_pos)
    return last


def _pead_row(r, px: pd.DataFrame, nifty: pd.DataFrame, costs, net_return) -> dict | None:
    idx = px.index
    entry_pos = idx.searchsorted(pd.Timestamp(r.result_date), side='right')   # first day after the result
    pre_pos = idx.searchsorted(pd.Timestamp(r.result_date), side='left') - 1  # last day before the result
    if entry_pos >= len(idx) - 1 or pre_pos < 130:
        return None
    o, c, v = (px[k].to_numpy(dtype=float) for k in ('Open', 'Close', 'Volume'))
    res_pos = entry_pos - 1                                                    # last day on or before the result
    entry = o[entry_pos] if o[entry_pos] > 0 else c[entry_pos]
    last = _hold_end(idx, entry_pos, r.next_result)
    if last == len(idx) - 1 and last - entry_pos < HOLD_TD - 1:
        return None                                                            # still open today
    path = c[entry_pos:last + 1]
    avg50 = float(np.nanmean(v[pre_pos - 50:pre_pos]))
    nf = nifty_on(nifty, idx[pre_pos].date())
    pb_rel = r.pb / r.pb_sector_median if r.pb and r.pb_sector_median else math.nan
    out = {'ticker': r.ticker, 'day': r.result_date, 'close': float(c[pre_pos]),
           'ret': net_return(entry, float(path[-1]), costs), 'worst_dip': (float(np.nanmin(path)) / entry - 1) * 100,
           'sue_decile': r.sue_decile, 'sue': r.sue, 'pb_vs_sector': pb_rel, 'report_quality': r.quality,
           'prev_surprise_top': 'unknown' if pd.isna(r.prev_decile) else ('yes' if r.prev_decile >= 8 else 'no'),
           'eps_growth_yoy': _eps_growth(r.eps_actual, r.eps_history),
           'pre_mom_3m': _ret(c[pre_pos], c[pre_pos - 63]), 'pre_mom_6m': _ret(c[pre_pos], c[pre_pos - 126]),
           'pre_from_52w_high': _ret(c[pre_pos], float(np.nanmax(c[max(pre_pos - 251, 0):pre_pos + 1]))),
           'reaction_to_entry': _ret(entry, c[pre_pos]),
           'result_day_volume_x': v[res_pos] / avg50 if avg50 and res_pos > pre_pos else math.nan,
           'traded_value_cr': float(np.nanmedian(c[pre_pos - 50:pre_pos] * v[pre_pos - 50:pre_pos])) / 1e7,
           'nifty_3m': float(nf['ret63']), 'nifty_above_200d': 'yes' if bool(nf['above200']) else 'no',
           'nifty_close': float(nf['close'])}
    for s in STOPS:
        hit = np.where(path < entry * (1 - s))[0]
        out[f'ret_stop_{int(s * 100)}'] = net_return(entry, float(path[hit[0]] if len(hit) else path[-1]), costs)
    return out


def _eps_growth(actual: float, history) -> float:
    try:
        last_year = float(list(history)[3])
    except (TypeError, IndexError, ValueError):
        return math.nan
    if math.isnan(actual) or math.isnan(last_year) or abs(last_year) < 0.01:
        return math.nan
    return (actual - last_year) / abs(last_year)


PEAD_NUMERIC = ['sue', 'pb_vs_sector', 'eps_growth_yoy', 'pre_mom_3m', 'pre_mom_6m', 'pre_from_52w_high',
                'reaction_to_entry', 'result_day_volume_x', 'traded_value_cr', 'nifty_3m', 'pe', 'mcap_cr']
PEAD_LABELS = ['report_quality', 'prev_surprise_top', 'nifty_above_200d', 'size', 'sales_grew', 'profit_grew']


# ---------------------------------------------------------------- report

def strategy_report(df: pd.DataFrame, split: date, numeric: list[str], labels: list[str]) -> dict:
    groups = {col: group_table(df, col, split) for col in numeric + labels if col in df.columns}
    return {'signals': int(len(df)), 'split': split.isoformat(), 'overall': stats(df['ret']),
            'by_year': {str(y): stats(g['ret']) for y, g in df.groupby(pd.to_datetime(df['day']).dt.year)},
            'groups': groups, 'rule_search': search_rule(df, split, numeric, labels)}


def pead_extras(df: pd.DataFrame) -> dict:
    top = df[df['sue_decile'] == 10]
    current = top[(top['pb_vs_sector'] <= 1) & (top['report_quality'] == 'high')]
    stops = {f'{int(s * 100)}%': {'surprise_top_10pct': stats(top[f'ret_stop_{int(s * 100)}']),
                                  'current_rule': stats(current[f'ret_stop_{int(s * 100)}'])} for s in STOPS}
    stops['none'] = {'surprise_top_10pct': stats(top['ret']), 'current_rule': stats(current['ret'])}
    return {'by_surprise_decile': {str(int(k)): stats(g['ret']) for k, g in df.groupby('sue_decile')},
            'current_rule': stats(current['ret']), 'stops': stops}


def _clean(o):
    if isinstance(o, dict):
        return {k: _clean(v) for k, v in o.items()}
    if isinstance(o, list):
        return [_clean(v) for v in o]
    if isinstance(o, (np.floating, np.integer, np.bool_)):
        return _clean(o.item())
    if isinstance(o, float) and (math.isnan(o) or math.isinf(o)):
        return None
    return o


def main() -> int:
    from research_factors import _costs, newest_snapshot
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--only', choices=['momentum_edge', 'pead'])
    ap.add_argument('--dump', type=Path, help='also save the tagged signals as CSV files in this folder')
    args = ap.parse_args()
    sid = newest_snapshot(DEFAULT_ROOT)
    doc = {'version': 1, 'generated_on': date.today().isoformat(), 'limits': LIMITS, 'strategies': {}}
    if args.only != 'pead':
        mo = momentum_frame(sid)
        doc['strategies']['momentum_edge'] = strategy_report(mo, SPLIT['momentum_edge'], MOMENTUM_NUMERIC, MOMENTUM_LABELS)
        if args.dump:
            mo.to_csv(args.dump / 'momentum_signals_tagged.csv', index=False)
    if args.only != 'momentum_edge':
        pe = pead_frame(sid, _costs())
        rep = strategy_report(pe[pe['sue_decile'] == 10], SPLIT['pead'], PEAD_NUMERIC, PEAD_LABELS)
        doc['strategies']['pead'] = {**rep, **pead_extras(pe)}
        if args.dump:
            pe.to_csv(args.dump / 'pead_results_tagged.csv', index=False)
    OUT.write_text(json.dumps(_clean(doc), indent=1, default=str), encoding='utf-8')
    print(f'Saved {OUT}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
