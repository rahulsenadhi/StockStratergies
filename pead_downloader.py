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
import shutil
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pandas as pd

from core.exit_monitor import IST
from core.fundamentals import get_price_and_book_value
from core.yf_cache import get_snapshot
from pead_event_builder import build_event
from pead_universe import filter_universe
from pead_cohort import compute_cohort_deciles, mark_qualifies
from pead_events_store import append_events, load_events
from pead_quality import quality_groups, size_groups

LOOKBACK_DAYS = 150       # every run re-checks results this recent (Yahoo adds EPS a few days late)
GAP_OVERLAP_DAYS = 14     # after a long gap, restart this far before the newest saved result
MEDIAN_DAYS = 365         # P/B sector median: events reported in the year up to each result day
LIVE_DAYS = 90            # 60 trading days held ~ 90 calendar days
MIN_WEEK_RESULTS = 10     # a week with fewer results is ranked against the last FALLBACK_DAYS
FALLBACK_DAYS = 90
SNAPSHOT_MAX_AGE_DAYS = 1
WORKERS = 8
HISTORY_DAYS = 6 * 365    # a stock new to PEAD gets this much history once (Yahoo keeps ~25 quarters)
DUE_DAYS = 60             # last result this old: next one is due, ask Yahoo daily
PENDING_DAYS = 30         # a result day this recent with no EPS yet: ask Yahoo daily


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


def result_due(df: pd.DataFrame | None, today: date) -> bool:
    """True when Yahoo may have a new result: none known, the last is DUE_DAYS old,
    or a result day in the last PENDING_DAYS has no EPS yet."""
    if df is None or df.empty or "Reported EPS" not in df.columns:
        return True
    rows = [(ts.date() if hasattr(ts, "date") else _as_date(ts), eps) for ts, eps in df["Reported EPS"].items()]
    reported = [d for d, eps in rows if pd.notna(eps) and d <= today]
    if not reported or (today - max(reported)).days >= DUE_DAYS:
        return True
    return any(pd.isna(eps) and today - timedelta(days=PENDING_DAYS) <= d <= today for d, eps in rows)


def _reported(ticker: str, start: date, end: date) -> list[tuple[str, date, float]]:
    """(ticker, result date, reported EPS) from yfinance earnings_dates within [start, end].

    The weekly cache is used unless a result is due; ~900 daily refetches would be throttled.
    """
    df = get_snapshot(ticker).get("earnings_dates")
    if df is None or result_due(df, end):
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


def _fetch_all(universe: list[str], start: date, end: date,
               starts: dict[str, date] | None = None) -> tuple[list[tuple[str, date, float]], list[str]]:
    """starts: per-ticker window start (stocks new to PEAD); others use start."""
    starts = starts or {}

    def one(t):
        try:
            return t, _reported(t, starts.get(t, start), end), None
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
    new_df = new_df.assign(_new=True, quality=quality_groups(new_df), size=size_groups(new_df))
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
    # Piotroski no longer decides a buy (pead_cohort.mark_qualifies), so a stock with
    # fewer than 2 Yahoo annual reports is kept.
    universe = filter_universe(universe, require_piotroski=False)
    if candidates and not universe:
        msg = f"no stock of {candidates} passed the PEAD filter (Yahoo data likely missing)"
        _write_status(cfg["status_path"], today, error=msg)
        raise RuntimeError(msg)

    saved = load_events(cfg["events_path"])
    start = _window_start(saved, today)
    history_days = int(cfg.get("history_days") or 0)
    known_tickers = set() if saved.empty else set(saved["ticker"])
    starts = {t: today - timedelta(days=history_days) for t in universe
              if history_days and t not in known_tickers}
    declared, failed = _fetch_all(universe, start, today, starts)
    if universe and len(failed) == len(universe):
        msg = f"yfinance unreachable for all {len(universe)} tickers"
        _write_status(cfg["status_path"], today, error=msg)
        raise RuntimeError(msg)

    known = set() if saved.empty else {(t, _as_date(d)) for t, d in zip(saved["ticker"], saved["result_date"])}
    rows = [build_event(ticker=t, result_date=rd, period_type="Q", eps_actual=eps)
            for t, rd, eps in declared if (t, rd) not in known]
    # context reaches back only as far as the oldest new result (a stock that produced no
    # result must not widen the ranking to 6 years on every daily run)
    rank_start = min([start, *(r["result_date"] for r in rows)])
    new_df = _rank_new(pd.DataFrame(rows), saved, rank_start) if rows else pd.DataFrame()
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
        "new_stocks_backfilled": len(starts),
        "failed_tickers": failed,
        "error": None,
    }
    _write_status(cfg["status_path"], today, summary=summary)
    return summary


def _recompute_pb(events: pd.DataFrame) -> pd.DataFrame:
    """Price, book value and P/B with the current as-of rule (results saved before the
    30 Nov 2026 fix used today's book value)."""
    got = [get_price_and_book_value(t, d) for t, d in zip(events["ticker"], events["result_date"])]
    return events.assign(price_at_result=[g["price"] for g in got], book_value=[g["book_value"] for g in got],
                         pb=[g["pb"] for g in got])


def rerank_all(events_path: Path) -> int:
    """One-time: re-rank every saved result with the live rule (no later result is used).

    Daily runs never re-rank saved rows. Use this after adding many stocks at once, so old
    results are ranked against every stock, the same way new results are.
    """
    events = load_events(events_path)
    if events.empty:
        return 0
    events = events.assign(result_date=events["result_date"].map(_as_date))
    events = _recompute_pb(events)
    start = min(events["result_date"])
    ranked = _rank_new(events.drop(columns=["pb_sector_median", "sue_decile"], errors="ignore"),
                       pd.DataFrame(), start)
    shutil.copy2(events_path, Path(str(events_path) + ".bak"))   # saved decisions change: keep the old file
    tmp = Path(events_path).with_suffix(".parquet.tmp")
    ranked.to_parquet(tmp, index=False)
    tmp.replace(events_path)
    return len(ranked)


def add_sizes(events_path: Path) -> int:
    """One-time (1 Dec 2026): add company size to every saved result and mark buys again.

    Deciles, P/B and quality stay as saved; only `size` and the qualifies flags change.
    """
    events = load_events(events_path)
    if events.empty:
        return 0
    events = events.assign(size=size_groups(events))
    shutil.copy2(events_path, Path(str(events_path) + ".bak"))   # saved decisions change: keep the old file
    tmp = Path(events_path).with_suffix(".parquet.tmp")
    mark_qualifies(events).to_parquet(tmp, index=False)
    tmp.replace(events_path)
    return len(events)


def _main_universe() -> list[str]:
    """Candidates that already have Yahoo data (pead_warm_cache adds more each day);
    the old 56-stock list if no candidate file exists yet."""
    from pead_candidates import CANDIDATES_CSV, OLD_LIST_CSV, read_candidates, ready
    if CANDIDATES_CSV.exists():
        return ready(read_candidates(CANDIDATES_CSV))
    if OLD_LIST_CSV.exists():
        return pd.read_csv(OLD_LIST_CSV)["yf_ticker"].dropna().tolist()
    raise SystemExit("ERROR: no PEAD stock list - run pead_warm_cache.py first")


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
    if "--add-sizes" in sys.argv:
        n = add_sizes(_default_cfg()["events_path"])
        print(f"Added company size to {n} saved PEAD results")
        sys.exit(0)
    if "--rerank-all" in sys.argv:
        n = rerank_all(_default_cfg()["events_path"])
        print(f"Re-ranked {n} saved PEAD results")
        sys.exit(0)
    summary = run_incremental({"universe": _main_universe(), "history_days": HISTORY_DAYS})
    print(json.dumps(summary, indent=2, default=str))
