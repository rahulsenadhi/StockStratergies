import pandas as pd
import numpy as np
import pytest

from core import exit_analyzer as ea


def test_constants_and_dataclasses_exist():
    assert ea.MAX_HORIZON_DAYS == 90
    assert ea.TARGET_PERCENTILES == (40, 65, 85)
    assert ea.BOOK_FRACTIONS == (40, 35, 25)
    assert ea.STOP_PERCENTILE == 75
    assert ea.MIN_SAMPLE == 20
    assert ea.MAE_FLOOR == 0.5

    t = ea.Target(pct=6.0, book_pct=40, hit_rate=0.78)
    assert t.pct == 6.0 and t.book_pct == 40

    rec = ea.Recommendation(
        strategy="x", bucket="ALL", hold_days=10, hold_median_return=1.0,
        hold_win_rate=0.5, targets=[t], stop_pct=-8.0, sample_size=30,
        data_quality="ohlcv", curve=[{"day": 1, "median": 0.1}],
    )
    d = rec.to_dict()
    assert d["strategy"] == "x"
    assert d["targets"][0]["pct"] == 6.0
    assert d["sample_size"] == 30


def _ohlcv(dates, highs, lows, closes):
    idx = pd.to_datetime(dates)
    return pd.DataFrame(
        {"Open": closes, "High": highs, "Low": lows, "Close": closes, "Volume": 0},
        index=idx,
    )


def test_build_entry_path_mfe_mae_running():
    # entry on day 0 at 100. Forward 3 days.
    df = _ohlcv(
        ["2024-01-01", "2024-01-02", "2024-01-03", "2024-01-04"],
        highs=[100, 110, 105, 108],
        lows=[100, 98, 90, 102],
        closes=[100, 108, 95, 106],
    )
    path = ea.build_entry_path(df, pd.Timestamp("2024-01-01"), 100.0, max_horizon=3)
    # day offsets 1..3 (strictly after entry_date)
    assert list(path["day"]) == [1, 2, 3]
    # ret = close/entry - 1, in %
    assert path["ret"].tolist() == pytest.approx([8.0, -5.0, 6.0])
    # running MFE uses High: max(110,105,108)/100 -1 -> 10 at d1(110), stays 10
    assert path["mfe"].tolist() == pytest.approx([10.0, 10.0, 10.0])
    # running MAE uses Low: min so far: -2 (98), then -10 (90), then -10
    assert path["mae"].tolist() == pytest.approx([-2.0, -10.0, -10.0])


def test_build_entry_path_short_history():
    df = _ohlcv(["2024-01-01", "2024-01-02"], [100, 101], [100, 99], [100, 100.5])
    path = ea.build_entry_path(df, pd.Timestamp("2024-01-01"), 100.0, max_horizon=90)
    assert list(path["day"]) == [1]   # only one day available after entry


def test_build_matrix_collects_paths_and_excursions():
    df_a = _ohlcv(
        ["2024-01-01", "2024-01-02", "2024-01-03"],
        highs=[100, 112, 108], lows=[100, 99, 95], closes=[100, 110, 104],
    )
    df_b = _ohlcv(
        ["2024-01-01", "2024-01-02", "2024-01-03"],
        highs=[50, 51, 60], lows=[50, 45, 48], closes=[50, 48, 58],
    )
    ohlcv = {"A": df_a, "B": df_b}
    entries = pd.DataFrame({
        "ticker": ["A", "B", "MISSING"],
        "entry_date": pd.to_datetime(["2024-01-01", "2024-01-01", "2024-01-01"]),
        "entry_price": [100.0, 50.0, 10.0],
    })

    paths, mfe_arr, mae_arr, skipped = ea.build_matrix(entries, ohlcv, max_horizon=2)

    assert len(paths) == 2          # MISSING has no price data
    assert skipped == 1
    # per-entry overall MFE (last value of running mfe column):
    #   A: highs over 2 fwd days [112, 108] -> running max [12, 12] -> 12.0
    #   B: highs over 2 fwd days [51, 60]   -> running max [2, 20]  -> 20.0
    assert sorted(np.round(mfe_arr, 2).tolist()) == [12.0, 20.0]
    # per-entry overall MAE (last value of running mae column):
    #   A: lows over 2 fwd days [99, 95] -> running min [-1, -5] -> -5.0
    #   B: lows over 2 fwd days [45, 48] -> running min [-10, -10] -> -10.0
    assert sorted(np.round(mae_arr, 2).tolist()) == [-10.0, -5.0]


def test_aggregate_curve_handles_ragged_paths():
    p1 = pd.DataFrame({"day": [1, 2, 3], "ret": [2.0, 4.0, 6.0],
                       "mfe": [2, 4, 6], "mae": [-1.0, -1.0, -2.0]})
    p2 = pd.DataFrame({"day": [1, 2], "ret": [0.0, 8.0],
                       "mfe": [0, 8], "mae": [-3.0, -3.0]})
    curve = ea.aggregate_curve([p1, p2], max_horizon=3)
    # day 1: ret median of [2,0] = 1.0 ; n=2
    row1 = curve[curve["day"] == 1].iloc[0]
    assert row1["median"] == pytest.approx(1.0)
    assert row1["n"] == 2
    assert row1["mae"] == pytest.approx(-2.0)   # avg of [-1,-3]
    # day 3: only p1 contributes
    row3 = curve[curve["day"] == 3].iloc[0]
    assert row3["median"] == pytest.approx(6.0)
    assert row3["n"] == 1


def test_best_hold_day_is_risk_adjusted():
    # day 5 has higher raw return but huge MAE; day 3 wins on risk-adjusted score
    curve = pd.DataFrame({
        "day": [3, 5],
        "median": [6.0, 9.0],
        "mae": [-2.0, -9.0],
        "win_rate": [0.7, 0.55],
        "n": [40, 40],
    })
    day, med, win = ea.best_hold_day(curve)
    assert day == 3            # 6/2=3.0  vs  9/9=1.0
    assert med == pytest.approx(6.0)
    assert win == pytest.approx(0.7)


def test_exit_ladder_targets_and_stop():
    # 10 entries, MFE evenly spread 2..20, MAE spread -1..-10
    mfe = np.array([2, 4, 6, 8, 10, 12, 14, 16, 18, 20], dtype=float)
    mae = np.array([-1, -2, -3, -4, -5, -6, -7, -8, -9, -10], dtype=float)
    targets, stop = ea.exit_ladder(mfe, mae)

    assert [t.book_pct for t in targets] == [40, 35, 25]
    # percentiles 40/65/85 of mfe
    assert targets[0].pct == pytest.approx(np.percentile(mfe, 40), abs=0.5)
    assert targets[2].pct == pytest.approx(np.percentile(mfe, 85), abs=0.5)
    # hit_rate = fraction of entries whose MFE >= target pct
    assert 0.0 <= targets[0].hit_rate <= 1.0
    assert targets[0].hit_rate >= targets[2].hit_rate
    # stop = percentile of MAE leaving STOP_PERCENTILE(75)% of trades above it
    assert stop == pytest.approx(np.percentile(mae, 100 - ea.STOP_PERCENTILE), abs=0.5)
    assert stop < 0


def _make_entries(n, ticker="A", price=100.0, bucket=None):
    data = {
        "ticker": [ticker] * n,
        "entry_date": pd.to_datetime(["2024-01-01"] * n),
        "entry_price": [price] * n,
    }
    if bucket is not None:
        data["bucket"] = bucket
    return pd.DataFrame(data)


def _rising_ohlcv():
    dates = pd.bdate_range("2024-01-01", periods=40)
    closes = np.linspace(100, 140, 40)
    return {"A": pd.DataFrame(
        {"Open": closes, "High": closes * 1.01, "Low": closes * 0.99,
         "Close": closes, "Volume": 0}, index=dates)}


def test_analyze_returns_none_below_min_sample():
    entries = _make_entries(5)
    rec = ea.analyze(entries, _rising_ohlcv(), strategy="t", data_quality="ohlcv")
    assert rec is None


def test_analyze_returns_recommendation():
    entries = _make_entries(25)
    rec = ea.analyze(entries, _rising_ohlcv(), strategy="t", data_quality="ohlcv")
    assert rec is not None
    assert rec.strategy == "t"
    assert rec.bucket == "ALL"
    assert rec.sample_size == 25
    assert rec.hold_days >= 1
    assert len(rec.targets) == 3
    assert rec.stop_pct <= 0
    assert rec.data_quality == "ohlcv"
    assert len(rec.curve) >= 1
    # serializable
    import json
    json.dumps(rec.to_dict())


def test_analyze_with_buckets_falls_back_below_min_sample():
    # 25 'BIG' (kept) + 5 'small' (dropped as a bucket, still in ALL)
    big = _make_entries(25, bucket=["BIG"] * 25)
    small = _make_entries(5, bucket=["small"] * 5)
    entries = pd.concat([big, small], ignore_index=True)
    recs = ea.analyze_with_buckets(
        entries, _rising_ohlcv(), strategy="t", data_quality="ohlcv",
        bucket_col="bucket",
    )
    assert "ALL" in recs
    assert recs["ALL"].sample_size == 30
    assert "BIG" in recs            # >= MIN_SAMPLE
    assert "small" not in recs      # below MIN_SAMPLE -> dropped


# ---------------------------------------------------------------------------
# Fix 2: build_entry_path NaN/None entry_price guard
# ---------------------------------------------------------------------------

def test_build_entry_path_nan_price_returns_empty():
    df = _ohlcv(["2024-01-01", "2024-01-02"], [100, 101], [100, 99], [100, 100.5])
    assert ea.build_entry_path(df, pd.Timestamp("2024-01-01"), float("nan")).empty
    assert ea.build_entry_path(df, pd.Timestamp("2024-01-01"), None).empty


# ---------------------------------------------------------------------------
# Fix 3: exit_ladder empty-array guard
# ---------------------------------------------------------------------------

def test_exit_ladder_empty_arrays():
    targets, stop = ea.exit_ladder(np.array([]), np.array([]))
    assert targets == []
    assert stop == 0.0


# ---------------------------------------------------------------------------
# Fix 4: best_hold_day all-NaN guard
# ---------------------------------------------------------------------------

def test_best_hold_day_all_nan_returns_zero():
    curve = pd.DataFrame({
        "day": [1, 2], "median": [float("nan"), float("nan")],
        "mae": [float("nan"), float("nan")], "win_rate": [0.0, 0.0], "n": [3, 3],
    })
    assert ea.best_hold_day(curve) == (0, 0.0, 0.0)


# ---------------------------------------------------------------------------
# Fix 5: analyze_with_buckets ignores a bucket literally named "ALL"
# ---------------------------------------------------------------------------

def test_analyze_with_buckets_ignores_literal_all_bucket():
    entries = _make_entries(25, bucket=["ALL"] * 25)
    recs = ea.analyze_with_buckets(entries, _rising_ohlcv(), strategy="t",
                                   data_quality="ohlcv", bucket_col="bucket")
    # strategy-level ALL is present and not overwritten by the bucket named "ALL"
    assert recs["ALL"].bucket == "ALL"
    assert recs["ALL"].sample_size == 25


def test_load_entries_momentum_normalizes_columns(tmp_path):
    import precompute_exit_recommendations as pre
    csv = tmp_path / "trades.csv"
    pd.DataFrame({
        "Ticker": ["A.NS", "B.NS"],
        "Entry_Date": ["2024-01-01", "2024-02-01"],
        "Entry_Price": [100.0, 50.0],
        "Entry_Type": ["ATH", "ATH"],
    }).to_csv(csv, index=False)

    entries = pre.load_entries_generic(
        str(csv), ticker_col="Ticker", date_col="Entry_Date",
        price_col="Entry_Price", bucket_col="Entry_Type",
    )
    assert list(entries.columns) == ["ticker", "entry_date", "entry_price", "bucket"]
    assert entries["ticker"].tolist() == ["A.NS", "B.NS"]
    assert pd.api.types.is_datetime64_any_dtype(entries["entry_date"])
    assert entries["entry_price"].tolist() == [100.0, 50.0]


def test_load_entries_generic_missing_file_returns_empty(tmp_path):
    import precompute_exit_recommendations as pre
    entries = pre.load_entries_generic(
        str(tmp_path / "nope.csv"), ticker_col="Ticker",
        date_col="Entry_Date", price_col="Entry_Price",
    )
    assert entries.empty


# ---------------------------------------------------------------------------
# Momentum Edge and PEAD exit advice must price every trade from data/nse_bse.
# The legacy momentum_edge_data folder holds only 157 stocks and stopped
# updating on 9 Jun 2026, so 110 of 139 Momentum Edge trades were dropped.
# ---------------------------------------------------------------------------

def _write_trades(base):
    pd.DataFrame({
        "Ticker": ["AAA.NS", "BBB.NS"],
        "Entry_Date": ["2024-01-01", "2024-02-01"],
        "Entry_Price": [100.0, 50.0],
        "Entry_Type": ["ATH", "ATH"],
    }).to_csv(base / "momentum_edge_trades.csv", index=False)
    pd.DataFrame({
        "ticker": ["CCC.NS"],
        "entry_date": ["2024-03-01"],
        "entry_price": [20.0],
    }).to_csv(base / "pead_trades.csv", index=False)


def test_build_all_prices_momentum_and_pead_from_nse_bse(tmp_path, monkeypatch):
    from pathlib import Path
    import precompute_exit_recommendations as pre
    _write_trades(tmp_path)
    loads, analysed = [], {}
    bars = _rising_ohlcv()["A"]

    def fake_load(folder, *args, whitelist=None, **kwargs):
        loads.append((Path(folder), whitelist))
        return {t: bars for t in (whitelist or ())}, {}

    def fake_analyze(entries, ohlcv, strategy, quality, bucket_col=None):
        analysed[strategy] = (set(entries["ticker"]), set(ohlcv))
        return {}

    monkeypatch.setattr(pre, "BASE_DIR", tmp_path)
    monkeypatch.setattr(pre, "load_ohlcv", fake_load)
    monkeypatch.setattr(pre.ea, "analyze_with_buckets", fake_analyze)
    monkeypatch.setattr(pre.rotation_trades, "build", lambda *a: pd.DataFrame())
    monkeypatch.setattr(pre.rotation_trades, "build_pseudo_ohlcv", lambda *a: {})

    pre.build_all()

    folders = [f for f, _ in loads]
    assert tmp_path / "momentum_edge_data" not in folders
    assert (tmp_path / "data" / "nse_bse", {"AAA.NS", "BBB.NS", "CCC.NS"}) in loads
    me_tickers, me_prices = analysed["momentum_edge"]
    assert me_tickers == {"AAA.NS", "BBB.NS"} and me_tickers <= me_prices
    pead_tickers, pead_prices = analysed["pead"]
    assert pead_tickers == {"CCC.NS"} and pead_tickers <= pead_prices


def test_load_trade_prices_reads_only_traded_tickers(tmp_path, monkeypatch):
    import precompute_exit_recommendations as pre
    from core import store
    monkeypatch.setattr(store, "has_store", lambda dataset: False)  # CSV path only
    folder = tmp_path / "prices"
    folder.mkdir()
    bars = _rising_ohlcv()["A"].rename_axis("Date").reset_index()
    for t in ("AAA.NS", "BBB.NS", "ZZZ.NS"):
        bars.to_csv(folder / f"{t}.csv", index=False)
    entries = pd.DataFrame({"ticker": ["AAA.NS", "BBB.NS", "AAA.NS"]})

    prices = pre.load_trade_prices(entries, folder)

    assert set(prices) == {"AAA.NS", "BBB.NS"}
    assert len(prices["AAA.NS"]) == 40


def test_load_trade_prices_no_trades_returns_empty(tmp_path):
    import precompute_exit_recommendations as pre
    entries = pd.DataFrame(columns=["ticker"])
    assert pre.load_trade_prices(entries, tmp_path) == {}
