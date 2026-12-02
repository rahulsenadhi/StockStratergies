import json
from datetime import date

from core import plan
from core.plan import Candidate, Holding

TODAY = date(2026, 11, 30)          # Monday, last weekday of November 2026
MID = date(2026, 11, 16)
SETTINGS = {"total_money": 1_000_000, "shares": {"monthly_rotation": 70, "momentum_edge": 30},
            "risk_per_trade_pct": 1.0, "max_per_stock_pct": 15.0}
STRATS = [{"id": "monthly_rotation", "name": "Monthly rotation", "past": "about 21% a year", "has_feed": True},
          {"id": "momentum_edge", "name": "Momentum", "past": "about 9% a year", "has_feed": True},
          {"id": "ipo_edge", "name": "IPO", "past": "about 2% a year", "has_feed": True}]


def monthly(n=5, price=100.0):
    return [Candidate(f"M{i}.NS", "monthly_rotation", price, float(10 - i), None) for i in range(n)]


def mom(sym, price=100.0, score=50.0, stop=-15.0):
    return Candidate(sym, "momentum_edge", price, score, stop)


def hold(sym, strategy="momentum_edge", value=100_000.0, action="HOLD", shares=1000, price=100.0):
    return Holding(sym, strategy, shares, value, price, action, None,
                   {"ema220": 90.0, "hard_stop": 85.0}, 2.0, "Explanation text")


def run(settings=SETTINGS, holdings=(), cands=None, today=TODAY, stale=False, strategies=STRATS):
    return plan.build_plan(settings, strategies, list(holdings), cands or {}, today,
                           plan.next_rotation(today), plan.rotation_due([today]) if today == TODAY else False, stale)


def test_basket_equal_split_on_rotation_day():
    p = run(cands={"monthly_rotation": monthly()})
    buys = [b for b in p["buy"] if b["strategy"] == "monthly_rotation"]
    assert len(buys) == 5 and all(b["amount"] == 140_000 and b["shares"] == 1400 for b in buys)
    assert buys[0]["hold"].startswith("Hold until")


def test_no_monthly_buys_off_rotation_day_but_preview_shown():
    p = run(cands={"monthly_rotation": monthly()}, today=MID)
    assert not [b for b in p["buy"] if b["strategy"] == "monthly_rotation"]
    assert p["monthly_preview"] == [f"M{i}.NS" for i in range(5)] and p["next_rotation"] == "2026-11-30"


def test_signal_risk_sizing_rounds_down():
    p = run(cands={"momentum_edge": [mom("A.NS")]}, today=MID)
    assert p["buy"] == [{"symbol": "A.NS", "strategy": "momentum_edge", "price": 100.0, "shares": 666,
                         "amount": 66_600.0, "hold": "Sell if it closes below its 220-day line or falls to ₹85.00 (-15%)"}]


def test_room_limit_puts_extra_signals_in_skipped():
    cands = {"momentum_edge": [mom(f"S{i}.NS", score=90 - i) for i in range(5)]}
    p = run(cands=cands, today=MID)
    assert [b["symbol"] for b in p["buy"]] == ["S0.NS", "S1.NS", "S2.NS", "S3.NS"]
    assert p["skipped"] == [{"symbol": "S4.NS", "strategy": "momentum_edge", "why": "No free room in Momentum's 30% share"}]


def test_one_stock_cap_limits_a_tight_stop_buy():
    p = run(cands={"momentum_edge": [mom("A.NS", stop=-5.0)]}, today=MID)
    assert p["buy"][0]["amount"] == 150_000.0 and p["buy"][0]["shares"] == 1500


def test_held_stock_is_not_bought_again():
    p = run(holdings=[hold("A.NS", value=50_000)], cands={"momentum_edge": [mom("A.NS")]}, today=MID)
    assert p["buy"] == [] and p["skipped"][0]["why"] == "Already held"


def test_monthly_sell_on_rotation_day_for_dropped_pick():
    held = [hold("M0.NS", "monthly_rotation", 140_000), hold("OLD.NS", "monthly_rotation", 140_000)]
    p = run(holdings=held, cands={"monthly_rotation": monthly()})
    assert [s["symbol"] for s in p["sell"]] == ["OLD.NS"] and p["sell"][0]["why"] == "Dropped out of the Monthly top 5"
    assert "M0.NS" not in [b["symbol"] for b in p["buy"]]


def test_exit_sells_and_review_holds_with_warning():
    p = run(holdings=[hold("X.NS", action="EXIT"), hold("R.NS", action="REVIEW")], today=MID)
    assert [s["symbol"] for s in p["sell"]] == ["X.NS"]
    r = [h for h in p["hold"] if h["symbol"] == "R.NS"][0]
    assert "Close to its sell line - watch it" in r["rule"]


def test_monthly_holding_gets_hold_until_rotation():
    p = run(holdings=[hold("M0.NS", "monthly_rotation", 140_000, action="EXIT")], today=MID)
    assert p["sell"] == [] and p["hold"][0]["rule"] == "Hold until Mon 30 Nov (month-end rotation)"


def test_over_budget_strategy_gets_no_buys():
    p = run(holdings=[hold("H.NS", value=400_000)], cands={"momentum_edge": [mom("A.NS")]}, today=MID)
    assert p["buy"] == []
    assert "Momentum is above its 30% share; no new Momentum buys until it shrinks." in p["notes"]


def test_cash_limit_buys_monthly_first():
    held = [hold("OTHER.NS", "other", value=900_000)]
    p = run(holdings=held, cands={"monthly_rotation": monthly(), "momentum_edge": [mom("A.NS")]})
    assert p["money"] == {"total": 1_000_000, "invested": 900_000.0, "cash": 100_000.0}
    assert [b["symbol"] for b in p["buy"]] == ["M0.NS"] and p["buy"][0]["amount"] == 100_000.0
    assert all(s["why"] == "Not enough cash left" for s in p["skipped"])


def test_stale_prices_hide_amounts():
    p = run(cands={"momentum_edge": [mom("A.NS")]}, today=MID, stale=True)
    assert "shares" not in p["buy"][0] and "amount" not in p["buy"][0]
    assert "Prices are old. Update data first." in p["notes"]


def test_total_money_unset():
    p = run(settings={**SETTINGS, "total_money": None}, cands={"momentum_edge": [mom("A.NS")]}, today=MID)
    assert p["buy"] == [] and "Enter your total money to see how much to buy." in p["notes"]
    assert p["money"]["cash"] == 0


def test_missing_or_zero_stop_uses_default():
    p = run(cands={"momentum_edge": [mom("A.NS", stop=None), mom("B.NS", stop=0.0, score=10)]}, today=MID)
    assert [b["shares"] for b in p["buy"]] == [666, 666]


def test_rotation_dates():
    assert plan.next_rotation(MID) == date(2026, 11, 30)
    assert plan.next_rotation(date(2026, 10, 31)) == date(2026, 11, 30)        # weekend after month-end
    assert plan.rotation_due([date(2026, 11, 27), date(2026, 11, 30)]) is True
    assert plan.rotation_due([date(2026, 11, 26), date(2026, 11, 27)]) is False
    # 30 Oct 2026 (Fri) closed: first session of November is the late rotation day
    assert plan.rotation_due([date(2026, 10, 29), date(2026, 11, 2)]) is True
    assert plan.rotation_due([date(2026, 10, 30), date(2026, 11, 2)]) is False


def test_unknown_share_ignored_and_new_strategy_at_zero():
    s = {**SETTINGS, "shares": {"monthly_rotation": 70, "momentum_edge": 30, "gone": 0}}
    p = run(settings=s, today=MID)
    assert "A share was set for gone, which is no longer a strategy; it is ignored." in p["notes"]
    ipo = [x for x in p["strategies"] if x["id"] == "ipo_edge"][0]
    assert ipo["share_pct"] == 0 and ipo["kind"] == "signal"
    assert [x for x in p["strategies"] if x["id"] == "monthly_rotation"][0]["kind"] == "basket"


def test_no_forbidden_words():
    p = run(holdings=[hold("R.NS", action="REVIEW")], cands={"momentum_edge": [mom(f"S{i}.NS") for i in range(6)]},
            today=MID, stale=True)
    text = json.dumps(p).lower()
    for word in ("sure", "guarantee", "no loss", "risk-free", "must buy", "median", "cagr", "p25"):
        assert word not in text, word


def test_rule_codes_become_plain_reasons():
    held = [Holding("A.NS", "momentum_edge", 10, 1000.0, 100.0, "EXIT", "hard stop", {}, -16.0, "x"),
            Holding("B.NS", "momentum_edge", 10, 1000.0, 100.0, "EXIT", "EMA220 break", {}, -3.0, "x")]
    p = run(holdings=held, today=MID)
    assert [s["why"] for s in p["sell"]] == ["Fell to its stop level (15% below your buy price)",
                                            "Closed below its 220-day line"]


# ---------------------------------------------------------------- final-review fixes

def test_same_stock_from_two_strategies_is_bought_once():
    cands = {"monthly_rotation": [Candidate("DUP.NS", "monthly_rotation", 100.0, 9.0, None)],
             "momentum_edge": [mom("DUP.NS", score=99)]}
    p = run(cands=cands)
    assert [b["symbol"] for b in p["buy"]] == ["DUP.NS"]
    assert p["skipped"] == [{"symbol": "DUP.NS", "strategy": "momentum_edge", "why": "Already on today's buy list"}]


def test_rotation_buys_use_money_from_rotation_sales():
    held = [hold("OLD1.NS", "monthly_rotation", 350_000), hold("OLD2.NS", "monthly_rotation", 350_000),
            hold("MOM.NS", "momentum_edge", 300_000)]
    p = run(holdings=held, cands={"monthly_rotation": monthly(2)})
    assert [s["symbol"] for s in p["sell"]] == ["OLD1.NS", "OLD2.NS"]
    assert [b["symbol"] for b in p["buy"]] == ["M0.NS", "M1.NS"]
    assert "Buys include the money from today's sales." in p["notes"]


def test_monthly_buys_respect_its_share():
    held = [hold("M0.NS", "monthly_rotation", 600_000)]
    p = run(holdings=held, cands={"monthly_rotation": monthly(3)})
    amounts = [b["amount"] for b in p["buy"] if b["strategy"] == "monthly_rotation"]
    assert sum(amounts) <= 100_000 + 1e-6


def test_total_below_holdings_gives_plain_prompt_and_no_buys():
    p = run(settings={**SETTINGS, "total_money": 500_000}, holdings=[hold("H.NS", "other", 600_000)],
            cands={"momentum_edge": [mom("A.NS")]}, today=MID)
    assert p["buy"] == []
    assert "Your total money is less than what you hold now (₹6,00,000). Update it to see buys." in p["notes"]


def test_pead_buy_carries_its_open_check_and_no_stop_text():
    strategies = STRATS + [{"id": "pead", "name": "PEAD", "past": "about 11% a year", "has_feed": True}]
    settings = {**SETTINGS, "shares": {"monthly_rotation": 60, "momentum_edge": 20, "pead": 20}}
    p = run(settings=settings, strategies=strategies, today=MID,
            cands={"pead": [Candidate("P.NS", "pead", 88.0, 3.0, None, 80.0)]})
    b = p["buy"][0]
    assert b["min_open"] == 80.0 and b["shares"] > 0
    assert b["hold"] == "Sell after 60 trading days, or the day before its next result"


def test_safe_play_buys_come_after_breakouts_and_say_their_stop():
    safe = Candidate("S.NS", "momentum_edge", 100.0, 99.0, -15.0, None, 104.0)     # 52-week high 104
    p = run(cands={"momentum_edge": [mom("B.NS", score=10.0), safe]}, today=MID)
    assert [b["symbol"] for b in p["buy"]] == ["B.NS", "S.NS"]                  # breakout first despite a lower score
    s = p["buy"][1]
    assert s["safe_play"] is True and s["breakout_level"] == 104.0
    assert s["hold"] == ("Safe play: sell if it closes below ₹94.00 (6% under the buy price) before it closes above "
                         "₹104.00; after that, sell if it closes below its 220-day line or falls to ₹85.00 (-15%)")
