"""PEAD candidate list: stocks big and liquid enough to check on Yahoo, picked from local prices."""
from pathlib import Path

import pandas as pd

import pead_candidates as pc


def _prices(folder: Path, ticker: str, days: int, close: float, volume: float) -> None:
    idx = pd.bdate_range("2020-01-01", periods=days)
    pd.DataFrame({"Open": close, "High": close, "Low": close, "Close": close, "Volume": volume},
                 index=pd.Index(idx, name="Date")).to_csv(folder / f"{ticker}.csv")


def _setup(tmp_path: Path):
    prices = tmp_path / "prices"
    prices.mkdir()
    _prices(prices, "BIG.NS", 1300, 1000.0, 50_000)      # 5 cr a day, 5+ years
    _prices(prices, "THIN.NS", 1300, 10.0, 1_000)        # 0.01 cr a day
    _prices(prices, "YOUNG.NS", 300, 1000.0, 50_000)     # liquid but only ~1 year of prices
    _prices(prices, "OLD.NS", 1300, 1000.0, 50_000)      # in the old list too
    universe = tmp_path / "combined.csv"
    pd.DataFrame({"Symbol": ["BIG.NS", "THIN.NS", "YOUNG.NS", "NOPRICE.NS", "OLD.NS"]}).to_csv(universe, index=False)
    old = tmp_path / "universe.csv"
    pd.DataFrame({"yf_ticker": ["OLD.NS", "LEGACY.NS"]}).to_csv(old, index=False)
    return universe, prices, old


def test_keeps_liquid_stocks_with_five_years_of_prices(tmp_path):
    universe, prices, old = _setup(tmp_path)
    got = pc.build_candidates(universe, prices, old, min_traded_cr=2.0, min_days=1250)
    assert "BIG.NS" in got
    assert "THIN.NS" not in got          # too little trading
    assert "YOUNG.NS" not in got         # listed too recently
    assert "NOPRICE.NS" not in got       # no local prices


def test_old_list_is_always_kept(tmp_path):
    universe, prices, old = _setup(tmp_path)
    got = pc.build_candidates(universe, prices, old, min_traded_cr=2.0, min_days=1250)
    assert {"OLD.NS", "LEGACY.NS"} <= set(got)
    assert got == sorted(set(got))       # sorted, no duplicates


def test_write_and_read_round_trip(tmp_path):
    out = tmp_path / "pead_candidates.csv"
    pc.write_candidates(out, ["B.NS", "A.NS"])
    assert pc.read_candidates(out) == ["A.NS", "B.NS"]


def test_ready_keeps_only_stocks_already_fetched_from_yahoo(tmp_path):
    cache = tmp_path / "cache"
    cache.mkdir()
    (cache / "A.NS.pkl").write_bytes(b"x")
    assert pc.ready(["A.NS", "B.NS"], cache_dir=cache) == ["A.NS"]


def _snap_file(cache, ticker, earnings, info, age_days=0, errors=()):
    import os
    import pickle
    import time
    path = cache / f"{ticker}.pkl"
    path.write_bytes(pickle.dumps({"earnings_dates": earnings, "info": info, "income_stmt": None,
                                   "errors": list(errors)}))
    old = time.time() - age_days * 86400
    os.utime(path, (old, old))


def test_stock_without_yahoo_results_is_not_ready_for_a_week(tmp_path):
    """Yahoo lists no result dates for some stocks (e.g. 3MINDIA); asking daily wastes calls."""
    cache = tmp_path / "cache"
    cache.mkdir()
    _snap_file(cache, "NORES.NS", None, {"marketCap": 1})
    _snap_file(cache, "OLDNORES.NS", None, {"marketCap": 1}, age_days=8)
    _snap_file(cache, "REFUSED.NS", None, {})             # empty info: Yahoo refused, retry soon
    _snap_file(cache, "GOOD.NS", "dates", {"marketCap": 1})
    _snap_file(cache, "THROTTLED.NS", None, {"marketCap": 1}, errors=["earnings_dates"])
    assert pc.no_yahoo_results("THROTTLED.NS", cache_dir=cache) is False
    assert pc.no_yahoo_results("NORES.NS", cache_dir=cache) is True
    assert pc.no_yahoo_results("OLDNORES.NS", cache_dir=cache) is False
    assert pc.no_yahoo_results("REFUSED.NS", cache_dir=cache) is False
    assert pc.no_yahoo_results("GOOD.NS", cache_dir=cache) is False
    assert pc.no_yahoo_results("MISSING.NS", cache_dir=cache) is False
    assert pc.ready(["GOOD.NS", "NORES.NS", "REFUSED.NS"], cache_dir=cache) == ["GOOD.NS", "REFUSED.NS"]
