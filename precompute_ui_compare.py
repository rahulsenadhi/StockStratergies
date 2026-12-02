"""Save the Compare past results page data (ui_compare.json) for the Next.js desk.

For every strategy in strategies_index.json: calendar-year return and worst fall from a high in that
year, from its saved simulated account (equity_csv; a year where the account never moved is "flat":
no trades yet); Nifty 50 for the same years; and a growth chart
(% since each strategy's own start, month-end points). Years a strategy only partly covers are marked.
Reads saved files only.

  python precompute_ui_compare.py
"""
from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path

import pandas as pd

from core.evidence import evidence, monthly_returns, trade_returns
from core.kpis import KpiError, _equity_series, _read_csv, resolve_equity_col
from core.portfolio import _atomic_write

ROOT = Path(__file__).resolve().parent
OUT_NAME = "ui_compare.json"
VERSION = 1
NIFTY_CSV = Path("data") / "nse_bse" / "^NSEI.csv"
PLAIN_NAMES = {"monthly_rotation": "Monthly rotation", "momentum_edge": "Momentum", "ipo_edge": "IPO", "pead": "PEAD"}
COLOURS = ["#2f7d6d", "#c0602b", "#5b6abf", "#b2448a", "#8a7a2b", "#3d8fb8"]
FIRST_DAYS = 10            # a start within the first 10 days of January covers the whole year
LAST_DAYS_FROM = 20        # an end from 20 December covers the whole year
YEAR_KEYS = ("ret", "worst_fall", "partial", "flat")
MONTHLY_RESEARCH = "monthly_longer_research.json"     # research_monthly_longer.py
MOMENTUM_RESEARCH = "momentum_long_research_2005_2017.json"   # research_momentum_long.py, never-tuned years
PEAD_RESEARCH = "pead_long_research.json"                   # research_pead_long.py
VERDICT_WORDS = {"strong": "Strong evidence.", "some": "Some evidence.", "unproven": "Not proven.",
                 "loses": "Loses on average.", "too_few": "Too few months to judge."}


def yearly(eq: pd.Series, today: pd.Timestamp) -> list[dict]:
    """Calendar-year % return (from the previous year's last value) and worst fall from a high within each year."""
    eq = eq.dropna().sort_index()
    drawdown = (eq / eq.cummax() - 1) * 100
    out, prev = [], float(eq.iloc[0])
    for year, part in eq.groupby(eq.index.year):
        last = float(part.iloc[-1])
        start, end = part.index[0], part.index[-1]
        partial = ((not out and (start.month, start.day) > (1, FIRST_DAYS)) or year == today.year
                   or (end.month, end.day) < (12, LAST_DAYS_FROM))
        flat = bool(part.nunique() == 1 and float(part.iloc[0]) == prev)      # no trades: the account never moved
        out.append({"year": int(year), "ret": round((last / prev - 1) * 100, 2),
                    "worst_fall": round(min(0.0, float(drawdown[part.index].min())), 2), "partial": bool(partial),
                    "flat": flat})
        prev = last
    return out


def _growth(eq: pd.Series) -> list[list]:
    monthly = eq.resample("ME").last().dropna()
    pts = [(eq.index[0], float(eq.iloc[0]))] + [(d, float(v)) for d, v in monthly.items() if d > eq.index[0]]
    base = float(eq.iloc[0])
    return [[d.strftime("%Y-%m-%d"), round((v / base - 1) * 100, 2)] for d, v in pts]


def _strategy(root: Path, s: dict, colour: str, today: pd.Timestamp) -> tuple[dict, dict | None]:
    sid = str(s.get("id"))
    row = {"id": sid, "name": PLAIN_NAMES.get(sid, s.get("name", sid)), "years": {}, "start": None, "end": None,
           "cagr": None, "max_dd": None, "error": None, "evidence": None}
    try:
        df = _read_csv(root / str(s.get("equity_csv", "")))
        eq = _equity_series(df, resolve_equity_col(df, s.get("equity_col")))
    except (KpiError, OSError, ValueError, TypeError) as exc:
        return {**row, "error": str(exc)[:200]}, None
    yrs = (eq.index[-1] - eq.index[0]).days / 365.25
    cagr = ((eq.iloc[-1] / eq.iloc[0]) ** (1 / yrs) - 1) * 100 if yrs > 0 else None
    row.update({"years": {str(y["year"]): {k: y[k] for k in YEAR_KEYS} for y in yearly(eq, today)},
                "start": eq.index[0].strftime("%Y-%m-%d"), "end": eq.index[-1].strftime("%Y-%m-%d"),
                "cagr": round(float(cagr), 2) if cagr is not None else None,
                "max_dd": round(float((eq / eq.cummax() - 1).min() * 100), 2), "evidence": _evidence(root, s, eq)})
    return row, {"name": row["name"], "colour": colour, "dash": False, "points": _growth(eq)}


def _evidence(root: Path, s: dict, eq: pd.Series) -> dict:
    """Ranges and verdict (core.evidence) from closed trades, else from monthly account changes."""
    trades = trade_returns(root / str(s["trades_csv"])) if s.get("trades_csv") else None
    return evidence(trades, "trades") if trades else evidence(monthly_returns(eq), "months")


def _nifty(root: Path, years: list[int], today: pd.Timestamp) -> dict:
    try:
        df = pd.read_csv(root / NIFTY_CSV, usecols=["Date", "Close"])
        eq = df.assign(Date=pd.to_datetime(df["Date"], errors="coerce")).dropna().set_index("Date")["Close"].astype(float)
    except (OSError, ValueError, KeyError) as exc:
        return {"years": {}, "error": str(exc)[:200]}
    eq = eq[eq.index.year >= (min(years) - 1)] if years else eq
    by_year = {str(y["year"]): {k: y[k] for k in YEAR_KEYS} for y in yearly(eq, today)}
    return {"years": {k: v for k, v in by_year.items() if int(k) in years}, "error": None}


def build(root: Path, today: pd.Timestamp) -> dict:
    try:
        index = json.loads((root / "strategies_index.json").read_text(encoding="utf-8")).get("strategies", [])
    except (OSError, ValueError):
        index = []
    rows, chart = [], []
    for i, s in enumerate(x for x in index if isinstance(x, dict) and x.get("id")):
        row, trace = _strategy(root, s, COLOURS[i % len(COLOURS)], today)
        rows.append(row)
        if trace:
            chart.append(trace)
    years = sorted({int(y) for r in rows for y in r["years"]})
    nifty = _nifty(root, years, today)
    rows = [{**r, "beat_nifty": _beat(r["years"], nifty["years"]), "warning": _warning(root, r["id"])} for r in rows]
    return {"version": VERSION, "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "years": years, "strategies": rows, "nifty": nifty, "chart": chart}


def _pct(v: float) -> str:
    return f"{v:+.1f}%"


def _momentum_warning(root: Path) -> str | None:
    try:
        s = json.loads((root / MOMENTUM_RESEARCH).read_text(encoding="utf-8"))["signals"]["before_2017_never_used_for_tuning"]
        return (f"Tested 2005-2016 on every NSE stock, including companies that later closed (years never used to set "
                f"the rules): {s['n']} signals, average {_pct(s['mean'])} each after charges (likely {_pct(s['mean_lo'])} "
                f"to {_pct(s['mean_hi'])}), {s['win_pct']:.0f}% made money. {VERDICT_WORDS.get(s['verdict'], '')}").strip()
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _pead_warning(root: Path) -> str | None:
    try:
        res = json.loads((root / PEAD_RESEARCH).read_text(encoding="utf-8"))
        a = res["big_positive_open_ok (closest to live PEAD)"]["over_nifty"]
        e = res["live_like_2008_2020"]["over_nifty"]
        down = res.get("live_like_market_down", {}).get("over_nifty")
        weak = f" When Nifty was below its 200-day average: {_pct(down['mean'])}." if down else ""
        return (f"Tested 2008-2025 on every NSE result (the idea, using the price jump as the surprise): {a['n']:,} trades, "
                f"{_pct(a['mean'])} vs Nifty each (likely {_pct(a['mean_lo'])} to {_pct(a['mean_hi'])}). "
                f"Before 2021 only {_pct(e['mean'])} (likely {_pct(e['mean_lo'])} to {_pct(e['mean_hi'])}).{weak} "
                f"Expect less than the recent results.")
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _warning(root: Path, sid: str) -> str | None:
    """Research that changes how far the saved results can be trusted (None when there is none)."""
    if sid == "momentum_edge":
        return _momentum_warning(root)
    if sid == "pead":
        return _pead_warning(root)
    if sid != "monthly_rotation":
        return None
    try:
        res = json.loads((root / MONTHLY_RESEARCH).read_text(encoding="utf-8"))
        a, b = res["A_today_nifty50_hindsight"], res["B_top50_traded_point_in_time"]
        verdict = VERDICT_WORDS.get((b.get("monthly_evidence") or {}).get("verdict"), "")
        return (f"Uses today's Nifty 50 list, which already contains the winners. Tested {b['start'][:4]}-{b['end'][:4]} "
                f"without hindsight (the 50 most traded stocks known each month): {b['cagr']:.1f}% a year, worst fall "
                f"{b['max_dd']:.1f}%, vs {b['nifty_cagr']:.1f}% for holding Nifty. With today's list: {a['cagr']:.1f}% a year. "
                f"{verdict}").strip()
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _beat(mine: dict, nifty: dict) -> dict:
    """Full years (not partial, with trades, Nifty known) where the strategy returned more than Nifty."""
    full = [y for y, v in mine.items() if not v["partial"] and not v["flat"] and y in nifty and not nifty[y]["partial"]]
    return {"years": sum(mine[y]["ret"] > nifty[y]["ret"] for y in full), "of": len(full)}


def main(root: Path = ROOT, today: pd.Timestamp | None = None) -> int:
    doc = build(root, today or pd.Timestamp.today())
    _atomic_write(root / OUT_NAME, doc)
    bad = [r["id"] for r in doc["strategies"] if r["error"]]
    print(f"precompute_ui_compare: {len(doc['strategies'])} strategies, years {doc['years'][:1]}..{doc['years'][-1:]}"
          + (f"; not read: {', '.join(bad)}" if bad else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
