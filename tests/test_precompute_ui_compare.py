"""precompute_ui_compare: year-by-year results of every saved strategy next to Nifty (Compare past results)."""
import json

import pandas as pd
import pytest

import precompute_ui_compare as puc


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_yearly_returns_chain_from_the_previous_year_end():
    eq = pd.Series([100.0, 110.0, 99.0, 121.0], index=pd.to_datetime(["2021-03-01", "2021-12-31", "2022-06-30", "2022-12-30"]))
    years = puc.yearly(eq, today=pd.Timestamp("2026-12-02"))
    assert [y["year"] for y in years] == [2021, 2022]
    assert years[0]["ret"] == pytest.approx(10.0) and years[0]["partial"] is True        # started in March
    assert years[1]["ret"] == pytest.approx(10.0) and years[1]["partial"] is False       # 110 -> 121
    assert years[1]["worst_fall"] == pytest.approx(-10.0)                                 # 110 -> 99


def test_current_year_is_marked_partial():
    eq = pd.Series([100.0, 105.0], index=pd.to_datetime(["2025-12-31", "2026-11-30"]))
    years = puc.yearly(eq, today=pd.Timestamp("2026-12-02"))
    assert years[-1] == {"year": 2026, "ret": pytest.approx(5.0), "worst_fall": 0.0, "partial": True, "flat": False}


def setup(root):
    write(root / "strategies_index.json", json.dumps({"strategies": [
        {"id": "monthly_rotation", "name": "Monthly Rotation", "equity_csv": "m.csv", "trades_csv": "t.csv"},
        {"id": "pead", "name": "PEAD", "equity_csv": "p.csv"},
        {"id": "broken", "name": "Broken", "equity_csv": "missing.csv"}]}))
    write(root / "m.csv", "Date,Portfolio_Value,Benchmark_Value\n2021-01-01,100,1\n2021-12-31,120,1\n2022-12-30,108,1\n")
    write(root / "p.csv", "date,equity\n2022-01-03,50\n2022-12-30,55\n")
    write(root / "data" / "nse_bse" / "^NSEI.csv", "Date,Close\n2020-12-31,100\n2021-12-31,125\n2022-12-30,130\n")


def test_build_lists_every_strategy_with_nifty_and_a_growth_chart(tmp_path):
    setup(tmp_path)
    doc = puc.build(tmp_path, today=pd.Timestamp("2026-12-02"))
    assert doc["version"] == 1 and doc["years"] == [2021, 2022]
    rows = {s["id"]: s for s in doc["strategies"]}
    assert rows["monthly_rotation"]["name"] == "Monthly rotation"
    assert rows["monthly_rotation"]["years"]["2022"]["ret"] == pytest.approx(-10.0)
    assert rows["monthly_rotation"]["start"] == "2021-01-01" and rows["monthly_rotation"]["end"] == "2022-12-30"
    assert rows["pead"]["years"]["2022"]["partial"] is False      # starts on the first trading days of January
    assert rows["broken"]["error"] and rows["broken"]["years"] == {}
    assert doc["nifty"]["years"]["2021"]["ret"] == pytest.approx(25.0)
    assert doc["nifty"]["years"]["2022"]["ret"] == pytest.approx(4.0)
    names = [t["name"] for t in doc["chart"]]
    assert names == ["Monthly rotation", "PEAD"]
    assert doc["chart"][0]["points"][0] == ["2021-01-01", 0.0]


def test_main_writes_the_file(tmp_path):
    setup(tmp_path)
    assert puc.main(root=tmp_path, today=pd.Timestamp("2026-12-02")) == 0
    assert json.loads((tmp_path / "ui_compare.json").read_text(encoding="utf-8"))["years"] == [2021, 2022]


def test_a_year_with_an_unchanged_account_is_marked_no_trades():
    eq = pd.Series([100.0, 100.0, 100.0, 110.0], index=pd.to_datetime(["2021-01-01", "2021-12-31", "2022-01-03", "2022-12-30"]))
    years = puc.yearly(eq, today=pd.Timestamp("2026-12-02"))
    assert years[0]["flat"] is True and years[1]["flat"] is False


def test_each_strategy_counts_the_full_years_it_beat_nifty(tmp_path):
    setup(tmp_path)
    rows = {s["id"]: s for s in puc.build(tmp_path, today=pd.Timestamp("2026-12-02"))["strategies"]}
    assert rows["monthly_rotation"]["beat_nifty"] == {"years": 0, "of": 2}     # 20% vs 25%, -10% vs 4%
    assert rows["pead"]["beat_nifty"] == {"years": 1, "of": 1}                 # 10% vs 4%
    assert rows["broken"]["beat_nifty"] == {"years": 0, "of": 0}


def test_each_strategy_carries_its_evidence(tmp_path):
    setup(tmp_path)
    idx = json.loads((tmp_path / "strategies_index.json").read_text(encoding="utf-8"))
    idx["strategies"][1]["trades_csv"] = "pt.csv"
    write(tmp_path / "strategies_index.json", json.dumps(idx))
    write(tmp_path / "pt.csv", "ticker,return_pct\n" + "".join(f"S{i},{v}\n" for i, v in enumerate([4, -1, 3] * 12)))
    rows = {s["id"]: s for s in puc.build(tmp_path, today=pd.Timestamp("2026-12-02"))["strategies"]}
    pe = rows["pead"]["evidence"]
    assert pe["unit"] == "trades" and pe["n"] == 36 and pe["verdict"] == "some"
    mo = rows["monthly_rotation"]["evidence"]                   # t.csv does not exist: monthly account changes
    assert mo["unit"] == "months" and mo["verdict"] == "too_few"
    assert rows["broken"]["evidence"] is None


def test_monthly_carries_the_hindsight_warning_from_the_longer_research(tmp_path):
    setup(tmp_path)
    write(tmp_path / "monthly_longer_research.json", json.dumps({
        "A_today_nifty50_hindsight": {"start": "2016-12-30", "end": "2026-12-01", "cagr": 20.3, "max_dd": -27.5, "nifty_cagr": 11.9},
        "B_top50_traded_point_in_time": {"start": "2016-12-30", "end": "2026-12-01", "cagr": 9.0, "max_dd": -65.9, "nifty_cagr": 11.9,
                                         "monthly_evidence": {"verdict": "unproven"}}}))
    rows = {s["id"]: s for s in puc.build(tmp_path, today=pd.Timestamp("2026-12-02"))["strategies"]}
    w = rows["monthly_rotation"]["warning"]
    assert w == ("Uses today's Nifty 50 list, which already contains the winners. Tested 2016-2026 without hindsight "
                 "(the 50 most traded stocks known each month): 9.0% a year, worst fall -65.9%, vs 11.9% for "
                 "holding Nifty. With today's list: 20.3% a year. Not proven.")
    assert rows["pead"]["warning"] is None
    (tmp_path / "monthly_longer_research.json").unlink()
    assert puc.build(tmp_path, today=pd.Timestamp("2026-12-02"))["strategies"][0]["warning"] is None


def test_momentum_and_pead_carry_their_long_history_results(tmp_path):
    setup(tmp_path)
    write(tmp_path / "momentum_long_research_2005_2017.json", json.dumps({"signals": {"before_2017_never_used_for_tuning": {
        "n": 87, "win_pct": 34.48, "mean": 3.5, "mean_lo": -2.25, "mean_hi": 9.72, "verdict": "unproven"}}}))
    over = lambda n, m, lo, hi: {"over_nifty": {"n": n, "mean": m, "mean_lo": lo, "mean_hi": hi}}
    write(tmp_path / "pead_long_research.json", json.dumps({
        "big_positive_open_ok (closest to live PEAD)": over(2923, 3.09, 2.25, 3.89),
        "live_like_2008_2020": over(1430, 1.03, -0.1, 2.19), "live_like_market_down": over(631, -1.38, -2.93, 0.2)}))
    rows = {s["id"]: s for s in puc.build(tmp_path, today=pd.Timestamp("2026-12-02"))["strategies"]}
    assert puc._warning(tmp_path, "momentum_edge") == (
        "Tested 2005-2016 on every NSE stock, including companies that later closed (years never used to set the rules): "
        "87 signals, average +3.5% each after charges (likely -2.2% to +9.7%), 34% made money. Not proven.")
    assert rows["pead"]["warning"] == (
        "Tested 2008-2025 on every NSE result (the idea, using the price jump as the surprise): 2,923 trades, +3.1% vs "
        "Nifty each (likely +2.2% to +3.9%). Before 2021 only +1.0% (likely -0.1% to +2.2%). When Nifty was below its "
        "200-day average: -1.4%. Expect less than the recent results.")
