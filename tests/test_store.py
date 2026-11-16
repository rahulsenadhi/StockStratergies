import pandas as pd
import numpy as np
import pytest
from pathlib import Path

from core import store
import convert_to_parquet as cvt
from core import data_io


def _make_csv_dataset(tmp_path, monkeypatch, n_tickers=3, n_bars=20):
    csv_dir = tmp_path / "nse_bse"
    csv_dir.mkdir(parents=True)
    dates = pd.bdate_range("2024-01-01", periods=n_bars)
    for i in range(n_tickers):
        closes = np.linspace(100 + i, 130 + i, n_bars)
        pd.DataFrame({
            "Date": dates, "Open": closes, "High": closes * 1.02,
            "Low": closes * 0.98, "Close": closes, "Volume": 1000 + i,
        }).to_csv(csv_dir / f"T{i}.NS.csv", index=False)
    monkeypatch.setattr(cvt, "DATASETS", {"nse_bse": str(csv_dir)})
    monkeypatch.setattr(cvt, "PARQUET_ROOT", str(tmp_path / "parquet"))
    monkeypatch.setattr(store, "DATASETS", {"nse_bse": str(csv_dir)})
    monkeypatch.setattr(store, "PARQUET_ROOT", str(tmp_path / "parquet"))
    return csv_dir


def test_has_store_false_then_true(tmp_path, monkeypatch):
    _make_csv_dataset(tmp_path, monkeypatch)
    assert store.has_store("nse_bse") is False
    cvt.backfill("nse_bse")
    assert store.has_store("nse_bse") is True


def test_load_ohlcv_parquet_matches_csv_loader(tmp_path, monkeypatch):
    csv_dir = _make_csv_dataset(tmp_path, monkeypatch)
    cvt.backfill("nse_bse")

    csv_dict, _ = data_io.load_ohlcv(str(csv_dir))
    pq_dict, mt = store.load_ohlcv_parquet("nse_bse")

    assert set(pq_dict) == set(csv_dict)
    for t in csv_dict:
        a, b = csv_dict[t], pq_dict[t]
        assert list(b.columns) == ["Open", "High", "Low", "Close", "Volume"]
        assert b.index.name == "Date"
        assert len(a) == len(b)
        np.testing.assert_allclose(a["Close"].to_numpy(), b["Close"].to_numpy(), rtol=1e-9)
        assert t in mt


def test_load_ohlcv_parquet_honors_whitelist_skip_minbars(tmp_path, monkeypatch):
    _make_csv_dataset(tmp_path, monkeypatch, n_tickers=3, n_bars=20)
    cvt.backfill("nse_bse")
    only, _ = store.load_ohlcv_parquet("nse_bse", whitelist={"T1.NS"})
    assert set(only) == {"T1.NS"}
    sk, _ = store.load_ohlcv_parquet("nse_bse", skip={"T1.NS"})
    assert "T1.NS" not in sk
    none, _ = store.load_ohlcv_parquet("nse_bse", min_bars=999)
    assert none == {}


def test_get_bars_filters(tmp_path, monkeypatch):
    _make_csv_dataset(tmp_path, monkeypatch, n_tickers=3, n_bars=20)
    cvt.backfill("nse_bse")

    allb = store.get_bars("nse_bse")
    assert {"ticker", "Date"}.issubset(allb.columns)
    assert set(allb["ticker"].unique()) == {"T0.NS", "T1.NS", "T2.NS"}

    sub = store.get_bars("nse_bse", tickers=["T1.NS"], cols=["Close"])
    assert set(sub["ticker"].unique()) == {"T1.NS"}
    assert set(sub.columns) == {"ticker", "Date", "Close"}

    rng = store.get_bars("nse_bse", tickers=["T0.NS"],
                         start="2024-01-10", end="2024-01-15")
    assert rng["Date"].min() >= pd.Timestamp("2024-01-10")
    assert rng["Date"].max() <= pd.Timestamp("2024-01-15")


def test_get_bars_rejects_invalid_cols(tmp_path, monkeypatch):
    _make_csv_dataset(tmp_path, monkeypatch)
    cvt.backfill("nse_bse")
    with pytest.raises(ValueError):
        store.get_bars("nse_bse", cols=["(SELECT 99) AS hack"])


def test_load_ohlcv_fastpath_uses_store_and_matches(tmp_path, monkeypatch):
    csv_dir = _make_csv_dataset(tmp_path, monkeypatch)
    cvt.backfill("nse_bse")
    via_loader, _ = data_io.load_ohlcv(str(csv_dir))
    via_store, _ = store.load_ohlcv_parquet("nse_bse")
    assert set(via_loader) == set(via_store)
    for t in via_store:
        np.testing.assert_allclose(
            via_loader[t]["Close"].to_numpy(),
            via_store[t]["Close"].to_numpy(), rtol=1e-9)


# ---------------------------------------------------------------------------
# Ticker names must come back exactly as the CSV file stems. Hive partitioning
# URL-decodes folder names, so `ticker=M%26M.NS` used to come back as `M&M.NS`:
# whitelists missed it, callers keyed by CSV stem missed it, and mtime read 0.0.
# ---------------------------------------------------------------------------

def _add_encoded_ticker(csv_dir, stem="M%26M.NS", n_bars=20):
    dates = pd.bdate_range("2024-01-01", periods=n_bars)
    closes = np.linspace(500, 600, n_bars)
    pd.DataFrame({"Date": dates, "Open": closes, "High": closes, "Low": closes,
                  "Close": closes, "Volume": 1}).to_csv(csv_dir / f"{stem}.csv", index=False)


def test_load_ohlcv_parquet_keeps_csv_stem_for_encoded_ticker(tmp_path, monkeypatch):
    csv_dir = _make_csv_dataset(tmp_path, monkeypatch, n_tickers=1)
    _add_encoded_ticker(csv_dir)
    cvt.backfill("nse_bse")

    out, mt = store.load_ohlcv_parquet("nse_bse")

    assert set(out) == {"T0.NS", "M%26M.NS"}
    assert mt["M%26M.NS"] > 0
    assert out["M%26M.NS"]["Close"].iloc[-1] == pytest.approx(600)


def test_load_ohlcv_parquet_whitelist_finds_encoded_ticker(tmp_path, monkeypatch):
    csv_dir = _make_csv_dataset(tmp_path, monkeypatch, n_tickers=2)
    _add_encoded_ticker(csv_dir)
    cvt.backfill("nse_bse")

    out, _ = store.load_ohlcv_parquet("nse_bse", whitelist={"M%26M.NS", "T1.NS", "NOPE.NS"})

    assert set(out) == {"M%26M.NS", "T1.NS"}


def test_load_ohlcv_parquet_empty_whitelist_returns_empty(tmp_path, monkeypatch):
    _make_csv_dataset(tmp_path, monkeypatch)
    cvt.backfill("nse_bse")
    assert store.load_ohlcv_parquet("nse_bse", whitelist=set()) == ({}, {})


def test_glob_characters_in_ticker_read_that_ticker_only(tmp_path, monkeypatch):
    # DuckDB glob-expands file paths: "A[1].NS" would match and read "A1.NS".
    csv_dir = _make_csv_dataset(tmp_path, monkeypatch, n_tickers=0)
    _add_encoded_ticker(csv_dir, stem="A1.NS")
    dates = pd.bdate_range("2024-01-01", periods=20)
    pd.DataFrame({"Date": dates, "Open": 7.0, "High": 7.0, "Low": 7.0,
                  "Close": 7.0, "Volume": 1}).to_csv(csv_dir / "A[1].NS.csv", index=False)
    cvt.backfill("nse_bse")

    out, _ = store.load_ohlcv_parquet("nse_bse", whitelist={"A[1].NS"})

    assert set(out) == {"A[1].NS"}
    assert out["A[1].NS"]["Close"].tolist() == [7.0] * 20


def test_tickers_with_path_separators_are_ignored(tmp_path, monkeypatch):
    _make_csv_dataset(tmp_path, monkeypatch, n_tickers=1)
    cvt.backfill("nse_bse")
    bad = {"../nse_bse/ticker=T0.NS", "x/y", "x\\y"}
    assert store.load_ohlcv_parquet("nse_bse", whitelist=bad) == ({}, {})


def test_get_bars_keeps_csv_stem_for_encoded_ticker(tmp_path, monkeypatch):
    csv_dir = _make_csv_dataset(tmp_path, monkeypatch, n_tickers=1)
    _add_encoded_ticker(csv_dir)
    cvt.backfill("nse_bse")

    allb = store.get_bars("nse_bse")
    assert set(allb["ticker"].unique()) == {"T0.NS", "M%26M.NS"}
    sub = store.get_bars("nse_bse", tickers=["M%26M.NS"], cols=["Close"])
    assert len(sub) == 20 and set(sub["ticker"]) == {"M%26M.NS"}


def test_load_ohlcv_falls_back_to_csv_without_store(tmp_path, monkeypatch):
    csv_dir = tmp_path / "weird_ds"   # basename not a known store dataset
    csv_dir.mkdir()
    dates = pd.bdate_range("2024-01-01", periods=15)
    pd.DataFrame({"Date": dates, "Open": range(15), "High": range(15),
                  "Low": range(15), "Close": range(1, 16), "Volume": [1]*15}
                 ).to_csv(csv_dir / "Z.NS.csv", index=False)
    monkeypatch.setattr(store, "PARQUET_ROOT", str(tmp_path / "parquet"))
    out, _ = data_io.load_ohlcv(str(csv_dir))
    assert "Z.NS" in out
