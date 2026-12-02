"""Momentum Edge on 2005-2026 NSE history, including companies that were later delisted.

  .venv/Scripts/python.exe research_momentum_long.py --start 2005-01-01 --end 2017-12-31     # never-tuned years
  .venv/Scripts/python.exe research_momentum_long.py --start 2015-01-01 --end 2026-12-31     # tuned years
  add --portfolio for the cash-limited portfolio as well (needs more memory)

Needs data/nse_long (research_bhavcopy_panel.py). The live backtest uses today's listed stocks only, and
keeps a stock for its whole history only if its LATEST price is at least Rs 50 and its LATEST 30-day
volume is high: companies that collapsed are never tested. Here the same strategy code
(momentum_edge_backtest, core.factor_signals) runs on data/nse_long with those two checks applied on
each signal day instead (price >= Rs 50 and 30-day average volume >= 100,000 known that day). Nothing in
the strategy files changes.

Memory: one stock is read, its indicators computed (cached as parquet), its signals kept and the rest
dropped. The portfolio (--portfolio) needs every tradable stock at once: only stocks that could ever be
bought are loaded, with prices stored as float32 (about 7 significant digits; research only).

Reported (per signal after charges; portfolio before charges, as the live backtest):
  * before 2017: years never used to choose any rule; 2017 on: the years the rules were tuned on
  * stocks that no longer trade today vs stocks that still do
Nifty from Yahoo starts Sep 2007, so with the 200-day market filter trading starts mid-2008.
"""
from __future__ import annotations

import gc
import json
import sys
from concurrent.futures import ThreadPoolExecutor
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
DAYS = ROOT / "data" / "nse_bhavcopy"
OUT = ROOT / "momentum_long_research_{start}_{end}.json"
ETF_MARKS = ("ETF", "BEES", "GOLD", "LIQUID", "NIFTY", "SENSEX")   # funds, not companies
MIN_PRICE = 50.0
MIN_VOLUME = 100_000
VOLUME_DAYS = 30
SPLIT = date(2017, 1, 1)
THREADS = 2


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


def trading_days(folder: Path, start: str, end: str) -> list[pd.Timestamp]:
    """NSE trading days in the window: the saved daily files (holidays are saved as .holiday)."""
    a, b = start.replace("-", ""), end.replace("-", "")
    return [pd.Timestamp(f.stem) for f in sorted(folder.glob("*.csv")) if f.stem.isdigit() and a <= f.stem <= b]


def is_fund(ticker: str) -> bool:
    return any(m in ticker.upper() for m in ETF_MARKS)


def slim(ind: pd.DataFrame) -> pd.DataFrame:
    """Copy with float64 columns as float32 (half the memory)."""
    cols = [c for c in ind.columns if ind[c].dtype == np.float64]
    return ind.astype({c: np.float32 for c in cols})


def scan_stock(path: Path, start: str, end: str, cfg: dict, cache_dir: Path, ctx) -> tuple | None:
    """One stock: (ticker, closed signals, could ever be bought), or None if a fund or under a year of data."""
    ticker = path.stem
    if is_fund(ticker):
        return None
    df = meb._load_csv(path)
    if df is None:
        return None
    part = df.loc[start:end]
    if len(part) < cfg["min_bars"]:
        return None
    _, ind = meb._compute_one_cached((ticker, part, cfg, cache_dir / f"{ticker}.parquet", path.stat().st_mtime))
    if ind is None:
        return ticker, [], False
    costs, bull, next_global, last_date = ctx
    sigs = [s for s in fs._ticker_signals(ticker, ind, cfg, costs, bull, next_global, last_date) if s.status == "closed"]
    return ticker, sigs, bool(np.asarray(fs._entry_eligibility(ind, cfg)).any())


def _prepare_cache(cfg: dict, start: str, end: str) -> Path:
    cache = ROOT / "data" / f"indicator_cache_long_{start[:4]}_{end[:4]}"
    cache.mkdir(parents=True, exist_ok=True)
    sentinel, h = cache / ".cfg_hash", meb._cfg_hash(cfg)
    if sentinel.exists() and sentinel.read_text().strip() != h:
        for f in cache.glob("*.parquet"):
            f.unlink(missing_ok=True)
    sentinel.write_text(h)
    return cache


def scan_all(cfg: dict, start: str, end: str, cache: Path, regime) -> tuple[list, list[str], int]:
    days = trading_days(DAYS, start, end)
    ctx = (_costs(), fs._bull_by_date(regime, days, cfg), {d: days[k + 1] for k, d in enumerate(days[:-1])}, days[-1])
    paths = [p for p in sorted(LONG.glob("*.csv")) if not p.stem.startswith("^")]
    signals, tradable, scanned = [], [], 0
    with ThreadPoolExecutor(max_workers=THREADS) as pool:
        for k, got in enumerate(pool.map(lambda p: scan_stock(p, start, end, cfg, cache, ctx), paths), 1):
            if got is not None:
                scanned += 1
                signals += got[1]
                if got[2]:
                    tradable.append(got[0])
            if k % 500 == 0:
                print(f"  {k}/{len(paths)} files, {scanned} stocks, {len(signals)} signals", file=sys.stderr, flush=True)
                gc.collect()
    return signals, tradable, scanned


def portfolio(tradable: list[str], cache: Path, regime, cfg: dict, bench: pd.Series) -> dict:
    indicators = {t: slim(meb._normalize_indicator_dtypes(pd.read_parquet(cache / f"{t}.parquet"))) for t in tradable}
    trades, curve = meb.run_backtest(indicators, regime, cfg)
    del indicators
    eq = pd.DataFrame(curve).set_index("Date")["Equity"]
    if trades:
        first = pd.Timestamp(min(t["Entry_Date"] for t in trades)) - pd.Timedelta(days=1)
        eq = eq[eq.index >= first]
    b = bench.reindex(eq.index, method="ffill")
    split = pd.Timestamp(SPLIT)
    return {"start": str(eq.index[0].date()), "end": str(eq.index[-1].date()), "trades": len(trades),
            "cagr": _cagr(eq), "max_dd": round(float((eq / eq.cummax() - 1).min() * 100), 1),
            "cagr_before_2017": _cagr(eq[eq.index < split]), "cagr_2017_on": _cagr(eq[eq.index >= split]),
            "nifty_cagr": _cagr(b), "nifty_cagr_before_2017": _cagr(b[b.index < split]),
            "nifty_cagr_2017_on": _cagr(b[b.index >= split])}


def _stats(rets: list[float]) -> dict:
    e = evidence(rets, "signals")
    return {k: e[k] for k in ("n", "win_pct", "win_lo", "win_hi", "mean", "mean_lo", "mean_hi", "verdict", "text")}


def _cagr(eq: pd.Series) -> float | None:
    if len(eq) < 2:
        return None
    yrs = (eq.index[-1] - eq.index[0]).days / 365.25
    return round(((eq.iloc[-1] / eq.iloc[0]) ** (1 / yrs) - 1) * 100, 1) if yrs > 0.5 else None


def signal_report(signals: list) -> dict:
    alive = {p.stem for p in (ROOT / "data" / "nse_bse").glob("*.csv")}
    rows = pd.DataFrame([{"ticker": s.ticker, "day": s.signal_date, "ret": s.net_return_pct, "alive": s.ticker in alive}
                         for s in signals], columns=["ticker", "day", "ret", "alive"])
    by_year = {str(y): _stats(list(g["ret"])) for y, g in rows.groupby(rows["day"].map(lambda d: d.year))}
    return {"all": _stats(list(rows["ret"])),
            "before_2017_never_used_for_tuning": _stats(list(rows.loc[rows["day"] < SPLIT, "ret"])),
            "2017_on_tuned_on": _stats(list(rows.loc[rows["day"] >= SPLIT, "ret"])),
            "stocks_still_listed": _stats(list(rows.loc[rows["alive"], "ret"])),
            "stocks_gone_today": _stats(list(rows.loc[~rows["alive"], "ret"])),
            "by_year": by_year}


def main(argv: list[str] | None = None) -> int:
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", default="2005-01-01")
    ap.add_argument("--end", default="2026-12-31")
    ap.add_argument("--portfolio", action="store_true")
    args = ap.parse_args(argv)
    ensure_nifty()
    cfg = long_cfg()
    cache = _prepare_cache(cfg, args.start, args.end)
    bench = meb.load_benchmark(cfg)
    regime = meb.build_regime_series(bench, cfg)
    base = meb._entry_eligibility
    meb._entry_eligibility = fs._entry_eligibility = with_liquidity(base)
    try:
        signals, tradable, scanned = scan_all(cfg, args.start, args.end, cache, regime)
        res = {"generated": date.today().isoformat(), "window": [args.start, args.end], "stocks_scanned": scanned,
               "stocks_ever_buyable": len(tradable), "signals": signal_report(signals)}
        del signals
        gc.collect()
        if args.portfolio:
            res["portfolio"] = portfolio(tradable, cache, regime, cfg, bench)
    finally:
        meb._entry_eligibility = fs._entry_eligibility = base
    res["notes"] = ["Per-signal returns after charges; portfolio returns before charges (as the live backtest).",
                    "Liquidity checks use data known on the signal day.",
                    "A symbol NSE renamed counts as two stocks; 'gone today' = not in today's data/nse_bse folder."]
    Path(str(OUT).format(start=args.start[:4], end=args.end[:4])).write_text(json.dumps(res, indent=1, default=str), encoding="utf-8")
    print(json.dumps(res, indent=1, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
