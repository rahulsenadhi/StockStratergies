"""PEAD backtest entries on the wider stock list.

- A result on a non-trading day (Saturday results are common in India) is bought on the
  next trading day; before, only a result on the previous trading day was ever bought.
- Each new position gets 1/MAX_POSITIONS of equity, so a signal arriving while money is
  invested still gets bought (before, later signals got 0 shares).
"""
from datetime import date

import pandas as pd

import pead_backtest as pb


def _panel(tickers):
    dates = pd.bdate_range("2026-01-01", "2026-12-31")
    return pd.DataFrame({t: [100.0] * len(dates) for t in tickers}, index=dates)


def _ev(ticker, rd, qualifies=True):
    return {"ticker": ticker, "result_date": rd, "period_type": "Q", "sue": 3.0,
            "piotroski": 8, "pb": 1.0, "pb_sector_median": 2.0, "sue_decile": 10,
            "qualifies_long": qualifies}


def _run(events, tickers):
    px = _panel(tickers)
    return pb.run_backtest(events=pd.DataFrame(events), closes=px, opens=px,
                           start=date(2026, 1, 1), end=date(2026, 12, 31), initial_cash=1_000_000)


def test_saturday_result_is_bought_on_monday():
    res = _run([_ev("SAT.NS", date(2026, 1, 17))], ["SAT.NS"])     # 17 Jan 2026 is a Saturday
    assert res["trades"].iloc[0]["entry_date"] == date(2026, 1, 19)


def test_later_signal_still_gets_bought_while_money_is_invested():
    events = [_ev(f"S{i}.NS", date(2026, 1, 5 + i)) for i in range(5)]
    res = _run(events, [f"S{i}.NS" for i in range(5)])
    trades = res["trades"]
    assert len(trades) == 5
    assert (trades["shares"] > 0).all()
    first = trades.iloc[0]["shares"] * 100.0
    assert abs(first - 1_000_000 / pb.MAX_POSITIONS) < 100.0     # one slot of equity


def test_no_buy_when_all_slots_are_used():
    n = pb.MAX_POSITIONS + 2
    events = [_ev(f"S{i}.NS", date(2026, 1, 5)) for i in range(n)]
    res = _run(events, [f"S{i}.NS" for i in range(n)])
    assert len(res["trades"]) == pb.MAX_POSITIONS
