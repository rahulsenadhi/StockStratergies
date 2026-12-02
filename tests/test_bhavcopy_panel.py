"""research_bhavcopy_panel: per-stock price history from NSE daily files, adjusted with NSE's bonus/split list."""
import pandas as pd
import pytest

import research_bhavcopy_panel as rbp


def rows(closes, vols=None):
    idx = pd.bdate_range("2018-05-28", periods=len(closes))
    vols = vols or [1000.0] * len(closes)
    return pd.DataFrame({"Open": closes, "High": closes, "Low": closes, "Close": closes, "Volume": vols}, index=idx)


def test_a_bonus_halves_every_earlier_price_and_doubles_earlier_volume():
    df = rows([200.0, 202.0, 100.0, 102.0], [1000.0, 1000.0, 2000.0, 2000.0])
    adj = rbp.adjust(df, [("2018-05-30", 0.5)])
    assert list(adj["Close"]) == pytest.approx([100.0, 101.0, 100.0, 102.0])
    assert list(adj["Volume"]) == pytest.approx([2000.0, 2000.0, 2000.0, 2000.0])


def test_two_actions_multiply_for_the_oldest_prices():
    df = rows([400.0, 200.0, 100.0])
    adj = rbp.adjust(df, [("2018-05-29", 0.5), ("2018-05-30", 0.5)])
    assert list(adj["Close"]) == pytest.approx([100.0, 100.0, 100.0])


def test_no_actions_leaves_prices_alone_and_ex_dates_on_holidays_still_apply():
    df = rows([100.0, 50.0])
    assert list(rbp.adjust(df, [])["Close"]) == [100.0, 50.0]
    # ex-date on a Sunday (no row that day): applies to every row before it
    assert list(rbp.adjust(rows([100.0, 50.0, 50.0, 50.0, 50.0, 50.0, 50.0]), [("2018-06-03", 0.5)])["Close"])[:5] == \
        pytest.approx([50.0, 25.0, 25.0, 25.0, 25.0])


def test_big_unexplained_drops_are_listed():
    df = rows([100.0, 101.0, 45.0, 46.0])
    assert rbp.suspect_drops(df, "XYZ") == [("XYZ", "2018-05-30", -55.4)]


def test_missed_splits_are_fixed_unit_breaks_cut_and_real_crashes_kept():
    split = rbp.repair(rows([200.0, 202.0, 101.5, 102.0]))          # -49.75%: a 1:2 split NSE's list missed
    assert list(split["Close"]) == pytest.approx([100.0, 101.0, 101.5, 102.0])
    unit = rbp.repair(rows([1000.0, 1010.0, 10.1, 10.2]))           # -99%: fund unit change / data break
    assert list(unit["Close"]) == [10.1, 10.2]
    crash = rbp.repair(rows([100.0, 101.0, 45.0, 46.0]))            # -55%: not a split size, a real fall
    assert list(crash["Close"]) == [100.0, 101.0, 45.0, 46.0]


def test_build_by_year_writes_each_stock_once_adjusted(tmp_path, monkeypatch):
    cache = tmp_path / "cache"
    cache.mkdir()
    head = "SYMBOL,SERIES,OPEN,HIGH,LOW,CLOSE,PREVCLOSE,TOTTRDQTY\n"
    for day, px in (("20171229", 200), ("20180102", 202), ("20180103", 101)):
        (cache / f"{day}.csv").write_text(head + f"ABC,EQ,{px},{px},{px},{px},{px},100\n", encoding="utf-8")
    monkeypatch.setattr(rbp, "CACHE", cache)
    import research_nse_actions
    monkeypatch.setattr(research_nse_actions, "load", lambda: {"ABC": [("2018-01-03", 0.5)]})
    out = tmp_path / "out"
    got = rbp.build(out=out, start="2017-01-01")
    df = pd.read_csv(out / "ABC.NS.csv", index_col=0)
    assert list(df["Close"]) == pytest.approx([100.0, 101.0, 101.0])
    assert got["stocks"] == 1 and got["days"] == 3
    assert not (out / "_raw").exists()                              # temporary per-stock files removed
