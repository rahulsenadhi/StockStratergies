"""precompute_ui_pead: the PEAD page in plain words - what to buy, recent picks, why so few, does it work."""
import json
from datetime import date

import numpy as np
import pandas as pd
import pytest

import precompute_ui_pead as pup

SIGNAL = {"ticker": "ABC.NS", "sector": "Industrials", "result_date": "2026-11-04", "eps_actual": 9.75,
          "eps_expected": 8.1, "price_at_result": 100.0, "quality": "high", "pb": 3.0, "pb_sector_median": 5.0,
          "size": "small", "sue": 2.5}


def bars(rows):
    df = pd.DataFrame(rows, columns=["Date", "Open", "Close"])
    df.index = pd.to_datetime(df.pop("Date"))
    return df.assign(High=df["Close"], Low=df["Close"])


def test_result_after_the_last_market_day_is_a_buy_at_the_next_open():
    got = pup.pick_status(SIGNAL, bars([("2026-11-03", 99, 99)]), last_day=date(2026, 11, 4))
    assert got["status"] == "buy_now" and got["min_open"] == 100.0 and got["symbol"] == "ABC"


def test_open_below_the_close_before_the_result_means_the_rule_skipped_it():
    got = pup.pick_status(SIGNAL, bars([("2026-11-04", 99, 99), ("2026-11-05", 98, 101)]), last_day=date(2026, 11, 6))
    assert got["status"] == "skipped" and got["buy_date"] == "2026-11-05"


def test_a_bought_pick_shows_its_change_and_sell_by_day():
    got = pup.pick_status(SIGNAL, bars([("2026-11-04", 99, 99), ("2026-11-05", 102, 104), ("2026-11-06", 105, 110)]),
                          last_day=date(2026, 11, 6))
    assert got["status"] == "holding" and got["buy_price"] == 102.0 and got["last_close"] == 110.0
    assert got["change_pct"] == pytest.approx(7.84, abs=0.01)
    assert got["sell_by"] == str(np.busday_offset("2026-11-05", 60))


def test_after_60_trading_days_the_pick_is_sold():
    days = pd.bdate_range("2026-01-05", periods=70)
    rows = [(d.strftime("%Y-%m-%d"), 100.0, 100.0 + i) for i, d in enumerate(days)]
    got = pup.pick_status({**SIGNAL, "result_date": "2026-01-02"}, bars(rows), last_day=date(2026, 4, 10))
    assert got["status"] == "sold" and got["sell_date"] == days[60].strftime("%Y-%m-%d")
    assert got["change_pct"] == pytest.approx(60.0)


def test_no_prices_after_a_passed_buy_day_says_so():
    got = pup.pick_status(SIGNAL, bars([("2026-11-03", 99, 99)]), last_day=date(2026, 11, 10))
    assert got["status"] == "no_prices"


def test_funnel_counts_each_check_of_the_buy_rule():
    base = {"resultDate": "2026-11-01", "sueDecile": 10, "pb": 2, "pbSectorMedian": 3, "quality": "high", "size": "small",
            "qualifiesLong": False}
    rows = [
        {**base, "qualifiesLong": True},
        {**base, "size": "large"},
        {**base, "pb": 9},
        {**base, "sueDecile": 4},
        {**base, "resultDate": "2026-01-01", "qualifiesLong": True},          # before the window
    ]
    assert pup.funnel(rows, since="2026-09-01") == {"since": "2026-09-01", "results": 4, "big_surprise": 3,
                                                    "cheaper_than_sector": 2, "quality_not_large": 1, "picked": 1}


def test_market_check_uses_the_200_day_average():
    idx = pd.bdate_range("2026-01-01", periods=201)
    got = pup.market(pd.DataFrame({"Close": [100.0] * 200 + [110.0]}, index=idx))
    assert got["up"] is True and got["avg200"] == pytest.approx(100.05) and got["date"] == idx[-1].strftime("%Y-%m-%d")
    assert pup.market(None) is None


def test_long_evidence_picks_plain_numbers(tmp_path):
    def both(n, mean, lo, hi, win):
        stats = {"n": n, "mean": mean, "mean_lo": lo, "mean_hi": hi, "win_pct": win}
        return {"after_charges": stats, "over_nifty": stats}
    doc = {"first": "2008-01-03", "last": "2025-02-14", "big_positive_open_ok (closest to live PEAD)": both(2923, 3.1, 2.3, 3.9, 56),
           "live_like_2008_2020": both(1430, 1.0, -0.1, 2.2, 52), "live_like_2021_on": both(1493, 5.1, 4.0, 6.2, 60),
           "live_like_market_up": both(2292, 4.3, 3.4, 5.3, 58), "live_like_market_down": both(631, -1.4, -2.9, 0.2, 50)}
    path = tmp_path / "pead_long_research.json"
    path.write_text(json.dumps(doc), encoding="utf-8")
    got = pup.long_evidence(path)
    assert got["all"]["n"] == 2923 and got["market_down"]["over_nifty"] == -1.4
    assert got["early"]["over_nifty_lo"] == -0.1 and got["first"] == "2008-01-03"
    assert pup.long_evidence(tmp_path / "missing.json") is None
