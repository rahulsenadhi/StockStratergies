import math

import numpy as np
import pandas as pd

from core import sell_rules
from core.portfolio import DEFAULT_SETTINGS
from core.sell_rules import Rule, TradeResult

ZERO = (0.0, 0.0)
FLAT = (100.0, 100.0, 100.0, 100.0)


def bars(rows, ema=None, pad=25):
    """Path DataFrame from (open, high, low, close) tuples, padded with flat rows to reach MIN_FORWARD_BARS."""
    rows = list(rows) + [FLAT] * pad
    df = pd.DataFrame(rows, columns=["Open", "High", "Low", "Close"],
                      index=pd.bdate_range("2024-01-02", periods=len(rows)))
    df["ema220"] = np.nan if ema is None else (list(ema) + [np.nan] * (len(rows) - len(ema)))
    return df


def test_stop_hit_intraday_fills_at_stop_level():
    path = bars([FLAT, (100, 101, 99, 100), (99, 100, 91, 95)])
    r = sell_rules.simulate(path, 100.0, Rule(8), ZERO)
    assert (round(r.ret_pct, 6), r.exit_kind, r.days) == (-8.0, "stop", 3)


def test_gap_below_stop_fills_at_open():
    path = bars([FLAT, (85, 86, 84, 85)])
    r = sell_rules.simulate(path, 100.0, Rule(8), ZERO)
    assert (round(r.ret_pct, 6), r.exit_kind) == (-15.0, "stop")


def test_target_hit_fills_at_target():
    path = bars([FLAT, (101, 105, 100, 104), (104, 110, 103, 109), (109, 121, 108, 118)])
    r = sell_rules.simulate(path, 100.0, Rule(8, target_pct=20), ZERO)
    assert (round(r.ret_pct, 6), r.exit_kind, r.days) == (20.0, "target", 4)


def test_gap_above_target_fills_at_open():
    path = bars([FLAT, (130, 131, 129, 130)])
    r = sell_rules.simulate(path, 100.0, Rule(8, target_pct=20), ZERO)
    assert (round(r.ret_pct, 6), r.exit_kind) == (30.0, "target")


def test_stop_and_target_same_day_takes_stop():
    path = bars([FLAT, (100, 125, 90, 110)])
    r = sell_rules.simulate(path, 100.0, Rule(8, target_pct=20), ZERO)
    assert (round(r.ret_pct, 6), r.exit_kind) == (-8.0, "stop")


def test_trailing_stop_activates_after_5pct_and_fills_next_open():
    path = bars([(100, 100, 100, 100), (106, 106, 106, 106), (112, 112, 112, 112),
                 (95, 96, 94, 95), (94, 95, 93, 94)])
    r = sell_rules.simulate(path, 100.0, Rule(15, trail_pct=15), ZERO)
    assert (round(r.ret_pct, 6), r.exit_kind, r.days) == (-6.0, "trail", 5)


def test_trail_not_active_below_5pct_gain():
    path = bars([(100, 104, 99, 104), (104, 104, 95, 96), (96, 97, 95, 96)])
    r = sell_rules.simulate(path, 100.0, Rule(15, trail_pct=5), ZERO)
    assert r.exit_kind != "trail"


def test_time_cap_sells_at_close():
    path = bars([FLAT, (100, 103, 99, 102), (102, 104, 101, 103.5)])
    r = sell_rules.simulate(path, 100.0, Rule(15, max_days=3), ZERO)
    assert (round(r.ret_pct, 6), r.exit_kind, r.days) == (3.5, "time", 3)


def test_ema_exit_queues_to_next_open():
    path = bars([FLAT, (100, 100, 98, 98), (97, 98, 96, 97)], ema=[95, 99, 99])
    r = sell_rules.simulate(path, 100.0, Rule(15, ema_exit=True), ZERO)
    assert (round(r.ret_pct, 6), r.exit_kind, r.days) == (-3.0, "ema", 3)


def test_horizon_close_marks_open():
    path = bars([], pad=30)
    r = sell_rules.simulate(path, 100.0, Rule(15), ZERO, horizon=25)
    assert (r.exit_kind, r.open_at_horizon, r.days) == ("horizon", True, 25)


def test_nan_rows_are_skipped():
    path = bars([FLAT, (np.nan, np.nan, np.nan, np.nan), (100, 103, 99, 102)])
    r = sell_rules.simulate(path, 100.0, Rule(15, max_days=2), ZERO)
    assert math.isfinite(r.ret_pct) and r.days == 2 and round(r.ret_pct, 6) == 2.0


def test_too_few_bars_returns_none_and_check_entry_says_why():
    path = bars([FLAT] * 10, pad=0)
    assert sell_rules.simulate(path, 100.0, Rule(8), ZERO) is None
    assert sell_rules.check_entry(path, 100.0) == "too_few_bars"


def test_price_mismatch_detected():
    path = bars([(160, 161, 159, 160)])
    assert sell_rules.check_entry(path, 100.0) == "price_mismatch"
    assert sell_rules.check_entry(bars([]), 100.0) is None


def test_costs_applied_once_per_side():
    buy, sell = sell_rules.cost_pcts(DEFAULT_SETTINGS["charges"])
    assert 0.2 < buy < 0.3 and 0.2 < sell < 0.3          # STT 0.1 + slippage 0.1 + small fees
    assert sell_rules.net_return(100, 100, (buy, sell)) < 0
    assert round(sell_rules.net_return(100, 110, (0.0, 0.0)), 6) == 10.0


def test_rule_labels_and_keys():
    r = Rule(8, target_pct=20, max_days=90)
    assert r.key() == "s8_t20_d90" and r.label() == "Stop -8%, sell at +20%, or after 90 days"
    assert Rule(15, ema_exit=True).label() == "Stop -15%, sell on a close below the 220-day EMA"
    assert Rule(15, ema_exit=True).key() == "s15_ema"
    assert Rule(8, trail_pct=15).key() == "s8_tr15" and Rule(8, trail_pct=15).label() == "Stop -8%, trail 15% below the high"
    assert Rule(5).label() == "Stop -5%, otherwise hold up to 250 days"


# ---------------------------------------------------------------- Task 2

WIN, LOSS = TradeResult(5.0, 10, "target", False), TradeResult(-5.0, 10, "stop", False)


def test_grid_has_156_unique_rules():
    g = sell_rules.build_grid()
    assert len(g) == 156 and len({r.key() for r in g}) == 156
    assert sum(r.ema_exit for r in g) == 12


def test_stats_of_empty_and_basic():
    assert sell_rules.stats([])["n"] == 0 and sell_rules.stats([])["success_rate"] is None
    s = sell_rules.stats([TradeResult(10, 5, "target", False), TradeResult(-8, 3, "stop", False),
                          TradeResult(2, 9, "time", True)])
    assert s["success_rate"] == 0.667 and s["median_return"] == 2.0 and s["worst_return"] == -8.0
    assert s["n"] == 3 and s["median_days_held"] == 5 and s["open_at_horizon"] == 1 and s["mean_return"] == 1.33


def test_choose_safe_only_considers_stops_up_to_8():
    wide, tight = Rule(15, target_pct=20), Rule(8, target_pct=20)
    matrix = {wide.key(): [WIN, WIN, WIN], tight.key(): [WIN, LOSS, WIN]}
    assert sell_rules.choose(matrix, [wide, tight], [0, 1, 2], "safe") == tight
    assert sell_rules.choose(matrix, [wide, tight], [0, 1, 2], "risk") == wide


def test_choose_returns_none_when_no_eligible_results():
    wide, tight = Rule(15), Rule(5)
    matrix = {wide.key(): [WIN, WIN], tight.key(): [None, None]}
    assert sell_rules.choose(matrix, [wide, tight], [0, 1], "safe") is None


def _dates(years_counts):
    out = []
    for year, n in years_counts:
        out += [pd.Timestamp(f"{year}-03-01") + pd.Timedelta(days=i) for i in range(n)]
    return out


def test_walk_forward_never_scores_training_trades():
    a, b = Rule(8, target_pct=10), Rule(5, target_pct=10)
    dates = _dates([(2018, 10), (2019, 10), (2020, 10), (2021, 10), (2022, 10), (2023, 10)])
    early = [d.year < 2022 for d in dates]
    matrix = {a.key(): [WIN if e else LOSS for e in early], b.key(): [LOSS if e else WIN for e in early]}
    wf = sell_rules.walk_forward(matrix, [a, b], dates, "safe", "yearly")
    assert wf["picks"][0] == ("2021", a.key())        # 30 trades before 2021 -> first test year 2021
    year_2022 = [i for i, d in enumerate(dates) if d.year == 2022]
    assert all(wf["oos"][i].ret_pct < 0 for i in year_2022)   # A chosen on the past, scored on 2022 losses
    assert wf["periods"] == 3


def test_walk_forward_skips_years_without_30_prior_trades():
    a = Rule(8)
    dates = _dates([(2018, 15), (2019, 14), (2020, 5), (2021, 5)])
    wf = sell_rules.walk_forward({a.key(): [WIN] * len(dates)}, [a], dates, "safe", "yearly")
    assert [p[0] for p in wf["picks"]] == ["2021"]     # 29 before 2020, 34 before 2021


def test_split_mode_uses_latest_40_percent():
    a = Rule(8)
    dates = _dates([(2026, 10)])
    wf = sell_rules.walk_forward({a.key(): [WIN] * 10}, [a], dates, "safe", "split")
    assert len(wf["oos"]) == 4 and wf["periods"] == 1 and wf["picks"] == [("latest 40%", a.key())]
    assert sorted(wf["oos"]) == [6, 7, 8, 9]


def test_results_matrix_aligns_to_trades():
    good = bars([FLAT, (130, 131, 129, 130)])
    short = bars([FLAT] * 5, pad=0)
    m = sell_rules.results_matrix([good, short], [100.0, 100.0], [Rule(8, target_pct=20)], ZERO)
    row = m["s8_t20"]
    assert row[0].exit_kind == "target" and row[1] is None


def test_overnight_jump_is_flagged_as_unadjusted_corporate_action():
    split = bars([FLAT, FLAT, (10, 10.2, 9.8, 10)])           # opens at 10% of the previous close
    assert sell_rules.check_entry(split, 100.0) == "price_jump"
    bonus = bars([FLAT, (50, 51, 49, 50)])                      # 1:1 bonus halves the price
    assert sell_rules.check_entry(bonus, 100.0) == "price_jump"
    normal_drop = bars([FLAT, (70, 71, 69, 70)])                # -30% gap is a real move, kept
    assert sell_rules.check_entry(normal_drop, 100.0) is None


def test_jump_is_reported_even_on_a_short_path():
    short_split = bars([FLAT, (20, 21, 19, 20)] + [(20, 20, 20, 20)] * 5, pad=0)
    assert sell_rules.check_entry(short_split, 100.0) == "price_jump"
