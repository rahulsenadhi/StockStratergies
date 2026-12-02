"""research_nse_results: dates and times NSE companies filed quarterly results, since 2008."""
from datetime import datetime

import research_nse_results as rnr

ROW = {"symbol": "KNRCON", "broadCastDate": "31-Mar-2008 20:14:04", "filingDate": "31-Mar-2008 20:16",
       "fromDate": "01-Oct-2007", "toDate": "31-Dec-2007", "consolidated": "Non-Consolidated"}


def test_one_event_per_company_and_quarter_with_the_earliest_filing():
    late = {**ROW, "broadCastDate": "02-Apr-2008 10:00:00", "consolidated": "Consolidated"}
    other = {**ROW, "symbol": "ABC", "broadCastDate": "15-Feb-2008 11:00:00"}
    ev = rnr.events([late, ROW, other])
    assert ev == [
        {"symbol": "ABC", "filed": datetime(2008, 2, 15, 11, 0), "quarter_end": "2007-12-31"},
        {"symbol": "KNRCON", "filed": datetime(2008, 3, 31, 20, 14, 4), "quarter_end": "2007-12-31"},
    ]


def test_rows_without_a_quarter_or_a_date_are_dropped():
    yearly = {**ROW, "fromDate": "01-Apr-2007", "toDate": "31-Mar-2008"}
    undated = {**ROW, "broadCastDate": "-", "filingDate": "-"}
    assert rnr.events([yearly, undated]) == []


def test_filing_date_is_used_when_the_broadcast_time_is_missing():
    row = {**ROW, "broadCastDate": None}
    assert rnr.events([row])[0]["filed"] == datetime(2008, 3, 31, 20, 16)


def test_reaction_day_is_the_filing_day_before_the_close_else_the_next_trading_day():
    days = ["2008-03-28", "2008-03-31", "2008-04-01"]
    assert rnr.reaction_day(datetime(2008, 3, 31, 11, 0), days) == "2008-03-31"
    assert rnr.reaction_day(datetime(2008, 3, 31, 20, 14), days) == "2008-04-01"
    assert rnr.reaction_day(datetime(2008, 3, 29, 10, 0), days) == "2008-03-31"       # Saturday filing
    assert rnr.reaction_day(datetime(2008, 4, 1, 18, 0), days) is None                # no later day saved
