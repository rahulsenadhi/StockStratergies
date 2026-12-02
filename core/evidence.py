"""How sure can we be about a strategy's past results?

Past results come from a limited number of trades, so the same rule could have shown a different win
rate or average by luck. This module gives:
  * the 95% range of the win rate (Wilson interval),
  * the 95% range of the average return per trade (bootstrap: re-draw the trades 5,000 times with a
    fixed seed, so every run gives the same answer),
  * a plain verdict with fixed rules, chosen before looking at any strategy's numbers:
      too_few   fewer than 30 trades: too few to judge
      loses     the whole average range is below zero
      unproven  the average range includes zero (could be no gain or a loss)
      some      the average range is above zero, but fewer than 100 trades
      strong    the average range is above zero with 100 or more trades
Returns are per trade in percent. No file writes.
"""
from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pandas as pd

MIN_TO_JUDGE = 30
STRONG_N = 100
Z95 = 1.959964
BOOT_DRAWS = 5000
SEED = 20261202
RETURN_COLUMNS = ("PnL_Pct", "return_pct", "pnl_pct", "Return_Pct")
OPEN_WORDS = {"OPEN"}

VERDICT_TEXT = {
    "too_few": "Too few {unit} to judge ({n})",
    "loses": "Loses on average: the likely range is below zero",
    "unproven": "Not proven: the average could be zero or a loss",
    "some": "Some evidence: the average is above zero, but only {n} {unit}",
    "strong": "Strong evidence: the average is above zero over {n} {unit}",
}


def wilson(wins: int, n: int) -> tuple[float | None, float | None]:
    """95% range of a win rate (fractions)."""
    if n <= 0:
        return None, None
    p = wins / n
    denom = 1 + Z95 ** 2 / n
    centre = (p + Z95 ** 2 / (2 * n)) / denom
    half = Z95 * math.sqrt(p * (1 - p) / n + Z95 ** 2 / (4 * n * n)) / denom
    return centre - half, centre + half


def mean_range(values: list[float]) -> tuple[float, float]:
    """95% bootstrap range of the average (fixed seed)."""
    arr = np.asarray(values, dtype=float)
    rng = np.random.default_rng(SEED)
    means = arr[rng.integers(0, len(arr), size=(BOOT_DRAWS, len(arr)))].mean(axis=1)
    lo, hi = np.percentile(means, [2.5, 97.5])
    return float(lo), float(hi)


def _verdict(n: int, lo: float | None, hi: float | None) -> str:
    if n < MIN_TO_JUDGE:
        return "too_few"
    if hi is not None and hi < 0:
        return "loses"
    if lo is None or lo <= 0:
        return "unproven"
    return "strong" if n >= STRONG_N else "some"


def evidence(values: list[float], unit: str) -> dict:
    """Ranges and verdict for per-trade (or per-month) % returns."""
    vals = [float(v) for v in values if v is not None and math.isfinite(float(v))]
    n = len(vals)
    out = {"n": n, "unit": unit, "win_pct": None, "win_lo": None, "win_hi": None,
           "mean": None, "mean_lo": None, "mean_hi": None}
    if n:
        wins = sum(v > 0 for v in vals)
        lo, hi = wilson(wins, n)
        out.update({"win_pct": round(wins / n * 100, 2), "win_lo": round(lo * 100, 2), "win_hi": round(hi * 100, 2),
                    "mean": round(sum(vals) / n, 2)})
        if n >= 2:
            mlo, mhi = mean_range(vals)
            out.update({"mean_lo": round(mlo, 2), "mean_hi": round(mhi, 2)})
    verdict = _verdict(n, out["mean_lo"], out["mean_hi"])
    return {**out, "verdict": verdict, "text": VERDICT_TEXT[verdict].format(n=n, unit=unit)}


def trade_returns(path: Path) -> list[float] | None:
    """Closed-trade % returns from a strategy's trades file, or None when it has no per-trade returns."""
    try:
        df = pd.read_csv(path)
    except (OSError, ValueError):
        return None
    col = next((c for c in RETURN_COLUMNS if c in df.columns), None)
    if col is None:
        return None
    for flag in ("Status", "Result"):
        if flag in df.columns:
            df = df[~df[flag].astype(str).str.upper().isin(OPEN_WORDS)]
    return [float(v) for v in pd.to_numeric(df[col], errors="coerce").dropna()]


def monthly_returns(eq: pd.Series) -> list[float]:
    """Month-to-month % change of a simulated account (for strategies without per-trade returns)."""
    m = eq.dropna().sort_index().resample("ME").last().dropna()
    return [float(x) for x in (m.pct_change().dropna() * 100)]
