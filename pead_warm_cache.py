"""Daily Yahoo warm-up for PEAD (refresh_data.bat step 5).

1. Rebuild the candidate list from local prices (pead_candidates).
2. Refresh the snapshot of every stock already cached (get_snapshot skips fresh ones).
3. Fetch at most MAX_NEW stocks seen for the first time, one at a time with a short pause,
   and stop after MAX_FAIL_RUN failures in a row (Yahoo is throttling; try next run).

So the ~900 candidates are added over a few daily runs instead of one burst.

CLI:  python pead_warm_cache.py [--max-new 150]
"""
from __future__ import annotations

import argparse
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable

from core.yf_cache import get_snapshot
from pead_candidates import CANDIDATES_CSV, build_candidates, fetched, no_yahoo_results, write_candidates

MAX_NEW = 150
MAX_FAIL_RUN = 10
PAUSE_SECONDS = 1.0
REFRESH_WORKERS = 4


def _try(get: Callable[..., dict], ticker: str) -> str:
    """'ok', 'no_results' (Yahoo answered but lists no result dates) or 'failed'."""
    try:
        snap = get(ticker)
    except Exception:  # one stock failing must not stop the run
        return "failed"
    if not snap.get("info") or "earnings_dates" in (snap.get("errors") or []):
        return "failed"          # Yahoo refused the call (throttling)
    return "ok" if snap.get("earnings_dates") is not None else "no_results"


def warm(
    tickers: list[str],
    cached: set[str],
    max_new: int = MAX_NEW,
    get: Callable[..., dict] = get_snapshot,
    pause: Callable[[], None] = lambda: time.sleep(PAUSE_SECONDS),
    max_fail_run: int = MAX_FAIL_RUN,
    skip_refresh: set[str] | None = None,
) -> dict[str, Any]:
    """skip_refresh: cached stocks Yahoo lists no result dates for (rechecked weekly)."""
    skip = skip_refresh or set()
    old = [t for t in tickers if t in cached and t not in skip]
    new = [t for t in tickers if t not in cached]
    with ThreadPoolExecutor(max_workers=REFRESH_WORKERS) as ex:
        list(ex.map(lambda t: _try(get, t), old))

    counts = {"ok": 0, "no_results": 0, "failed": 0}
    fail_run = tried = 0
    stopped = False
    for t in new[:max_new]:
        tried += 1
        outcome = _try(get, t)
        counts[outcome] += 1
        fail_run = fail_run + 1 if outcome == "failed" else 0
        if fail_run >= max_fail_run:
            stopped = True
            break
        pause()
    return {"refreshed": len(old), "new_ok": counts["ok"], "no_results": counts["no_results"],
            "new_failed": counts["failed"], "left": len(new) - tried, "stopped_early": stopped}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--max-new", type=int, default=MAX_NEW)
    args = ap.parse_args()
    tickers = build_candidates()
    write_candidates(CANDIDATES_CSV, tickers)
    cached = set(fetched(tickers))
    no_results = {t for t in cached if no_yahoo_results(t)}
    print(f"PEAD candidates: {len(tickers)} ({len(cached)} fetched before, "
          f"{len(no_results)} with no Yahoo result dates)")
    result = warm(tickers, cached, max_new=args.max_new, skip_refresh=no_results)
    print("Warm-up:", result)
    if result["stopped_early"]:
        raise SystemExit("Yahoo refused 10 stocks in a row (throttling?); the next run continues")


if __name__ == "__main__":
    main()
