"""Sell plan saved with a buy: frozen from the sell-rule research, checked on daily bars."""
import pandas as pd
import pytest

from core import sell_plan as sp
from core import sell_rules as sr
from core.exit_monitor import Evaluation

RESEARCH = {
    "generated_at": "2026-12-01T15:07:51+05:30",
    "strategies": {
        "momentum_edge": {
            "safe_plan": {"rule_key": "s8_t10", "label": "Stop -8%, sell at +10%", "success_rate": 0.381,
                          "mean_return": -1.56, "worst_return": -12.44, "n": 97},
            "risk_plan": {"rule_key": "s15_tr15_d90", "label": "x", "success_rate": 0.3, "mean_return": 2.8,
                          "worst_return": -21.2, "n": 97},
        },
        "pead": {"error": "boom"},
    },
}


def bars(rows, start="2026-11-02"):
    """rows = [(open, high, low, close), ...] on business days from ``start``."""
    idx = pd.bdate_range(start, periods=len(rows))
    df = pd.DataFrame(rows, index=idx, columns=["Open", "High", "Low", "Close"], dtype=float)
    df["ema220"] = 50.0
    return df


def plan(**over):
    base = {"choice": "safe", "rule_key": "s8_t10", "label": "Stop -8%, sell at +10%", "stop_pct": 8.0,
            "target_pct": 10.0, "trail_pct": None, "max_days": None, "ema_exit": False}
    return {**base, **over}


# ---------------------------------------------------------------- rule keys

def test_every_research_rule_key_parses_back_to_its_rule():
    for rule in sr.build_grid():
        assert sr.parse_key(rule.key()) == rule


@pytest.mark.parametrize("bad", ["", "t10", "s8_x3", "s8_t", "s-8", "s8_t10_t20"])
def test_bad_rule_keys_are_rejected(bad):
    with pytest.raises(ValueError):
        sr.parse_key(bad)


# ---------------------------------------------------------------- freezing at the buy

def test_own_exit_is_saved_without_levels():
    assert sp.freeze_plan("own", "momentum_edge", RESEARCH) == {"choice": "own"}


def test_safe_plan_is_frozen_from_the_research():
    p = sp.freeze_plan("safe", "momentum_edge", RESEARCH)
    assert p == {"choice": "safe", "rule_key": "s8_t10", "label": "Stop -8%, sell at +10%",
                 "stop_pct": 8.0, "target_pct": 10.0, "trail_pct": None, "max_days": None, "ema_exit": False,
                 "past_success_rate": 0.381, "past_mean_return": -1.56, "past_worst_return": -12.44,
                 "past_trades": 97, "research_at": "2026-12-01T15:07:51+05:30"}


def test_risk_plan_keeps_trail_and_time_limit():
    p = sp.freeze_plan("risk", "momentum_edge", RESEARCH)
    assert (p["stop_pct"], p["trail_pct"], p["max_days"], p["target_pct"]) == (15.0, 15.0, 90, None)


@pytest.mark.parametrize("choice,strategy", [("safe", "pead"), ("safe", "other"), ("safe", "ipo_edge"),
                                             ("best", "momentum_edge")])
def test_plan_that_cannot_be_found_is_an_error(choice, strategy):
    with pytest.raises(ValueError):
        sp.freeze_plan(choice, strategy, RESEARCH)


def test_missing_research_file_is_an_error_for_safe_but_not_own():
    with pytest.raises(ValueError):
        sp.freeze_plan("safe", "momentum_edge", None)
    assert sp.freeze_plan("own", "momentum_edge", None) == {"choice": "own"}


@pytest.mark.parametrize("value,ok", [
    ({"choice": "own"}, True), (plan(), True), ({"choice": "nope"}, False), ("safe", False),
    (plan(stop_pct=-1), False), (plan(stop_pct="8"), False), (plan(max_days=0), False),
    (plan(target_pct=float("nan")), False),
])
def test_saved_plan_shape_check(value, ok):
    assert (sp.plan_errors(value) == []) is ok


# ---------------------------------------------------------------- checking on daily bars

def test_waiting_plan_reports_its_price_levels():
    s = sp.check_plan(plan(), 100.0, "2026-11-02", bars([(100, 103, 97, 101), (101, 104, 98, 102)]))
    assert s["state"] == "waiting"
    assert (s["stop_price"], s["target_price"], s["days_held"]) == (92.0, 110.0, 2)
    assert s["date"] is None and s["sell_by_day"] is None


def test_stop_reached_on_the_low():
    s = sp.check_plan(plan(), 100.0, "2026-11-02",
                      bars([(100, 103, 97, 101), (99, 100, 91.5, 95), (96, 120, 95, 118)]))
    assert (s["state"], s["date"], s["level"]) == ("stop", "2026-11-03", 92.0)


def test_target_reached_on_the_high():
    s = sp.check_plan(plan(), 100.0, "2026-11-02", bars([(100, 103, 97, 101), (104, 111, 103, 108)]))
    assert (s["state"], s["date"], s["level"]) == ("target", "2026-11-03", 110.0)


def test_gap_below_the_stop_counts_on_the_open():
    s = sp.check_plan(plan(), 100.0, "2026-11-02", bars([(100, 103, 97, 101), (90, 95, 89, 94)]))
    assert (s["state"], s["level"]) == ("stop", 90.0)


def test_bars_before_the_buy_are_ignored():
    s = sp.check_plan(plan(), 100.0, "2026-11-04",
                      bars([(80, 80, 70, 75), (120, 130, 119, 125), (100, 103, 97, 101)]))
    assert s["state"] == "waiting" and s["days_held"] == 1


def test_time_limit_counts_trading_days_from_the_buy_day():
    rows = [(100, 101, 99, 100)] * 3
    s = sp.check_plan(plan(target_pct=None, max_days=3), 100.0, "2026-11-02", bars(rows))
    assert (s["state"], s["date"], s["level"]) == ("time", "2026-11-04", 100.0)
    w = sp.check_plan(plan(target_pct=None, max_days=5), 100.0, "2026-11-02", bars(rows))
    assert (w["state"], w["sell_by_day"], w["days_held"]) == ("waiting", 5, 3)


def test_trail_starts_after_the_gain_and_fires_on_the_close():
    rows = [(100, 101, 99, 100), (110, 121, 110, 120), (118, 119, 101, 101)]
    s = sp.check_plan(plan(target_pct=None, trail_pct=15.0), 100.0, "2026-11-02", bars(rows))
    assert (s["state"], s["date"], s["level"]) == ("trail", "2026-11-04", 102.0)


def test_ema_exit_fires_on_a_close_below_the_line():
    b = bars([(100, 101, 99, 100), (100, 101, 99, 100)])
    b.loc[b.index[1], "ema220"] = 100.5
    s = sp.check_plan(plan(target_pct=None, ema_exit=True), 100.0, "2026-11-02", b)
    assert (s["state"], s["date"]) == ("ema", "2026-11-03")


def test_close_only_bars_still_work():
    b = bars([(100, 100, 100, 100), (111, 111, 111, 111)])[["Close", "ema220"]]
    s = sp.check_plan(plan(), 100.0, "2026-11-02", b)
    assert s["state"] == "target"


def test_unknown_buy_date_checks_only_the_latest_bar():
    s = sp.check_plan(plan(), 100.0, None, bars([(80, 80, 70, 75), (100, 103, 97, 101)]))
    assert s["state"] == "waiting" and s["days_held"] is None


def test_no_usable_bars_is_unknown():
    assert sp.check_plan(plan(), 100.0, "2026-12-01", bars([(100, 101, 99, 100)]))["state"] == "unknown"
    assert sp.check_plan(plan(), 100.0, "2026-11-02", None)["state"] == "unknown"


# ---------------------------------------------------------------- applying to the holding check

def ev(action="HOLD", rule=None, status="OK"):
    return Evaluation(symbol="T.NS", action=action, rule=rule, explanation="x", data_status=status,
                      last_bar_date="2026-11-04")


def test_reached_plan_turns_hold_into_exit():
    out = sp.apply_plan(ev(), {"state": "target", "date": "2026-11-03", "level": 110.0}, plan())
    assert (out.action, out.rule) == ("EXIT", "sell plan: target")
    assert "110.00" in out.explanation and "2026-11-03" in out.explanation
    assert out.levels["sell_plan"]["state"] == "target"


def test_reached_plan_turns_review_into_exit():
    out = sp.apply_plan(ev("REVIEW", "no automated rules"), {"state": "stop", "date": "d", "level": 92.0}, plan())
    assert (out.action, out.rule) == ("EXIT", "sell plan: stop")


@pytest.mark.parametrize("action,status", [("EXIT", "OK"), ("STALE", "STALE"), ("DATA UNAVAILABLE", "DATA UNAVAILABLE")])
def test_stronger_or_data_states_are_kept(action, status):
    out = sp.apply_plan(ev(action, "hard stop", status), {"state": "target", "date": "d", "level": 1.0}, plan())
    assert out.action == action and out.levels["sell_plan"]["state"] == "target"


def test_waiting_plan_keeps_the_action_and_adds_levels():
    out = sp.apply_plan(ev(), {"state": "waiting", "stop_price": 92.0}, plan())
    assert out.action == "HOLD" and out.levels["sell_plan"]["stop_price"] == 92.0
    assert out.levels["sell_plan"]["label"] == "Stop -8%, sell at +10%"


# ---------------------------------------------------------------- review fixes

def test_close_fill_strategies_start_the_day_after_the_buy():
    rows = [(100, 101, 90, 100), (100, 101, 99, 100)]       # buy-day low under the stop
    s = sp.check_plan(plan(), 100.0, "2026-11-02", bars(rows), include_buy_day=False)
    assert s["state"] == "waiting" and s["days_held"] == 1


def test_frozen_entry_and_date_drive_the_levels():
    p = sp.with_entry(plan(), 200.0, "2026-11-03")
    assert (p["entry_price"], p["buy_date"]) == (200.0, "2026-11-03")
    s = sp.check_plan(p, 999.0, "2020-01-01", bars([(200, 201, 199, 200), (200, 201, 199, 200)]))
    assert (s["stop_price"], s["days_held"]) == (184.0, 1)


def test_missing_prices_are_skipped_not_compared():
    b = bars([(100, 103, 97, 101), (float("nan"), float("nan"), float("nan"), float("nan")), (101, 104, 98, 102)])
    s = sp.check_plan(plan(), 100.0, "2026-11-02", b)
    assert s["state"] == "waiting" and s["days_held"] == 2
    b2 = bars([(100, 103, 97, 101), (float("nan"), float("nan"), 90, 95)])   # only open/high missing
    assert sp.check_plan(plan(), 100.0, "2026-11-02", b2)["state"] == "stop"


def test_unknown_buy_date_is_reported():
    s = sp.check_plan(plan(), 100.0, None, bars([(100, 103, 97, 101)]))
    assert s["date_known"] is False
    assert sp.check_plan(plan(), 100.0, "2026-11-02", bars([(100, 103, 97, 101)]))["date_known"] is True


def test_reached_plan_keeps_the_strategy_rule_text():
    out = sp.apply_plan(ev("REVIEW", "no automated rules"), {"state": "stop", "date": "d", "level": 92.0}, plan())
    assert out.explanation.endswith("Strategy's own rules: x")


@pytest.mark.parametrize("bad", [plan(label="x" * 500), plan(extra="y"), plan(rule_key="s1e3"), plan(label=7)])
def test_stored_plan_dict_is_whitelisted(bad):
    assert sp.plan_errors(bad)


def test_full_frozen_plan_passes_the_check():
    full = sp.with_entry(sp.freeze_plan("safe", "momentum_edge", RESEARCH), 100.0, "2026-11-02")
    assert sp.plan_errors(full) == []


@pytest.mark.parametrize("bad", ["s1e3", "s8_t1e1", "s8.5.1", "s 8"])
def test_rule_keys_only_take_plain_numbers(bad):
    with pytest.raises(ValueError):
        sr.parse_key(bad)


# ---------------------------------------------------------------- Safe play exit (core.edge_filters)

def safe(level=110.0, **over):
    return {**sp.freeze_plan("safe_play", "momentum_edge", None, breakout_level=level), **over}


def test_safe_play_is_frozen_with_its_6_pct_stop_and_breakout_level():
    p = safe()
    assert p["choice"] == "safe_play" and p["stop_pct"] == 6.0 and p["breakout_level"] == 110.0
    assert "6%" in p["label"] and sp.plan_errors(sp.with_entry(p, 100.0, "2026-11-02")) == []


@pytest.mark.parametrize("strategy,level", [("pead", 110.0), ("other", 110.0), ("momentum_edge", None),
                                            ("momentum_edge", 0.0), ("momentum_edge", float("nan"))])
def test_safe_play_needs_momentum_edge_and_a_known_52_week_high(strategy, level):
    with pytest.raises(ValueError):
        sp.freeze_plan("safe_play", strategy, None, breakout_level=level)


@pytest.mark.parametrize("over", [{"breakout_level": -1.0}, {"breakout_level": "110"}, {"stop_pct": 0},
                                  {"label": ""}])
def test_bad_saved_safe_play_is_rejected(over):
    assert sp.plan_errors(safe(**over)) != []


def test_safe_play_sells_on_a_close_below_the_stop_before_the_breakout():
    rows = [(100, 101, 93, 95), (95, 96, 92, 93.5), (94, 120, 93, 115)]   # low under 94 first, close under day 2
    s = sp.check_plan(safe(), 100.0, "2026-11-02", bars(rows))
    assert (s["state"], s["date"], s["level"], s["stop_price"]) == ("safe_stop", "2026-11-03", 93.5, 94.0)
    assert s["breakout_level"] == 110.0


def test_safe_play_hands_over_to_the_strategy_after_the_breakout():
    rows = [(100, 112, 99, 111), (111, 112, 80, 85)]                        # breakout close, then a crash
    s = sp.check_plan(safe(), 100.0, "2026-11-02", bars(rows))
    assert (s["state"], s["date"]) == ("broke_out", "2026-11-02")
    out = sp.apply_plan(ev(), s, safe())
    assert out.action == "HOLD"                                              # the own 15% stop / 220-day line rule now


def test_safe_play_waiting_and_reached_texts():
    s = sp.check_plan(safe(), 100.0, "2026-11-02", bars([(100, 101, 99, 100)]))
    assert s["state"] == "waiting" and s["stop_price"] == 94.0
    out = sp.apply_plan(ev(), {"state": "safe_stop", "date": "2026-11-03", "level": 93.5}, safe())
    assert (out.action, out.rule) == ("EXIT", "sell plan: safe_stop") and "6%" in out.explanation


def test_breakout_level_is_the_highest_close_of_the_year_before_the_buy():
    idx = pd.bdate_range("2025-01-01", periods=300)
    closes = pd.Series(range(300), index=idx, dtype=float)
    frame = pd.DataFrame({"Close": closes})
    day = idx[280].strftime("%Y-%m-%d")
    assert sp.breakout_level(frame, day) == 279.0                          # last close before the buy day
    assert sp.breakout_level(frame.iloc[:10], idx[5].strftime("%Y-%m-%d")) is None   # under a year of data
    assert sp.breakout_level(None, day) is None
