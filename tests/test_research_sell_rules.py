import json

import numpy as np
import pandas as pd

import research_sell_rules as rsr
from core.sell_rules import Rule, TradeResult

COSTS = (0.0, 0.0)
SMALL_GRID = [Rule(8, target_pct=10), Rule(15, target_pct=20)]


def write_prices(folder, ticker, start="2023-01-02", n=320, level=100.0, drift=0.0):
    folder.mkdir(parents=True, exist_ok=True)
    idx = pd.bdate_range(start, periods=n)
    close = level + drift * np.arange(n)
    df = pd.DataFrame({"Date": idx.strftime("%Y-%m-%d"), "Open": close, "High": close * 1.01,
                       "Low": close * 0.99, "Close": close, "Volume": 1000.0})
    df.to_csv(folder / f"{ticker}.csv", index=False)
    return idx


def write_momentum_trades(root, rows):
    pd.DataFrame(rows, columns=["Ticker", "Entry_Date", "Entry_Price", "Exit_Date", "Exit_Price", "Exit_Reason",
                                "Shares", "PnL_Pct", "Holding_Days", "Result", "Entry_Type"]
                 ).to_csv(root / "momentum_edge_trades.csv", index=False)


def momentum_row(ticker, entry_date, price=100.0, pnl=5.0, entry_type="ATH"):
    return [ticker, entry_date, price, "2024-06-03", price * (1 + pnl / 100), "220 EMA Break", 10, pnl, 40,
            "Win" if pnl > 0 else "Loss", entry_type]


def test_features_never_read_the_entry_day_or_later(tmp_path):
    idx = write_prices(tmp_path / "data" / "nse_bse", "A.NS", n=300)
    prices = rsr.price_frame("A.NS", tmp_path, "momentum_edge")
    entry = idx[250]
    before = rsr.buy_day_features(prices, entry)
    changed = prices.copy()
    changed.loc[changed.index >= entry, ["Close", "Volume"]] = [9999.0, 1e9]
    assert rsr.buy_day_features(changed, entry) == before
    assert before["ema_distance_pct"] is not None and before["volume_surge"] == 1.0


def test_ema_distance_needs_220_bars(tmp_path):
    idx = write_prices(tmp_path / "data" / "nse_bse", "A.NS", n=150)
    prices = rsr.price_frame("A.NS", tmp_path, "momentum_edge")
    assert rsr.buy_day_features(prices, idx[100])["ema_distance_pct"] is None


def test_missing_price_file_is_skipped_with_reason(tmp_path):
    idx = write_prices(tmp_path / "data" / "nse_bse", "A.NS")
    write_momentum_trades(tmp_path, [momentum_row("A.NS", idx[250].strftime("%Y-%m-%d")),
                                     momentum_row("NOPE.NS", idx[250].strftime("%Y-%m-%d"))])
    res = rsr.research_strategy("momentum_edge", tmp_path, COSTS, grid=SMALL_GRID)
    assert res["skipped"] == {"no_prices": 1} and res["scored"] == 1 and res["trades"] == 2


def test_price_mismatch_trade_is_skipped(tmp_path):
    idx = write_prices(tmp_path / "data" / "nse_bse", "A.NS")
    write_momentum_trades(tmp_path, [momentum_row("A.NS", idx[250].strftime("%Y-%m-%d"), price=200.0)])
    res = rsr.research_strategy("momentum_edge", tmp_path, COSTS, grid=SMALL_GRID)
    assert res["skipped"] == {"price_mismatch": 1} and res["scored"] == 0
    assert res["as_traded"]["n"] == 0          # its recorded result rests on the same broken prices


def test_wait_time_counts_recovery_on_closes():
    closes = [101, 100.5, 90, 92, 95, 98, 100, 103] + [103] * 20
    path = pd.DataFrame({"Open": closes, "High": closes, "Low": closes, "Close": closes})
    w = rsr.wait_time([path], [100.0])
    assert w == {"dipped": 1, "recovered": 1, "median_days_to_recover": 4, "never_recovered_pct": 0.0,
                 "median_dip_pct": -10.0}


def test_wait_time_never_recovered():
    closes = [99] + [80] * 30
    path = pd.DataFrame({"Open": closes, "High": closes, "Low": closes, "Close": closes})
    w = rsr.wait_time([path], [100.0])
    assert w["dipped"] == 1 and w["recovered"] == 0 and w["never_recovered_pct"] == 1.0
    assert w["median_days_to_recover"] is None


def test_segments_mark_small_samples():
    feats = [{"volatility_20d": float(i), "volume_surge": None, "ema_distance_pct": None, "price": 100.0 + i}
             for i in range(20)]
    safe = {i: TradeResult(1.0 if i % 2 else -1.0, 5, "target", False) for i in range(20)}
    current = {i: -1.0 for i in range(20)}
    rows = rsr.segments(feats, ["ATH"] * 20, "entry_type", safe, current)
    vol = [r for r in rows if r["feature"] == "volatility_20d"]
    assert [r["bucket"] for r in vol] == ["low", "middle", "high"] and all(r["small_sample"] for r in vol)
    assert sum(r["n"] for r in vol) == 20
    cat = [r for r in rows if r["feature"] == "entry_type"]
    assert cat == [{"feature": "entry_type", "bucket": "ATH", "n": 20, "safe_success": 0.5, "safe_median": 0.0,
                    "current_success": 0.0, "small_sample": False}]
    assert not [r for r in rows if r["feature"] == "volume_surge"]


def test_open_trades_excluded_from_as_traded(tmp_path):
    idx = write_prices(tmp_path / "ipo_data", "I.NS")
    day = idx[250].strftime("%Y-%m-%d")
    rows = [["I.NS", "Co", day, 100.0, "", "", 10, 1000, 0, pnl, 30, reason, status, "", "", "", "", "", "", "",
             "", "STANDARD"]
            for pnl, reason, status in ((5.0, "SMA10 Trail", "Closed"), (-3.0, "Hard Stop", "Closed"),
                                        (2.0, "Open", "Open"))]
    cols = ["Ticker", "Company", "Entry_Date", "Entry_Price", "Exit_Date", "Exit_Price", "Shares", "Capital_Deployed",
            "PnL", "PnL_Pct", "Holding_Days", "Exit_Reason", "Status", "Result", "Partial_Booked", "Partial_Price",
            "Partial_Pct", "IPO_Day_Value_Cr", "Liquidity_Status", "Promoter_Backed", "Entry_Stage", "Setup_Type"]
    pd.DataFrame(rows, columns=cols).to_csv(tmp_path / "ipo_edge_trades.csv", index=False)
    res = rsr.research_strategy("ipo_edge", tmp_path, COSTS, grid=SMALL_GRID)
    assert res["as_traded"]["n"] == 2 and res["as_traded"]["success_rate"] == 0.5
    assert res["short_history"] is True


def test_json_shape_keys(tmp_path):
    folder = tmp_path / "data" / "nse_bse"
    rows = []
    for i in range(40):
        idx = write_prices(folder, f"T{i}.NS", start=f"{2016 + i // 10}-01-04", n=320, drift=0.05)
        rows.append(momentum_row(f"T{i}.NS", idx[250].strftime("%Y-%m-%d"), price=float(100 + 0.05 * 250)))
    write_momentum_trades(tmp_path, rows)
    res = rsr.research_strategy("momentum_edge", tmp_path, COSTS, grid=SMALL_GRID)
    for key in ("as_traded", "current_rule", "safe_plan", "risk_plan", "wait_time", "segments", "validation",
                "trades", "scored", "skipped", "history", "short_history", "safe_beats_current"):
        assert key in res, key
    plan = res["safe_plan"]
    for key in ("rule_key", "label", "success_rate", "n", "low_confidence", "times_chosen"):
        assert key in plan, key
    assert plan["rule_key"] == "s8_t10" and res["validation"].startswith("walk-forward by year")


def test_main_writes_versioned_json_and_survives_a_failing_strategy(tmp_path, monkeypatch, capsys):
    def fake(strategy, root, costs, grid=None):
        if strategy == "ipo_edge":
            raise RuntimeError("bad file")
        return {"trades": 1, "scored": 1, "as_traded": {"success_rate": 0.5}, "safe_plan": None, "risk_plan": None}
    monkeypatch.setattr(rsr, "research_strategy", fake)
    assert rsr.main([], root=tmp_path) == 0
    doc = json.loads((tmp_path / "sell_rules_research.json").read_text(encoding="utf-8"))
    assert doc["version"] == 1 and doc["strategies"]["ipo_edge"] == {"error": "RuntimeError: bad file"}
    assert doc["strategies"]["momentum_edge"]["trades"] == 1
    assert doc["assumptions"]["position_rupees"] == 100000 and doc["assumptions"]["slippage_pct"] == 0.1


def test_price_jump_trade_is_skipped_and_left_out_of_as_traded(tmp_path):
    folder = tmp_path / "data" / "nse_bse"
    idx = write_prices(folder, "A.NS")
    split_idx = write_prices(folder, "S.NS")
    df = pd.read_csv(folder / "S.NS.csv")
    df.loc[260:, ["Open", "High", "Low", "Close"]] = df.loc[260:, ["Open", "High", "Low", "Close"]] / 10
    df.to_csv(folder / "S.NS.csv", index=False)
    day = idx[250].strftime("%Y-%m-%d")
    write_momentum_trades(tmp_path, [momentum_row("A.NS", day, pnl=5.0), momentum_row("S.NS", day, pnl=-88.0)])
    res = rsr.research_strategy("momentum_edge", tmp_path, COSTS, grid=SMALL_GRID)
    assert res["skipped"] == {"price_jump": 1}
    assert res["as_traded"]["n"] == 1 and res["as_traded"]["worst_return"] == 5.0


def test_wait_time_measures_recovery_after_the_deepest_dip():
    closes = [101, 99, 100.5, 80, 85, 100, 104] + [104] * 20     # small dip, back, deep dip, back on day 6
    path = pd.DataFrame({"Open": closes, "High": closes, "Low": closes, "Close": closes})
    w = rsr.wait_time([path], [100.0])
    assert w["median_days_to_recover"] == 2 and w["median_dip_pct"] == -20.0   # deepest close (day 4) to day 6
