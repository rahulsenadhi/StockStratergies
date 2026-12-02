"""research_nse_actions: price factors of NSE bonuses and splits, from NSE's corporate-action text."""
import pytest

import research_nse_actions as rna


@pytest.mark.parametrize("subject,factor", [
    ("Bonus 1:1", 0.5),
    ("Bonus 3:2", 0.4),                                   # 3 new for every 2 held: 2 / 5
    ("Bonus 1:2", 2 / 3),
    ("Face Value Split (Sub-Division) - From Rs 10/- Per Share To Rs 2/- Per Share", 0.2),
    ("FACE VALUE SPLIT FROM RS.10/- TO RS.1/- PER SHARE", 0.1),
    ("Face Value Split (Sub-Division) - From Re 1/- Per Share To Re 0.50/- Per Share", 0.5),
    ("Consolidation Of Shares From Rs 1 To Rs 10", 10.0),
    ("Dividend - Rs 5 Per Share", None),
    ("Rights 1:5 @ Premium Rs 20", None),
    ("Bonus 1:1 And Dividend Rs 2", 0.5),
])
def test_factor_from_subject(subject, factor):
    got = rna.factor(subject)
    assert (got is None and factor is None) or got == pytest.approx(factor)


def test_rows_to_actions_keeps_dated_equity_actions_only():
    rows = [{"symbol": "TCS", "series": "EQ", "exDate": "31-May-2018", "subject": "Bonus 1:1"},
            {"symbol": "XYZ", "series": "EQ", "exDate": "-", "subject": "Bonus 1:1"},
            {"symbol": "ABC", "series": "EQ", "exDate": "01-Jan-2010", "subject": "Dividend Rs 2"}]
    assert rna.actions(rows) == {"TCS": [("2018-05-31", 0.5)]}
