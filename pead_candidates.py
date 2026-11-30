"""PEAD candidate list, picked from local prices before any Yahoo call.

The old list (data/universe/universe.csv) held 56 large companies, so the PEAD backtest
found only 4 trades. Fetching Yahoo data for all ~2,900 stocks is slow and gets throttled,
so this module first keeps stocks that trade enough each day and have 5+ years of prices.
pead_universe.filter_universe then applies the real rules (market cap >= Rs 5,000 cr etc.)
from each stock's Yahoo snapshot.

Turnover check: across the 56 old stocks, one day's traded value was at least ~0.05% of
market cap, so Rs 5,000 cr trades >= Rs 2.5 cr a day. MIN_TRADED_CR = 2 keeps a margin.
"""
from __future__ import annotations

import pickle
import time
from pathlib import Path

import pandas as pd

from core.yf_cache import CACHE_DIR, _cache_path

COMBINED_CSV = Path("data/universe/combined_universe.csv")
OLD_LIST_CSV = Path("data/universe/universe.csv")
PRICE_DIR = Path("data/nse_bse")
CANDIDATES_CSV = Path("data/universe/pead_candidates.csv")

MIN_TRADED_CR = 2.0      # median daily traded value, Rs crore
MIN_DAYS = 1250          # ~5 years of trading days (PEAD needs a stock listed 5+ years)
TURNOVER_DAYS = 120      # recent days used for the traded-value median
NO_RESULTS_RECHECK_DAYS = 7   # Yahoo lists no result dates for some stocks (e.g. 3MINDIA): recheck weekly
_CR = 1e7


def _passes(price_csv: Path, min_traded_cr: float, min_days: int) -> bool:
    try:
        px = pd.read_csv(price_csv, usecols=["Close", "Volume"])
    except (OSError, ValueError, pd.errors.ParserError):
        return False
    if len(px) < min_days:
        return False
    recent = px.tail(TURNOVER_DAYS)
    traded = (recent["Close"] * recent["Volume"]).median() / _CR
    return bool(pd.notna(traded) and traded >= min_traded_cr)


def build_candidates(
    combined_csv: Path = COMBINED_CSV,
    price_dir: Path = PRICE_DIR,
    old_list_csv: Path = OLD_LIST_CSV,
    min_traded_cr: float = MIN_TRADED_CR,
    min_days: int = MIN_DAYS,
) -> list[str]:
    """Sorted tickers worth checking on Yahoo; the old list is always kept."""
    symbols = pd.read_csv(combined_csv)["Symbol"].dropna().astype(str).tolist()
    kept = {s for s in symbols if (Path(price_dir) / f"{s}.csv").exists()
            and _passes(Path(price_dir) / f"{s}.csv", min_traded_cr, min_days)}
    if Path(old_list_csv).exists():
        kept |= set(pd.read_csv(old_list_csv)["yf_ticker"].dropna().astype(str))
    return sorted(kept)


def write_candidates(path: Path, tickers: list[str]) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame({"yf_ticker": sorted(set(tickers))}).to_csv(path, index=False)


def read_candidates(path: Path = CANDIDATES_CSV) -> list[str]:
    return sorted(pd.read_csv(path)["yf_ticker"].dropna().astype(str).tolist())


def _snapshot_path(ticker: str, cache_dir: Path | None) -> Path:
    return _cache_path(ticker) if cache_dir is None else Path(cache_dir) / _cache_path(ticker).name


def fetched(tickers: list[str], cache_dir: Path | None = None) -> list[str]:
    """Tickers that have a Yahoo snapshot on disk."""
    return [t for t in tickers if _snapshot_path(t, cache_dir).exists()]


def no_yahoo_results(ticker: str, cache_dir: Path | None = None) -> bool:
    """True when Yahoo answered for the stock in the last week but listed no result dates.

    Only a snapshot that recorded its errors counts, and only when earnings_dates did not
    raise: a refused (throttled) call or empty info must not hide a stock for a week.
    """
    path = _snapshot_path(ticker, cache_dir)
    try:
        if (time.time() - path.stat().st_mtime) / 86400 >= NO_RESULTS_RECHECK_DAYS:
            return False
        with open(path, "rb") as f:
            snap = pickle.load(f)
    except Exception:  # missing or unreadable snapshot: not known to lack results
        return False
    return (isinstance(snap, dict) and snap.get("earnings_dates") is None and bool(snap.get("info"))
            and isinstance(snap.get("errors"), list) and "earnings_dates" not in snap["errors"])


def ready(tickers: list[str], cache_dir: Path | None = None) -> list[str]:
    """Tickers with a Yahoo snapshot on disk (so a run makes no first-time fetch),
    except stocks Yahoo lists no result dates for."""
    return [t for t in fetched(tickers, cache_dir) if not no_yahoo_results(t, cache_dir)]


if __name__ == "__main__":
    found = build_candidates()
    write_candidates(CANDIDATES_CSV, found)
    print(f"Wrote {len(found)} PEAD candidates to {CANDIDATES_CSV} "
          f"({len(ready(found))} already have Yahoo data in {CACHE_DIR})")
