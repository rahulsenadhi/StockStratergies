"""Per-ticker yfinance snapshot cache.

Fetches earnings_dates + income_stmt + balance_sheet + cashflow + info ONCE per
ticker, persists to `pead_data/yf_cache/<ticker>.pkl`. Refreshes when older than
`max_age_days`. Cuts repeated PEAD backfills from minutes to seconds.

API:
    snap = get_snapshot("RELIANCE.NS")            # dict with 5 keys
    snap = get_snapshot("RELIANCE.NS", force=True) # refetch ignoring cache

Returns dict shape:
    {
        "earnings_dates": pd.DataFrame | None,
        "income_stmt":    pd.DataFrame | None,
        "balance_sheet":  pd.DataFrame | None,
        "cashflow":       pd.DataFrame | None,
        "info":           dict,
        "fetched_at":     date,
    }
"""
from __future__ import annotations

import logging
import os
import pickle
import time
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import yfinance as yf

CACHE_DIR = Path("pead_data/yf_cache")
STORE_DB = Path("pead_data/pead.sqlite3")   # every live fetch is also kept here (core/pead_store)
DEFAULT_MAX_AGE_DAYS = 7
# Yahoo can refuse one call (throttling) while the others load. A half snapshot kept for
# DEFAULT_MAX_AGE_DAYS hid every PEAD result for a week (29 Nov 2026). Keeping it a few
# hours stops repeat live calls within one run; the next daily run asks Yahoo again.
PARTIAL_MAX_AGE_HOURS = 6
_STATEMENTS = ("income_stmt", "balance_sheet", "cashflow")


def _cache_path(ticker: str) -> Path:
    safe = ticker.replace("/", "_").replace("\\", "_")
    return CACHE_DIR / f"{safe}.pkl"


def _is_fresh(path: Path, max_age_days: int) -> bool:
    if not path.exists():
        return False
    age_days = (time.time() - path.stat().st_mtime) / 86400
    return age_days < max_age_days


def _is_partial(snap: dict[str, Any]) -> bool:
    """True when any part came back None (a yfinance error) or info is empty."""
    return (
        snap.get("earnings_dates") is None
        or not snap.get("info")
        or any(snap.get(k) is None for k in _STATEMENTS)
    )


def _read_cached(path: Path, max_age_days: int) -> dict[str, Any] | None:
    """Cached snapshot if still fresh, else None (missing, stale, corrupt or old partial)."""
    if not _is_fresh(path, max_age_days):
        return None
    try:
        with open(path, "rb") as f:
            snap = pickle.load(f)
    except Exception:
        return None  # corrupt cache: refetch
    age_hours = (time.time() - path.stat().st_mtime) / 3600
    if _is_partial(snap) and age_hours >= PARTIAL_MAX_AGE_HOURS:
        return None
    return snap


def _fetch_live(ticker: str) -> dict[str, Any]:
    """One pass of yfinance — pull every attr we need for PEAD."""
    t = yf.Ticker(ticker)
    # errors: parts that raised (refused/throttled). A part that is None without an error
    # means Yahoo has no such data for the stock (e.g. no result dates listed).
    snap: dict[str, Any] = {"fetched_at": date.today(), "errors": []}

    def _safe_attr(attr: str):
        try:
            return getattr(t, attr)
        except Exception:
            snap["errors"].append(attr)
            return None

    snap["earnings_dates"] = _safe_attr("earnings_dates")
    snap["income_stmt"] = _safe_attr("income_stmt")
    snap["balance_sheet"] = _safe_attr("balance_sheet")
    snap["cashflow"] = _safe_attr("cashflow")
    try:
        snap["info"] = t.info or {}
    except Exception:
        snap["info"] = {}
    return snap


def _record(ticker: str, snap: dict[str, Any]) -> None:
    """Keep the fetch in the PEAD database; a database problem must not stop the fetch."""
    try:
        from core.pead_store import record
        record(ticker, snap, snap.get("fetched_at") or date.today(), STORE_DB)
    except Exception as e:
        logging.warning("PEAD database not updated for %s: %s", ticker, e)


def get_snapshot(
    ticker: str,
    max_age_days: int = DEFAULT_MAX_AGE_DAYS,
    force: bool = False,
) -> dict[str, Any]:
    """Return cached snapshot for ticker; refetch if stale or missing.

    A partial snapshot (see _is_partial) counts as fresh for PARTIAL_MAX_AGE_HOURS only.
    """
    path = _cache_path(ticker)
    if not force:
        cached = _read_cached(path, max_age_days)
        if cached is not None:
            return cached
    snap = _fetch_live(ticker)
    if snap.get("earnings_dates") is None and snap.get("income_stmt") is None:
        return snap  # yfinance failed (errors come back as None): do not cache, retry next call
    _record(ticker, snap)
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".pkl.tmp")
    try:
        with open(tmp, "wb") as f:
            pickle.dump(snap, f)
        os.replace(tmp, path)  # readers never see a half-written file
    except Exception:
        tmp.unlink(missing_ok=True)
    return snap


def clear(ticker: str | None = None) -> int:
    """Delete cache for one ticker (None = all). Returns count of files removed."""
    n = 0
    if ticker is None:
        if CACHE_DIR.exists():
            for f in CACHE_DIR.glob("*.pkl"):
                f.unlink()
                n += 1
    else:
        p = _cache_path(ticker)
        if p.exists():
            p.unlink()
            n += 1
    return n
