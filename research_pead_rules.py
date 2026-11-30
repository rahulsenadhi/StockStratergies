"""PEAD rule test: the same saved results backtested under different quality rules.

  .venv/Scripts/python.exe research_pead_rules.py     # writes pead_rule_research.json

Every rule needs a top-10% earnings surprise (SUE decile 10) and P/B at or below the
sector median. They differ in the quality check:
  today          Yahoo Piotroski >= 7 (missing score = no buy; Yahoo has ~4 years)
  mixed          Yahoo Piotroski >= 7 where it exists, else company-report quality count 6+ of 8
  quality        company-report quality count 6+ of 8 for every result
  surprise_only  no quality check (shows what the check adds)

Two views per rule: a backtest (10 slots, so it depends on cash) and every signal's
return over the next 60 trading days (does not depend on cash). Run by hand; reads only
saved data (events.parquet, data/nse_bse, data/fundamentals/history.sqlite3).
"""
from __future__ import annotations

import argparse
import json
import math
from collections import defaultdict
from datetime import date
from pathlib import Path
from typing import Callable

import pandas as pd

from pead_backtest import _load_price_panels, run_backtest
from pead_diagnostics import attach_fwd_60d, compute_kpis

OUT = Path("pead_rule_research.json")
EVENTS = Path("pead_data/events.parquet")
START = date(2021, 1, 1)
RULE_LABELS = {
    "today": "Piotroski 7+ (today's rule)",
    "mixed": "Piotroski 7+, else quality 6+ of 8",
    "quality": "Quality 6+ of 8 only",
    "surprise_only": "No quality check",
}
LIMITS = [
    "Company-report dates are estimates (filing deadlines), not the real day each report came out.",
    "Yahoo Piotroski uses annual reports dated before the result day; Yahoo has ~4 years of them.",
    "Four rules were tried on the same results, so the best one can look good partly by luck.",
    "No trading costs or slippage.",
]


def rule_masks(events: pd.DataFrame, quality: pd.Series) -> dict[str, pd.Series]:
    """quality: 'high' / 'middle' / 'low' / 'unknown' per event (company-report quality count)."""
    base = (events["sue_decile"] == 10) & (events["pb"] <= events["pb_sector_median"])
    pio = events["piotroski"]
    high = quality.reset_index(drop=True).set_axis(events.index) == "high"
    return {
        "today": base & (pio >= 7),
        "mixed": base & ((pio >= 7) | (pio.isna() & high)),
        "quality": base & high,
        "surprise_only": base,
    }


def signal_stats(events: pd.DataFrame, mask: pd.Series) -> dict:
    picked = events.loc[mask.values, "fwd_60d_return"]
    priced = picked.dropna()
    return {
        "signals": int(len(picked)),
        "with_prices": int(len(priced)),
        "avg_return_pct": round(float(priced.mean()), 2) if len(priced) else None,
        "win_rate": round(float((priced > 0).mean()), 3) if len(priced) else None,
    }


def _by_year(events: pd.DataFrame, mask: pd.Series) -> dict:
    picked = events.loc[mask.values]
    years = pd.to_datetime(picked["result_date"]).dt.year
    out = {}
    for y, grp in picked.groupby(years):
        r = grp["fwd_60d_return"].dropna()
        out[str(y)] = {"signals": int(len(grp)), "avg_return_pct": round(float(r.mean()), 2) if len(r) else None}
    return out


def _clean(d: dict) -> dict:
    return {k: (None if isinstance(v, float) and math.isnan(v) else round(v, 4) if isinstance(v, float) else v)
            for k, v in d.items()}


def company_report_quality(events: pd.DataFrame) -> pd.Series:
    """Quality count group per event from the company-report snapshot as of its result day."""
    from core.factor_checks import evaluate
    from core.fundamentals_store import DEFAULT_ROOT, as_of_many
    from research_factors import newest_snapshot

    sid = newest_snapshot(DEFAULT_ROOT)
    if sid is None:
        return pd.Series(["unknown"] * len(events), index=events.index)
    days = pd.to_datetime(events["result_date"]).dt.date
    wanted = defaultdict(set)
    for t, d in zip(events["ticker"], days):
        wanted[t].add(d)
    # One company at a time: holding every company's snapshots at once ran the PC out of memory.
    groups: dict[tuple[str, date], str] = {}
    for t, ds in wanted.items():
        snaps = as_of_many(t, sorted(ds), mode="estimated", snapshot_id=sid, root=DEFAULT_ROOT)
        for d, snap in snaps.items():
            groups[(t, d)] = evaluate(snap, None).outcomes["quality_count"]
        del snaps
    return pd.Series([groups[(t, d)] for t, d in zip(events["ticker"], days)], index=events.index)


def run(events: pd.DataFrame, closes: pd.DataFrame, opens: pd.DataFrame,
        quality_of: Callable[[pd.DataFrame], pd.Series], out: Path = OUT,
        start: date = START, end: date | None = None) -> dict:
    end = end or date.today()
    events = events.reset_index(drop=True)
    events["result_date"] = pd.to_datetime(events["result_date"]).dt.date
    quality = quality_of(events)
    with_fwd = attach_fwd_60d(events, closes)
    rules = {}
    for name, mask in rule_masks(events, quality).items():
        res = run_backtest(events.assign(qualifies_long=mask.values), closes, opens, start, end)
        rules[name] = {"label": RULE_LABELS[name], "signals": signal_stats(with_fwd, mask),
                       "by_year": _by_year(with_fwd, mask),
                       "backtest": _clean(compute_kpis(res["equity_curve"], res["trades"]))}
    doc = {"version": 1, "generated_on": date.today().isoformat(), "start": start.isoformat(), "end": end.isoformat(),
           "results": int(len(events)), "quality_known": int((quality != "unknown").sum()),
           "piotroski_known": int(events["piotroski"].notna().sum()), "limits": LIMITS, "rules": rules}
    tmp = Path(out).with_suffix(".json.tmp")
    tmp.write_text(json.dumps(doc, indent=2), encoding="utf-8")
    tmp.replace(out)
    return doc


def _print(doc: dict) -> None:
    print(f"{doc['results']} results; Piotroski known {doc['piotroski_known']}, quality known {doc['quality_known']}")
    print(f"{'rule':38} {'signals':>7} {'avg 60d':>8} {'win':>6} | {'trades':>6} {'CAGR':>6} {'win':>6} {'worst fall':>10}")
    for r in doc["rules"].values():
        s, b = r["signals"], r["backtest"]
        avg = f"{s['avg_return_pct']:+.1f}%" if s["avg_return_pct"] is not None else "-"
        win = f"{s['win_rate']:.0%}" if s["win_rate"] is not None else "-"
        print(f"{r['label']:38} {s['signals']:>7} {avg:>8} {win:>6} | {b['num_trades']:>6} "
              f"{b['cagr']:>+6.1%} {b['win_rate']:>6.0%} {b['max_dd']:>+10.1%}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--events", type=Path, default=EVENTS)
    args = ap.parse_args()
    events = pd.read_parquet(args.events)
    closes, opens = _load_price_panels(tickers=set(events["ticker"]))
    _print(run(events, closes, opens, company_report_quality))


if __name__ == "__main__":
    main()
