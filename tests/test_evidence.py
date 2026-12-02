"""core.evidence: how sure can we be about a strategy's past results (ranges and a plain verdict)."""
import pandas as pd
import pytest

from core import evidence as ev


def test_wilson_range_for_a_win_rate():
    lo, hi = ev.wilson(35, 45)                       # 78% of 45
    assert lo == pytest.approx(0.637, abs=0.005) and hi == pytest.approx(0.875, abs=0.005)
    assert ev.wilson(0, 0) == (None, None)


def test_bootstrap_range_for_the_average_is_repeatable():
    vals = [10.0, -5.0, 3.0, 8.0, -2.0, 12.0, -7.0, 4.0] * 5
    a = ev.mean_range(vals)
    assert a == ev.mean_range(vals)                  # fixed seed: same answer every run
    assert a[0] < sum(vals) / len(vals) < a[1]


@pytest.mark.parametrize("vals,verdict", [
    ([5.0] * 10 + [-1.0] * 5, "too_few"),                       # 15 trades
    ([10.0, -10.0] * 20, "unproven"),                           # average 0
    ([4.0, -1.0, 3.0] * 20, "some"),                            # 60 trades, clearly positive
    ([4.0, -1.0, 3.0] * 40, "strong"),                          # 120 trades, clearly positive
    ([-4.0, 1.0, -3.0] * 40, "loses"),                          # clearly negative
])
def test_verdict_rules(vals, verdict):
    assert ev.evidence(vals, "trades")["verdict"] == verdict


def test_evidence_words_and_numbers():
    e = ev.evidence([4.0, -1.0, 3.0] * 20, "trades")
    assert e["n"] == 60 and e["unit"] == "trades" and e["win_pct"] == pytest.approx(66.67, abs=0.01)
    assert e["win_lo"] < e["win_pct"] < e["win_hi"]
    assert e["text"].startswith("Some evidence")


def test_trade_returns_skip_open_trades_and_read_each_strategy_file(tmp_path):
    p = tmp_path / "t.csv"
    p.write_text("Ticker,PnL_Pct,Result,Status\nA,5,Win,Closed\nB,-3,Loss,Closed\nC,9,Open,Open\n", encoding="utf-8")
    assert ev.trade_returns(p) == [5.0, -3.0]
    q = tmp_path / "p.csv"
    q.write_text("ticker,return_pct\nA,2.5\nB,-1\n", encoding="utf-8")
    assert ev.trade_returns(q) == [2.5, -1.0]
    r = tmp_path / "r.csv"
    r.write_text("Date,Top5_Stocks,Portfolio_Value\n2024-01-31,x,100\n", encoding="utf-8")
    assert ev.trade_returns(r) is None                         # no per-trade returns in this file
    assert ev.trade_returns(tmp_path / "missing.csv") is None


def test_monthly_account_returns_when_there_is_no_trade_file():
    eq = pd.Series([100.0, 110.0, 99.0], index=pd.to_datetime(["2024-01-31", "2024-02-29", "2024-03-29"]))
    assert ev.monthly_returns(eq) == pytest.approx([10.0, -10.0])
