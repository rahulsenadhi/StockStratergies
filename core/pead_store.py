"""PEAD database (pead_data/pead.sqlite3): Yahoo data kept as it was first seen.

Yahoo keeps ~25 quarters of results and ~4 years of annual reports, and the snapshot
cache (pead_data/yf_cache) is replaced on every fetch. Each fetch is recorded here:
- earnings:   one row per (ticker, result day); reported EPS is the first value seen
              (filled in when Yahoo adds it a few days late), with the day it was seen.
- statements: annual report values; the first value seen is kept (later restatements
              must not change what was known earlier).
- info:       sector, market cap, book value etc., one row per day seen.

Result day = calendar date of Yahoo's timestamp (same rule as pead_downloader).

CLI (one-time import of the current cache):  python -m core.pead_store --import-cache
"""
from __future__ import annotations

import argparse
import math
import pickle
import sqlite3
from contextlib import closing
from datetime import date, datetime
from pathlib import Path
from typing import Any

import pandas as pd

DEFAULT_DB = Path("pead_data/pead.sqlite3")
_STATEMENTS = ("income_stmt", "balance_sheet", "cashflow")
_INFO = {"sector": "sector", "industry": "industry", "market_cap": "marketCap",
         "book_value": "bookValue", "shares_outstanding": "sharesOutstanding",
         "first_trade_epoch": "firstTradeDateEpochUtc"}
_TABLES = ("earnings", "statements", "info")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS earnings (
    ticker TEXT NOT NULL, result_date TEXT NOT NULL, announced_at TEXT,
    eps_estimate REAL, reported_eps REAL, eps_first_seen TEXT,
    first_seen TEXT NOT NULL, last_seen TEXT NOT NULL,
    PRIMARY KEY (ticker, result_date));
CREATE TABLE IF NOT EXISTS statements (
    ticker TEXT NOT NULL, statement TEXT NOT NULL, period_end TEXT NOT NULL, item TEXT NOT NULL,
    value REAL NOT NULL, first_seen TEXT NOT NULL,
    PRIMARY KEY (ticker, statement, period_end, item));
CREATE TABLE IF NOT EXISTS info (
    ticker TEXT NOT NULL, seen_on TEXT NOT NULL, sector TEXT, industry TEXT, market_cap REAL,
    book_value REAL, shares_outstanding REAL, first_trade_epoch REAL,
    PRIMARY KEY (ticker, seen_on));
"""


def _connect(db_path: Path) -> sqlite3.Connection:
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(db_path, timeout=30)
    con.execute("PRAGMA journal_mode=WAL")
    con.executescript(_SCHEMA)
    return con


def _num(v: Any) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(f) else f


def _earnings_rows(ticker: str, df: pd.DataFrame | None, seen: str) -> list[tuple]:
    if df is None or df.empty:
        return []
    rows = {}
    for ts, row in df.iterrows():
        rd = (ts.date() if hasattr(ts, "date") else pd.Timestamp(ts).date()).isoformat()
        eps = _num(row.get("Reported EPS"))
        if rd not in rows or (rows[rd][4] is None and eps is not None):   # Yahoo can list a day twice
            rows[rd] = (ticker, rd, str(ts), _num(row.get("EPS Estimate")), eps,
                        seen if eps is not None else None, seen, seen)
    return list(rows.values())


def _statement_rows(ticker: str, snap: dict, seen: str) -> list[tuple]:
    out = []
    for name in _STATEMENTS:
        df = snap.get(name)
        if df is None or df.empty:
            continue
        for col in df.columns:
            if not hasattr(col, "date"):
                continue
            for item, value in df[col].items():
                v = _num(value)
                if v is not None:
                    out.append((ticker, name, col.date().isoformat(), str(item), v, seen))
    return out


def record(ticker: str, snap: dict, seen_on: date, db_path: Path = DEFAULT_DB) -> None:
    """Add one Yahoo snapshot. Values already saved are kept; only gaps are filled."""
    seen = seen_on.isoformat()
    info = snap.get("info") or {}
    with closing(_connect(db_path)) as con, con:
        con.executemany(
            "INSERT INTO earnings VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(ticker, result_date) DO UPDATE SET "
            "last_seen = excluded.last_seen, "
            "eps_first_seen = CASE WHEN earnings.reported_eps IS NULL AND excluded.reported_eps IS NOT NULL "
            "THEN excluded.eps_first_seen ELSE earnings.eps_first_seen END, "
            "reported_eps = COALESCE(earnings.reported_eps, excluded.reported_eps), "
            "eps_estimate = COALESCE(earnings.eps_estimate, excluded.eps_estimate)",
            _earnings_rows(ticker, snap.get("earnings_dates"), seen))
        con.executemany("INSERT OR IGNORE INTO statements VALUES (?,?,?,?,?,?)",
                        _statement_rows(ticker, snap, seen))
        if info:
            vals = [info.get(k) for k in _INFO.values()]
            vals = [v if isinstance(v, str) else _num(v) for v in vals]
            con.execute("INSERT OR REPLACE INTO info VALUES (?,?,?,?,?,?,?,?)", (ticker, seen, *vals))


def read_table(table: str, ticker: str | None = None, db_path: Path = DEFAULT_DB) -> pd.DataFrame:
    if table not in _TABLES:
        raise ValueError(f"unknown PEAD table: {table}")
    if not Path(db_path).exists():
        return pd.DataFrame()
    with closing(_connect(db_path)) as con:
        sql, args = f"SELECT * FROM {table}", ()
        if ticker is not None:
            sql, args = sql + " WHERE ticker = ?", (ticker,)
        return pd.read_sql_query(sql + " ORDER BY 1, 2", con, params=args)


def import_cache(cache_dir: Path, db_path: Path = DEFAULT_DB) -> int:
    """Record every cached snapshot (seen on its fetch day). Unreadable files are skipped."""
    n = 0
    for path in sorted(Path(cache_dir).glob("*.pkl")):
        try:
            with open(path, "rb") as f:
                snap = pickle.load(f)
        except Exception:
            continue
        if not isinstance(snap, dict):
            continue
        seen = snap.get("fetched_at") or datetime.fromtimestamp(path.stat().st_mtime).date()
        record(path.stem, snap, seen, db_path)
        n += 1
    return n


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--import-cache", action="store_true")
    args = ap.parse_args()
    if args.import_cache:
        from core.yf_cache import CACHE_DIR
        print(f"Recorded {import_cache(CACHE_DIR)} cached Yahoo snapshots in {DEFAULT_DB}")
