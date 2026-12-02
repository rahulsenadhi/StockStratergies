"""Momentum Edge on 2005-2026 NSE history, including companies that were later delisted.

  .venv/Scripts/python.exe research_momentum_long.py      # needs data/nse_long (research_bhavcopy_panel.py)

The live backtest uses today's listed stocks only, and keeps a stock for its whole history only if its
LATEST price is at least Rs 50 and its LATEST 30-day volume is high: companies that collapsed are
never tested. Here the same strategy code (momentum_edge_backtest, core.factor_signals) runs on
data/nse_long with those two checks applied on each signal day instead (price >= Rs 50 and 30-day
average volume >= 100,000 known that day). Nothing in the strategy files changes.

Reported (per signal after charges, and the cash-limited portfolio):
  * 2008-2016: years never used to choose any rule (a fair test of the 1 Dec 2026 filters)
  * 2017-2026: the years the rules were tuned on
  * stocks that no longer trade today vs stocks that still do
Nifty from Yahoo starts Sep 2007, so with the 200-day market filter trading starts mid-2008.
"""
from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

import momentum_edge_backtest as meb
from core import factor_signals as fs
from core.evidence import evidence
from research_factors import _costs

ROOT = Path(__file__).resolve().parent
LONG = ROOT / "data" / "nse_long"
OUT = ROOT / "momentum_long_research.json"
MIN_PRICE = 50.0
MIN_VOLUME = 100_000
VOLUME_DAYS = 30
SPLIT = date(2017, 1, 1)


def ensure_nifty() -> None:
    path = LONG / "^NSEI.csv"
    if path.exists():
        return
    import yfinance as yf
    df = yf.download("^NSEI", start="2005-01-01", progress=False, multi_level_index=False, auto_adjust=True)
    df[["Open", "High", "Low", "Close", "Volume"]].to_csv(path, index_label="Date")


def long_cfg() -> dict:
    return {**meb.CFG, "data_folder_full": str(LONG), "universe_file": "", "benchmark_file_full": str(LONG / "^NSEI.csv"),
            "min_close_price": 0.0, "min_avg_volume": 0}


def liquid_then(ind: pd.DataFrame) -> np.ndarray:
    """Price and 30-day average volume known on each day (no later data)."""
    vol = ind["volume"].rolling(VOLUME_DAYS).mean()
    return ((ind["close"] >= MIN_PRICE) & (vol >= MIN_VOLUME)).to_numpy()


def with_liquidity(base):
    def elig(ind: pd.DataFrame, cfg: dict) -> np.ndarray:
        return base(ind, cfg) & liquid_then(ind)
    return elig


def _stats(rets: list[float]) -> dict:
    e = evidence(rets, "signals")
    return {k: e[k] for k in ("n", "win_pct", "win_lo", "win_hi", "mean", "mean_lo", "mean_hi", "verdict", "text")}


def _cagr(eq: pd.Series) -> float | None:
    if len(eq) < 2:
        return None
    yrs = (eq.index[-1] - eq.index[0]).days / 365.25
    return round(((eq.iloc[-1] / eq.iloc[0]) ** (1 / yrs) - 1) * 100, 1) if yrs > 0.5 else None


def main() -> int:
    ensure_nifty()
    cfg = long_cfg()
    meb.CACHE_DIR = ROOT / "data" / "indicator_cache_long"
    base = meb._entry_eligibility
    meb._entry_eligibility = fs._entry_eligibility = with_liquidity(base)
    try:
        ohlcv, mtimes = meb.load_ohlcv(cfg)
        bench = meb.load_benchmark(cfg)
        regime = meb.build_regime_series(bench, cfg)
        indicators = meb.load_indicators_parallel(ohlcv, mtimes, cfg)
        signals = [s for s in fs.momentum_signals(indicators, regime, cfg, _costs()) if s.status == "closed"]
        trades, curve = meb.run_backtest(indicators, regime, cfg)
    finally:
        meb._entry_eligibility = fs._entry_eligibility = base
    alive = {p.stem for p in (ROOT / "data" / "nse_bse").glob("*.csv")}
    rows = pd.DataFrame([{"ticker": s.ticker, "day": s.signal_date, "ret": s.net_return_pct,
                          "alive": s.ticker in alive} for s in signals])
    eq = pd.DataFrame(curve).set_index("Date")["Equity"]
    if trades:
        first = pd.Timestamp(min(t["Entry_Date"] for t in trades)) - pd.Timedelta(days=1)
        eq = eq[eq.index >= first]
    b = bench.reindex(eq.index, method="ffill")
    split = pd.Timestamp(SPLIT)
    res = {
        "generated": date.today().isoformat(), "stocks_loaded": len(ohlcv), "stocks_with_indicators": len(indicators),
        "signals": {"all": _stats(list(rows["ret"])),
                    "2008_2016_never_used_for_tuning": _stats(list(rows.loc[rows["day"] < SPLIT, "ret"])),
                    "2017_2026_tuned_on": _stats(list(rows.loc[rows["day"] >= SPLIT, "ret"])),
                    "stocks_still_listed": _stats(list(rows.loc[rows["alive"], "ret"])),
                    "stocks_gone_today": _stats(list(rows.loc[~rows["alive"], "ret"]))},
        "portfolio": {"start": str(eq.index[0].date()), "end": str(eq.index[-1].date()), "trades": len(trades),
                      "cagr": _cagr(eq), "max_dd": round(float((eq / eq.cummax() - 1).min() * 100), 1),
                      "cagr_2008_2016": _cagr(eq[eq.index < split]), "cagr_2017_2026": _cagr(eq[eq.index >= split]),
                      "nifty_cagr": _cagr(b), "nifty_cagr_2008_2016": _cagr(b[b.index < split]),
                      "nifty_cagr_2017_2026": _cagr(b[b.index >= split])},
        "notes": ["Per-signal returns after charges; portfolio returns before charges (as the live backtest).",
                  "Liquidity checks use data known on the signal day.",
                  "A symbol NSE renamed counts as two stocks; 'gone today' = not in today's data/nse_bse folder."],
    }
    OUT.write_text(json.dumps(res, indent=1, default=str), encoding="utf-8")
    print(json.dumps(res, indent=1, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
