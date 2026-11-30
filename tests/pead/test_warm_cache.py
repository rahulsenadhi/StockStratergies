"""Yahoo warm-up for PEAD candidates: a capped number of first-time fetches per run."""
import pead_warm_cache as pw


def _ok(ticker, **kw):
    return {"earnings_dates": object(), "income_stmt": object(), "info": {"marketCap": 1}}


def test_fetches_at_most_max_new_first_time_stocks():
    calls = []

    def snap(ticker, **kw):
        calls.append(ticker)
        return _ok(ticker)

    got = pw.warm(["A", "B", "C", "D"], cached={"A"}, max_new=2, get=snap, pause=lambda: None)
    assert calls == ["A", "B", "C"]            # cached A refreshed, then 2 new
    assert got == {"refreshed": 1, "new_ok": 2, "no_results": 0, "new_failed": 0, "left": 1,
                   "stopped_early": False}


def test_stops_when_yahoo_keeps_failing():
    def snap(ticker, **kw):
        return {"earnings_dates": None, "income_stmt": None, "info": {}}

    got = pw.warm([f"T{i}" for i in range(20)], cached=set(), max_new=20,
                  get=snap, pause=lambda: None, max_fail_run=3)
    assert got["new_failed"] == 3 and got["stopped_early"] is True
    assert got["left"] == 17


def test_one_success_resets_the_failure_run():
    seq = iter([None, None, "ok", None, None, "ok"])

    def snap(ticker, **kw):
        return _ok(ticker) if next(seq) else {"earnings_dates": None, "income_stmt": None, "info": {}}

    got = pw.warm(list("ABCDEF"), cached=set(), max_new=6, get=snap, pause=lambda: None, max_fail_run=3)
    assert got["stopped_early"] is False and got["new_ok"] == 2 and got["new_failed"] == 4


def test_an_exception_counts_as_a_failure():
    def snap(ticker, **kw):
        raise RuntimeError("network")

    got = pw.warm(["A"], cached=set(), max_new=5, get=snap, pause=lambda: None)
    assert got["new_failed"] == 1


def test_stock_without_yahoo_results_does_not_stop_the_run():
    """Info loads but Yahoo lists no result dates: a fact about the stock, not throttling."""
    def snap(ticker, **kw):
        return {"earnings_dates": None, "income_stmt": object(), "info": {"marketCap": 1}}

    got = pw.warm([f"T{i}" for i in range(15)], cached=set(), max_new=15,
                  get=snap, pause=lambda: None, max_fail_run=3)
    assert got["no_results"] == 15 and got["new_failed"] == 0 and got["stopped_early"] is False


def test_cached_stock_without_results_is_not_refreshed():
    calls = []

    def snap(ticker, **kw):
        calls.append(ticker)
        return _ok(ticker)

    pw.warm(["A", "B"], cached={"A", "B"}, skip_refresh={"B"}, get=snap, pause=lambda: None)
    assert calls == ["A"]


def test_refused_result_dates_count_as_failure_not_no_results():
    def snap(ticker, **kw):
        return {"earnings_dates": None, "info": {"marketCap": 1}, "errors": ["earnings_dates"]}

    got = pw.warm(["A"], cached=set(), max_new=5, get=snap, pause=lambda: None)
    assert got["new_failed"] == 1 and got["no_results"] == 0
