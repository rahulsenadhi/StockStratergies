"""PEAD daily incremental refresh.

Flow:
  1. Filter universe.
  2. Read each ticker's yfinance earnings_dates (cache refreshed daily): result dates
     with a reported EPS since the lookback start.
  3. Build an event for each result not already saved.
  4. Rank SUE deciles and P/B sector medians together with saved events nearby,
     so a small daily batch is compared with the whole cohort (no future events).
  5. Append to events.parquet (dedup).
  6. Write live_signals.csv: qualifying events still inside the holding window.
  7. Write last_run_status.json.

NSE's corporates-financial-results feed stopped updating after NSE moved results to
Integrated Filing (2025), and yfinance's quarterly_earnings now returns None; both
left the old refresh writing nothing since May 2026.
"""
from __future__ import annotations

import json
import math
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pandas as pd

from core.exit_monitor import IST
from core.yf_cache import get_snapshot
from pead_event_builder import build_event
from pead_universe import filter_universe
from pead_cohort import compute_cohort_deciles, mark_qualifies
from pead_events_store import append_events, load_events

LOOKBACK_DAYS = 150       # every run re-checks results this recent (Yahoo adds EPS a few days late)
GAP_OVERLAP_DAYS = 14     # after a long gap, restart this far before the newest saved result
MEDIAN_DAYS = 365         # P/B sector median: events reported in the year up to each result day
LIVE_DAYS = 90            # 60 trading days held ~ 90 calendar days
MIN_WEEK_RESULTS = 10     # a week with fewer results is ranked against the last FALLBACK_DAYS
FALLBACK_DAYS = 90
SNAPSHOT_MAX_AGE_DAYS = 1
WORKERS = 8


def _default_cfg() -> dict[str, Any]:
    base = Path("pead_data")
    return {
        "events_path": base / "events.parquet",
        "live_signals_path": base / "live_signals.csv",
        "status_path": base / "last_run_status.json",
        "universe": None,                              # caller supplies
        "today": india_today(),
    }


def india_today(now: datetime | None = None) -> date:
    """India's calendar date. The PC clock may be on another time zone, so never date.today()."""
    return (now or datetime.now(timezone.utc)).astimezone(IST).date()


def _as_date(v: Any) -> date:
    return pd.Timestamp(v).date()


def _reported(ticker: str, start: date, end: date) -> list[tuple[str, date, float]]:
    """(ticker, result date, reported EPS) from yfinance earnings_dates within [start, end]."""
    df = get_snapshot(ticker, max_age_days=SNAPSHOT_MAX_AGE_DAYS).get("earnings_dates")
    if df is None:
        df = get_snapshot(ticker, force=True).get("earnings_dates")
    if df is None:
        raise LookupError(f"yfinance returned no earnings dates for {ticker}")
    if df.empty or "Reported EPS" not in df.columns:
        return []
    out = []
    for ts, eps in df["Reported EPS"].dropna().items():
        rd = ts.date() if hasattr(ts, "date") else _as_date(ts)   # same date rule as pead_build_history
        if start <= rd <= end and not math.isnan(float(eps)):
            out.append((ticker, rd, float(eps)))
    return out


def _fetch_all(universe: list[str], start: date, end: date) -> tuple[list[tuple[str, date, float]], list[str]]:
    def one(t):
        try:
            return t, _reported(t, start, end), None
        except Exception as e:  # one ticker failing must not stop the rest
            return t, [], e
    declared, failed = [], []
    with ThreadPoolExecutor(max_workers=WORKERS) as ex:
        for t, rows, err in ex.map(one, universe):
            declared.extend(rows)
            if err is not None:
                failed.append(t)
    first = {}
    for t, rd, eps in declared:            # Yahoo sometimes lists one result twice (two timestamps)
        first.setdefault((t, rd), eps)
    return sorted((t, rd, eps) for (t, rd), eps in first.items()), sorted(failed)


def _window_start(saved: pd.DataFrame, today: date) -> date:
    start = today - timedelta(days=LOOKBACK_DAYS)
    if not saved.empty:
        newest = max(_as_date(d) for d in saved["result_date"])
        start = min(start, newest - timedelta(days=GAP_OVERLAP_DAYS))
    return start


def _no_future_medians(both: pd.DataFrame) -> pd.Series:
    """P/B sector median per row from events reported on or before its result day (past year)."""
    pb, dates = both["pb"].astype(float), both["result_date"]
    out = []
    for _, row in both.iterrows():
        rd = row["result_date"]
        pool = both[(dates <= rd) & (dates >= rd - timedelta(days=MEDIAN_DAYS)) & pb.notna()]
        same = pool[pool["sector"] == row["sector"]] if row["sector"] != "Unknown" else pool.iloc[0:0]
        src = same if not same.empty else pool
        out.append(float(src["pb"].median()) if not src.empty else math.nan)
    return pd.Series(out, index=both.index)


def _rank_new(new_df: pd.DataFrame, saved: pd.DataFrame, start: date) -> pd.DataFrame:
    """Sector medians and live deciles for new rows, ranked with saved events; no later event is used.

    Saved rows keep their decile: a result added late must not change a past decision.
    """
    new_df = new_df.assign(_new=True)
    context = pd.DataFrame()
    if not saved.empty:
        dates = saved["result_date"].map(_as_date)
        context = saved[dates >= start - timedelta(days=MEDIAN_DAYS)].assign(_new=False)
    both = pd.concat([context, new_df], ignore_index=True)
    both["result_date"] = both["result_date"].map(_as_date)
    ranked = compute_cohort_deciles(both, window_td=5, allow_future=False,
                                    min_cohort=MIN_WEEK_RESULTS, fallback_days=FALLBACK_DAYS)
    out = both.assign(pb_sector_median=_no_future_medians(both), sue_decile=ranked["sue_decile"])
    out = out[out["_new"].astype(bool)].drop(columns="_new")
    return mark_qualifies(out)


def _write_live(path: Path, events_path: Path, today: date) -> None:
    events = load_events(events_path)
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    if events.empty:
        pd.DataFrame().to_csv(path, index=False)
        return
    dates = events["result_date"].map(_as_date)
    live = events[events["qualifies_long"].astype(bool) & (dates >= today - timedelta(days=LIVE_DAYS)) & (dates <= today)]
    live.sort_values("result_date").to_csv(path, index=False)


def run_incremental(cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    cfg = {**_default_cfg(), **(cfg or {})}
    today: date = cfg["today"]
    universe: list[str] | None = cfg["universe"]
    if universe is None:
        raise ValueError("cfg['universe'] required (load from build_universe output)")
    candidates = len(universe)
    universe = filter_universe(universe)
    if candidates and not universe:
        msg = f"no stock of {candidates} passed the PEAD filter (Yahoo data likely missing)"
        _write_status(cfg["status_path"], today, error=msg)
        raise RuntimeError(msg)

    saved = load_events(cfg["events_path"])
    start = _window_start(saved, today)
    declared, failed = _fetch_all(universe, start, today)
    if universe and len(failed) == len(universe):
        msg = f"yfinance unreachable for all {len(universe)} tickers"
        _write_status(cfg["status_path"], today, error=msg)
        raise RuntimeError(msg)

    known = set() if saved.empty else {(t, _as_date(d)) for t, d in zip(saved["ticker"], saved["result_date"])}
    rows = [build_event(ticker=t, result_date=rd, period_type="Q", eps_actual=eps)
            for t, rd, eps in declared if (t, rd) not in known]
    new_df = _rank_new(pd.DataFrame(rows), saved, start) if rows else pd.DataFrame()
    if not new_df.empty:
        append_events(cfg["events_path"], new_df.to_dict("records"))
    _write_live(cfg["live_signals_path"], cfg["events_path"], today)

    summary = {
        "run_date": today.isoformat(),
        "window_start": start.isoformat(),
        "declared_count": len(declared),
        "rows_written": len(new_df),
        "qualified_long": int(new_df["qualifies_long"].sum()) if not new_df.empty else 0,
        "qualified_short": int(new_df["qualifies_short"].sum()) if not new_df.empty else 0,
        "universe_size": len(universe),
        "failed_tickers": failed,
        "error": None,
    }
    _write_status(cfg["status_path"], today, summary=summary)
    return summary


def _write_status(path: Path, today: date, summary: dict | None = None,
                  error: str | None = None) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    payload = summary or {
        "run_date": today.isoformat(),
        "error": error,
    }
    Path(path).write_text(json.dumps(payload, indent=2, default=str))


if __name__ == "__main__":
    import sys
    from pathlib import Path as _P
    universe_csv = _P("data/universe/universe.csv")
    if universe_csv.exists():
        u = pd.read_csv(universe_csv)["yf_ticker"].dropna().tolist()
    else:
        print("ERROR: data/universe/universe.csv missing — run build_universe.py first")
        sys.exit(1)
    summary = run_incremental({"universe": u})
    print(json.dumps(summary, indent=2, default=str))
