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
    assert w == {"dipped": 1, "recovered": 1, "never_recovered": 0, "still_below": 0, "median_days_to_recover": 4,
                 "never_recovered_pct": 0.0, "median_dip_pct": -10.0}


def test_wait_time_never_recovered():
    closes = [99] + [80] * 30
    path = pd.DataFrame({"Open": closes, "High": closes, "Low": closes, "Close": closes})
    w = rsr.wait_time([path], [100.0])
    assert w["dipped"] == 1 and w["recovered"] == 0 and w["still_below"] == 1 and w["never_recovered_pct"] is None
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
    assert plan["rule_key"] == "s8_t10" and res["validation"].startswith("Each plan was picked")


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


# ---------------------------------------------------------------- final-review fixes

def test_entry_reference_uses_open_for_open_fills_and_close_for_close_fills(tmp_path):
    idx = write_prices(tmp_path / "data" / "nse_bse", "A.NS")
    prices = rsr.price_frame("A.NS", tmp_path, "momentum_edge")
    prices.loc[idx[250], ["Open", "Close"]] = [101.0, 104.0]
    assert rsr.entry_reference(prices, idx[250], "momentum_edge") == 101.0
    assert rsr.entry_reference(prices, idx[250], "monthly_rotation") == 104.0


def test_small_entry_mismatch_skips_open_fill_trade(tmp_path):
    idx = write_prices(tmp_path / "data" / "nse_bse", "A.NS")
    write_momentum_trades(tmp_path, [momentum_row("A.NS", idx[250].strftime("%Y-%m-%d"), price=103.0)])
    res = rsr.research_strategy("momentum_edge", tmp_path, COSTS, grid=SMALL_GRID)
    assert res["skipped"] == {"price_mismatch": 1}


def test_monthly_entry_is_rebased_to_the_price_file(tmp_path, monkeypatch):
    idx = write_prices(tmp_path / "data" / "nse_bse", "M.NS")
    from core import rotation_trades
    monkeypatch.setattr(rotation_trades, "build", lambda *a, **k: pd.DataFrame([{
        "Ticker": "M.NS", "Entry_Date": idx[250], "Entry_Price": 96.0, "Exit_Date": idx[270], "Exit_Price": 99.0,
        "PnL_Pct": 3.1, "Holding_Days": 28, "Result": "Win", "Exit_Reason": "Rebalance Rotation"}]))
    trades = rsr.load_trades("monthly_rotation", tmp_path)
    prices = rsr.price_frame("M.NS", tmp_path, "monthly_rotation")
    assert rsr.sim_entry_price(trades[0], prices, "monthly_rotation") == 100.0   # file close, not 96
    res = rsr.research_strategy("monthly_rotation", tmp_path, COSTS, grid=SMALL_GRID)
    assert res["skipped"] == {} and res["scored"] == 1


def test_open_fill_path_includes_the_buy_day(tmp_path):
    idx = write_prices(tmp_path / "data" / "nse_bse", "A.NS")
    prices = rsr.price_frame("A.NS", tmp_path, "momentum_edge")
    assert rsr.trade_path(prices, idx[250], "momentum_edge").index[0] == idx[250]
    assert rsr.trade_path(prices, idx[250], "monthly_rotation").index[0] == idx[251]


def test_price_jump_cuts_the_path_and_keeps_an_unaffected_trade(tmp_path):
    folder = tmp_path / "data" / "nse_bse"
    idx = write_prices(folder, "S.NS", n=500)
    df = pd.read_csv(folder / "S.NS.csv")
    df.loc[400:, ["Open", "High", "Low", "Close"]] = df.loc[400:, ["Open", "High", "Low", "Close"]] / 2
    df.to_csv(folder / "S.NS.csv", index=False)
    row = momentum_row("S.NS", idx[250].strftime("%Y-%m-%d"), pnl=-5.0)
    row[3] = idx[260].strftime("%Y-%m-%d")                     # sold well before the bonus
    write_momentum_trades(tmp_path, [row])
    res = rsr.research_strategy("momentum_edge", tmp_path, COSTS, grid=SMALL_GRID)
    assert res["skipped"] == {} and res["scored"] == 1 and res["as_traded"]["n"] == 1
    assert res["data_cut"] == 1


def test_wait_time_separates_still_below_from_never_recovered():
    short = [99] + [80] * 30                                    # data ends after 31 bars
    full = [99] + [80] * 260                                    # a full 250-day horizon
    paths = [pd.DataFrame({"Open": c, "High": c, "Low": c, "Close": c}) for c in (short, full)]
    w = rsr.wait_time(paths, [100.0, 100.0])
    assert w["dipped"] == 2 and w["recovered"] == 0 and w["never_recovered"] == 1 and w["still_below"] == 1
    assert w["never_recovered_pct"] == 1.0


def test_published_plan_worst_loss_includes_its_own_worst_trade():
    from core.sell_rules import Rule as R, TradeResult as TR
    a, b = R(8, target_pct=10), R(5, target_pct=10)
    dates = [pd.Timestamp(f"{y}-03-01") + pd.Timedelta(days=i) for y in range(2018, 2024) for i in range(10)]
    win, loss, big = TR(5.0, 5, "target", False), TR(-5.0, 5, "stop", False), TR(-30.0, 5, "stop", False)
    row_a = [win] * 60
    row_a[0] = big                                              # a's worst trade sits in the training years only
    matrix = {a.key(): row_a, b.key(): [loss] * 60}
    plan, _ = rsr._plan(matrix, [a, b], dates, list(range(60)), "safe", "yearly")
    assert plan["rule_key"] == a.key() and plan["worst_return"] == -30.0


def test_section_names_strategy_plain_validation_and_trading_days(tmp_path):
    folder = tmp_path / "data" / "nse_bse"
    rows = []
    for i in range(40):
        idx = write_prices(folder, f"T{i}.NS", start=f"{2016 + i // 10}-01-04", n=320, drift=0.05)
        row = momentum_row(f"T{i}.NS", idx[250].strftime("%Y-%m-%d"), price=float(100 + 0.05 * 250))
        row[3] = idx[260].strftime("%Y-%m-%d")                 # sold 10 trading days after the buy
        rows.append(row)
    write_momentum_trades(tmp_path, rows)
    res = rsr.research_strategy("momentum_edge", tmp_path, COSTS, grid=SMALL_GRID)
    assert res["strategy"] == "momentum_edge"
    assert res["validation"] == "Each plan was picked using earlier years and checked on a later year it had not seen (2019)."
    assert res["current_rule"]["median_days_held"] == 10


def write_pead_trades(root, rows):
    pd.DataFrame(rows, columns=["ticker", "entry_date", "entry_price", "shares", "exit_date", "exit_price",
                                "return_pct", "hold_days", "exit_reason", "period_type", "sue", "result_date"]
                 ).to_csv(root / "pead_trades.csv", index=False)


def test_pead_trades_load_from_the_pead_trade_file(tmp_path):
    write_pead_trades(tmp_path, [["A.NS", "2023-01-05", 100.0, 10, "2023-04-05", 110.0, 10.0, 60, "60D", "Q", 2.1,
                                  "2023-01-04"]])
    trades = rsr.load_trades("pead", tmp_path)
    assert len(trades) == 1
    t = trades[0]
    assert t.ticker == "A.NS" and t.entry_price == 100.0 and t.as_traded_pct == 10.0
    assert t.holding_days == 60 and t.exit_date == pd.Timestamp("2023-04-05") and t.is_open is False


def test_pead_is_researched_with_open_fills(tmp_path):
    assert "pead" in rsr.STRATEGIES and "pead" in rsr.OPEN_FILL
    idx = write_prices(tmp_path / "data" / "nse_bse", "A.NS", drift=0.05)
    day = idx[250].strftime("%Y-%m-%d")
    write_pead_trades(tmp_path, [["A.NS", day, float(100 + 0.05 * 250), 10, idx[300].strftime("%Y-%m-%d"),
                                  102.0, 3.0, 50, "60D", "Q", 2.1, day]])
    res = rsr.research_strategy("pead", tmp_path, COSTS, grid=SMALL_GRID)
    assert res["scored"] == 1 and res["skipped"] == {}
    assert res["as_traded"]["n"] == 1 and res["as_traded"]["success_rate"] == 1.0
