"""PEAD rule test: backtest the same saved results under different quality rules."""
from datetime import date

import pandas as pd

import research_pead_rules as rr


def _events():
    return pd.DataFrame([
        # ticker, decile, piotroski, pb, median
        {"ticker": "A.NS", "result_date": date(2026, 1, 5), "sue_decile": 10, "piotroski": 8.0, "pb": 1.0, "pb_sector_median": 2.0},
        {"ticker": "B.NS", "result_date": date(2026, 1, 5), "sue_decile": 10, "piotroski": float("nan"), "pb": 1.0, "pb_sector_median": 2.0},
        {"ticker": "C.NS", "result_date": date(2026, 1, 5), "sue_decile": 10, "piotroski": 5.0, "pb": 1.0, "pb_sector_median": 2.0},
        {"ticker": "D.NS", "result_date": date(2026, 1, 5), "sue_decile": 9, "piotroski": 9.0, "pb": 1.0, "pb_sector_median": 2.0},
        {"ticker": "E.NS", "result_date": date(2026, 1, 5), "sue_decile": 10, "piotroski": 9.0, "pb": 3.0, "pb_sector_median": 2.0},
    ])


QUALITY = pd.Series(["middle", "high", "high", "high", "high"])


def test_rules():
    m = rr.rule_masks(_events(), QUALITY)
    picked = {k: sorted(_events().loc[v, "ticker"]) for k, v in m.items()}
    assert picked["today"] == ["A.NS"]                       # Piotroski >= 7
    assert picked["mixed"] == ["A.NS", "B.NS"]               # B has no Piotroski, quality high
    assert picked["quality"] == ["B.NS", "C.NS"]             # quality high, ignores Piotroski
    assert picked["surprise_only"] == ["A.NS", "B.NS", "C.NS"]   # top decile and cheap P/B only


def test_signal_stats():
    ev = pd.DataFrame({"fwd_60d_return": [10.0, -5.0, float("nan"), 3.0]})
    got = rr.signal_stats(ev, pd.Series([True, True, True, False]))
    assert got == {"signals": 3, "with_prices": 2, "avg_return_pct": 2.5, "win_rate": 0.5}


def test_run_writes_every_rule(tmp_path):
    days = pd.bdate_range("2026-01-01", "2026-06-30")
    px = pd.DataFrame({t: [100.0 + i for i in range(len(days))] for t in "ABCDE"}, index=days)
    px.columns = [f"{c}.NS" for c in px.columns]
    ev = _events().assign(sector="IT", period_type="Q", sue=3.0, qualifies_long=False)
    doc = rr.run(ev, px, px, lambda events: QUALITY, out=tmp_path / "out.json",
                 start=date(2026, 1, 1), end=date(2026, 6, 30))
    assert set(doc["rules"]) == {"today", "mixed", "quality", "surprise_only"}
    assert doc["rules"]["today"]["backtest"]["num_trades"] == 1
    assert doc["rules"]["mixed"]["signals"]["signals"] == 2
    assert (tmp_path / "out.json").exists()
