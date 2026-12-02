"""research_momentum_long: Momentum Edge on 2005-2026 NSE history, one stock in memory at a time."""
import numpy as np
import pandas as pd
import pytest

import research_momentum_long as rml


def test_trading_days_are_the_saved_day_files_inside_the_window(tmp_path):
    for name in ("20161230.csv", "20170102.csv", "20170103.csv", "20170104.holiday", "20180101.csv", "notes.csv"):
        (tmp_path / name).write_text("x", encoding="utf-8")
    got = rml.trading_days(tmp_path, "2017-01-01", "2017-12-31")
    assert got == [pd.Timestamp("2017-01-02"), pd.Timestamp("2017-01-03")]


def test_funds_are_recognised_by_name():
    assert rml.is_fund("NIFTYBEES.NS") and rml.is_fund("GOLDETF.NS") and rml.is_fund("LIQUIDBEES.NS")
    assert not rml.is_fund("TCS.NS") and not rml.is_fund("RELIANCE.NS")


def test_slim_halves_float_columns_and_keeps_the_rest():
    ind = pd.DataFrame({"close": [1.5, 2.5], "had_ema_dip": [True, False], "entry_type": ["a", "b"]})
    out = rml.slim(ind)
    assert out["close"].dtype == np.float32 and out["had_ema_dip"].dtype == bool
    assert list(out["entry_type"]) == ["a", "b"]
    assert ind["close"].dtype == np.float64                     # input not changed


def _csv(path, n):
    idx = pd.bdate_range("2010-01-01", periods=n)
    px = np.linspace(100, 200, n)
    pd.DataFrame({"Open": px, "High": px, "Low": px, "Close": px, "Volume": 1e6}, index=idx).to_csv(path, index_label="Date")


def test_scan_stock_trims_to_the_window_and_returns_closed_signals_only(tmp_path, monkeypatch):
    path = tmp_path / "ABC.NS.csv"
    _csv(path, 600)
    seen = {}

    def fake_compute(args):
        ticker, df, *_ = args
        seen["rows"], seen["first"] = len(df), df.index[0]
        return ticker, pd.DataFrame({"close": df["Close"].to_numpy()}, index=df.index)

    class S:
        def __init__(self, status):
            self.status = status
    monkeypatch.setattr(rml.meb, "_compute_one_cached", fake_compute)
    monkeypatch.setattr(rml.fs, "_ticker_signals", lambda *a: [S("closed"), S("open")])
    monkeypatch.setattr(rml.fs, "_entry_eligibility", lambda ind, cfg: np.array([False, True]))
    got = rml.scan_stock(path, "2010-06-01", "2012-12-31", {"min_bars": 252}, tmp_path, ctx=(None, {}, {}, None))
    ticker, sigs, eligible = got
    assert ticker == "ABC.NS" and [s.status for s in sigs] == ["closed"] and eligible is True
    assert seen["first"] >= pd.Timestamp("2010-06-01")


def test_scan_stock_skips_short_histories_and_funds(tmp_path):
    short = tmp_path / "NEW.NS.csv"
    _csv(short, 100)
    assert rml.scan_stock(short, "2010-01-01", "2012-12-31", {"min_bars": 252}, tmp_path, ctx=None) is None
    fund = tmp_path / "NIFTYBEES.NS.csv"
    _csv(fund, 600)
    assert rml.scan_stock(fund, "2010-01-01", "2012-12-31", {"min_bars": 252}, tmp_path, ctx=None) is None


def test_liquidity_uses_only_data_known_that_day():
    ind = pd.DataFrame({"close": [40.0] + [60.0] * 31, "volume": [200_000.0] * 32})
    ok = rml.liquid_then(ind)
    assert not ok[0] and not ok[28] and ok[29] and ok[31]       # 30-day average needs 30 days
