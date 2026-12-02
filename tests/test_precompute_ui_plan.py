import json
from datetime import datetime

import holdings_check as hc
import precompute_ui_plan as pup
from core import notify
from core.exit_monitor import IST

NOW = datetime(2026, 11, 16, 18, 0, tzinfo=IST)          # Monday evening


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def setup(root, momentum=None, sessions=("2026-11-12", "2026-11-13", "2026-11-16")):
    write(root / "strategies_index.json", json.dumps({"strategies": [
        {"id": "monthly_rotation", "name": "Monthly Rotation", "equity_csv": "backtest_results.csv",
         "kpis_inline": {"cagr": 0.209, "max_dd": -0.12, "num_trades": 36}},
        {"id": "momentum_edge", "name": "Momentum Edge", "equity_csv": "momentum_edge_equity.csv",
         "kpis_inline": {"cagr": 0.088, "max_dd": -0.305, "num_trades": 140}},
        {"id": "pead", "name": "PEAD", "kpis_inline": {"cagr": 0.26, "max_dd": -0.03, "num_trades": 4}}]}))
    write(root / "backtest_results.csv", "Date,Portfolio_Value\n2023-11-30,1\n2026-11-12,2\n")
    write(root / "momentum_edge_equity.csv", "Date,Equity\n2017-01-04,1\n2026-11-11,2\n")
    write(root / "live_rankings.csv", "Rank,Ticker,Company,Current_Price,RS_Score\n" +
          "".join(f"{i},M{i}.NS,M{i},100,{10 - i}\n" for i in range(1, 7)))
    write(root / "ui_momentum.json", momentum if momentum is not None else json.dumps({"signals": [
        {"symbol": "BRK", "action": "BUY NOW", "close": 200.0, "score": 70.0, "stop_pct": -15.0},
        {"symbol": "WAT", "action": "WATCH", "close": 50.0, "score": 60.0, "stop_pct": -15.0}]}))
    write(root / "ui_portfolio.json", json.dumps({"positions": [
        {"symbol": "HELD.NS", "open_qty": 100, "avg_price": 90.0, "unrealised_pnl_pct": 11.1,
         "evaluation": {"strategy": "momentum_edge", "action": "EXIT", "rule": "EMA220 break",
                        "last_close": 100.0, "levels": {"ema220": 105.0, "hard_stop": 76.5},
                        "explanation": "x", "last_bar_date": sessions[-1]}}]}))
    write(root / "data" / "nse_bse" / "^NSEI.csv", "Date,Close\n" + "".join(f"{d},1\n" for d in sessions))
    write(root / "portfolio" / "settings.json", json.dumps({"plan": {"total_money": 1000000,
                                                                     "shares": {"monthly_rotation": 70, "momentum_edge": 30}}}))


def load(root):
    return json.loads((root / "ui_plan.json").read_text(encoding="utf-8"))


def test_builds_plan_from_saved_files(tmp_path):
    setup(tmp_path)
    assert pup.main([], root=tmp_path, now=NOW) == 0
    p = load(tmp_path)
    assert p["version"] == 1 and p["prices_as_of"] == "2026-11-16" and p["stale"] is False
    assert [s["symbol"] for s in p["sell"]] == ["HELD.NS"]
    assert [b["symbol"] for b in p["buy"]] == ["BRK.NS"]                 # BUY NOW only; Monthly waits for month-end
    assert p["monthly_preview"] == ["M1.NS", "M2.NS", "M3.NS", "M4.NS", "M5.NS"]
    mon = [s for s in p["strategies"] if s["id"] == "monthly_rotation"][0]
    assert mon["past"] == "about 21% a year, worst fall -12%, 3 years of data" and mon["name"] == "Monthly rotation"
    pead = [s for s in p["strategies"] if s["id"] == "pead"][0]
    assert pead["past"] == "Too few trades to judge (4)" and pead["has_feed"] is False


def test_corrupt_momentum_file_still_writes_plan(tmp_path):
    setup(tmp_path, momentum="{broken")
    assert pup.main([], root=tmp_path, now=NOW) == 0
    p = load(tmp_path)
    assert p["buy"] == [] and "Momentum: no daily picks today (its saved file could not be read)." in p["notes"]


def test_old_prices_are_marked_stale(tmp_path):
    setup(tmp_path, sessions=("2026-11-06", "2026-11-09", "2026-11-10"))
    pup.main([], root=tmp_path, now=NOW)
    p = load(tmp_path)
    assert p["stale"] is True and "Prices are old. Update data first." in p["notes"]


def test_plan_message_lists_actions_and_changes_key_with_content():
    plan = {"sell": [{"symbol": "HELD.NS", "shares": 100, "why": "Close below 220-day EMA"}],
            "buy": [{"symbol": "BRK.NS", "shares": 333, "amount": 66600.0, "hold": "Sell if it closes below its line"}]}
    m = notify.plan_message(plan, "2026-11-16")
    assert m["subject"] == "Today's plan 2026-11-16: 1 to sell, 1 to buy"
    assert "SELL HELD.NS - 100 shares - Close below 220-day EMA" in m["body"]
    assert "BUY BRK.NS - 333 shares (₹66,600) - Sell if it closes below its line" in m["body"]
    other = notify.plan_message({**plan, "sell": []}, "2026-11-16")
    assert m["key"].startswith("plan:2026-11-16:") and other["key"] != m["key"]
    assert notify.plan_message({"sell": [], "buy": []}, "2026-11-16") is None


def test_holdings_check_sends_plan_only_without_problems(tmp_path):
    (tmp_path / "portfolio").mkdir()
    (tmp_path / ".env").write_text("TELEGRAM_BOT_TOKEN=1:a\nTELEGRAM_CHAT_ID=1\n", encoding="utf-8")
    sent = []
    plan_doc = {"sell": [{"symbol": "HELD.NS", "shares": 1, "why": "x"}], "buy": []}

    def monitor(argv):
        (tmp_path / "ui_portfolio.json").write_text(json.dumps({"monitor": {"ok": True}, "positions": []}), encoding="utf-8")
        (tmp_path / "portfolio" / "alerts.json").write_text('{"version": 1, "state": {}, "alerts": []}', encoding="utf-8")
        return 0

    def planner(argv=None, root=None, now=None):
        (tmp_path / "ui_plan.json").write_text(json.dumps(plan_doc), encoding="utf-8")
        return 0
    now = datetime(2026, 11, 14, 16, 20, tzinfo=IST)
    hc.main([], now=now, root=tmp_path, fetch=lambda *a: None, monitor=monitor, planner=planner,
            senders={"telegram": lambda s, b: sent.append(s)})
    assert any(s.startswith("Today's plan") for s in sent)
    sent.clear()

    def failing(argv):
        raise RuntimeError("boom")
    hc.main([], now=datetime(2026, 11, 17, 16, 20, tzinfo=IST), root=tmp_path, fetch=lambda *a: None,
            monitor=failing, planner=planner, senders={"telegram": lambda s, b: sent.append(s)})
    assert not any(s.startswith("Today's plan") for s in sent) and any(s.startswith("Holdings check problem") for s in sent)


def test_empty_pead_file_means_no_picks_and_years_come_from_trades(tmp_path):
    setup(tmp_path)
    write(tmp_path / "pead_data" / "live_signals.csv", "")
    idx = json.loads((tmp_path / "strategies_index.json").read_text(encoding="utf-8"))
    idx["strategies"].append({"id": "ipo_edge", "name": "IPO Edge", "equity_csv": "ipo_edge_equity.csv",
                              "trades_csv": "ipo_edge_trades.csv",
                              "kpis_inline": {"cagr": 0.024, "max_dd": -0.042, "num_trades": 126}})
    write(tmp_path / "strategies_index.json", json.dumps(idx))
    write(tmp_path / "ipo_edge_equity.csv", "Date,Equity\n2016-01-04,1\n2026-11-11,2\n")
    write(tmp_path / "ipo_edge_trades.csv", "Ticker,Entry_Date\nA.NS,2025-11-20\nB.NS,2026-10-01\n")
    pup.main([], root=tmp_path, now=NOW)
    p = load(tmp_path)
    assert not any("PEAD" in n for n in p["notes"])
    ipo = [s for s in p["strategies"] if s["id"] == "ipo_edge"][0]
    assert ipo["past"] == "about 2% a year, worst fall -4%, 1 year of data"


def test_sell_reasons_are_plain_words(tmp_path):
    setup(tmp_path)
    pup.main([], root=tmp_path, now=NOW)
    assert load(tmp_path)["sell"][0]["why"] == "Closed below its 220-day line"


def test_old_momentum_picks_are_not_used(tmp_path):
    setup(tmp_path, momentum=json.dumps({"generated_at": "2026-11-10T18:00:00+05:30", "signals": [
        {"symbol": "BRK", "action": "BUY NOW", "close": 200.0, "score": 70.0, "stop_pct": -15.0}]}))
    pup.main([], root=tmp_path, now=NOW)
    p = load(tmp_path)
    assert p["buy"] == [] and any(n.startswith("Momentum: picks were last updated on Tue 10 Nov") for n in p["notes"])


def test_unreadable_holdings_hide_buys(tmp_path):
    setup(tmp_path)
    write(tmp_path / "ui_portfolio.json", json.dumps({"monitor": {"ok": False, "errors": ["ledger unreadable"]},
                                                      "positions": []}))
    pup.main([], root=tmp_path, now=NOW)
    p = load(tmp_path)
    assert p["buy"] == [] and "Your holdings could not be read, so buys are hidden until they can." in p["notes"]


def test_rotation_picks_are_frozen_and_stay_pending_until_done(tmp_path):
    rot = datetime(2026, 11, 30, 18, 0, tzinfo=IST)
    setup(tmp_path, sessions=("2026-11-26", "2026-11-27", "2026-11-30"))
    pup.main([], root=tmp_path, now=rot)
    first = load(tmp_path)
    assert [b["symbol"] for b in first["buy"] if b["strategy"] == "monthly_rotation"] == [f"M{i}.NS" for i in range(1, 6)]
    # next day, ranking changed but the plan keeps the frozen month-end picks until they are bought
    write(tmp_path / "live_rankings.csv", "Rank,Ticker,Company,Current_Price,RS_Score\n" +
          "".join(f"{i},N{i}.NS,N{i},100,{10 - i}\n" for i in range(1, 6)))
    write(tmp_path / "data" / "nse_bse" / "^NSEI.csv", "Date,Close\n2026-11-27,1\n2026-11-30,1\n2026-12-01,1\n")
    pup.main([], root=tmp_path, now=datetime(2026, 12, 1, 18, 0, tzinfo=IST))
    second = load(tmp_path)
    assert [b["symbol"] for b in second["buy"] if b["strategy"] == "monthly_rotation"] == [f"M{i}.NS" for i in range(1, 6)]


def test_mid_month_start_does_not_freeze_picks(tmp_path):
    setup(tmp_path)                                               # 16 Nov, no rotation state yet
    pup.main([], root=tmp_path, now=NOW)
    assert [b for b in load(tmp_path)["buy"] if b["strategy"] == "monthly_rotation"] == []


PEAD_HEAD = "ticker,result_date,price_at_result,sue,qualifies_long,size\n"


def test_pead_buys_only_results_bought_at_the_next_open(tmp_path):
    setup(tmp_path)
    write(tmp_path / "pead_data" / "live_signals.csv", PEAD_HEAD +
          "OLD.NS,2026-11-13,50.0,2.0,True,small\n"         # bought at the 16 Nov open: day passed
          "NEW.NS,2026-11-16,80.0,3.0,True,small\n")        # result on the last session: buy at the next open
    write(tmp_path / "data" / "nse_bse" / "NEW.NS.csv", "Date,Open,High,Low,Close,Volume\n2026-11-16,81,90,80,88,1\n")
    settings = json.loads((tmp_path / "portfolio" / "settings.json").read_text(encoding="utf-8"))
    settings["plan"]["shares"] = {"monthly_rotation": 60, "momentum_edge": 20, "pead": 20}
    write(tmp_path / "portfolio" / "settings.json", json.dumps(settings))
    pup.main([], root=tmp_path, now=NOW)
    p = load(tmp_path)
    pead = [b for b in p["buy"] if b["strategy"] == "pead"]
    assert [b["symbol"] for b in pead] == ["NEW.NS"]
    assert pead[0]["price"] == 88.0 and pead[0]["min_open"] == 80.0
    assert {"symbol": "OLD.NS", "strategy": "pead", "why": "Buy day passed"} in p["skipped"]


def test_pead_without_a_share_lists_nothing(tmp_path):
    setup(tmp_path)
    write(tmp_path / "pead_data" / "live_signals.csv", PEAD_HEAD + "OLD.NS,2026-11-13,50.0,2.0,True,small\n"
          "NEW.NS,2026-11-16,80.0,3.0,True,small\n")
    pup.main([], root=tmp_path, now=NOW)
    p = load(tmp_path)
    assert not any(r["strategy"] == "pead" for r in p["buy"] + p["skipped"])


def test_plan_message_says_pead_buys_wait_for_the_open_check():
    msg = notify.plan_message({"sell": [], "buy": [
        {"symbol": "P.NS", "strategy": "pead", "price": 88.0, "shares": 10, "amount": 880.0,
         "hold": "Sell after 60 trading days", "min_open": 1100.6}]}, "2026-11-16")
    assert "BUY P.NS - 10 shares (₹880) - only if it opens at ₹1,100.60 or more - Sell after 60 trading days" in msg["body"]


def _pead_share(root):
    settings = json.loads((root / "portfolio" / "settings.json").read_text(encoding="utf-8"))
    settings["plan"]["shares"] = {"monthly_rotation": 60, "momentum_edge": 20, "pead": 20}
    write(root / "portfolio" / "settings.json", json.dumps(settings))


def test_pead_buy_day_counts_from_today_when_prices_lag(tmp_path):
    setup(tmp_path, sessions=("2026-11-12", "2026-11-13"))        # Monday evening, prices only up to Friday
    _pead_share(tmp_path)
    write(tmp_path / "pead_data" / "live_signals.csv", PEAD_HEAD +
          "SAT.NS,2026-11-14,50.0,2.0,True,small\n"         # its buy open was Monday 16 Nov: passed
          "MON.NS,2026-11-16,80.0,3.0,True,small\n")
    pup.main([], root=tmp_path, now=NOW)
    p = load(tmp_path)
    assert [b["symbol"] for b in p["buy"] if b["strategy"] == "pead"] == ["MON.NS"]
    assert {"symbol": "SAT.NS", "strategy": "pead", "why": "Buy day passed"} in p["skipped"]


def test_pead_stock_with_a_new_result_is_not_also_marked_passed(tmp_path):
    setup(tmp_path)
    _pead_share(tmp_path)
    write(tmp_path / "pead_data" / "live_signals.csv", PEAD_HEAD +
          "TWO.NS,2026-08-13,50.0,2.0,True,small\nTWO.NS,2026-11-16,80.0,3.0,True,small\n")
    write(tmp_path / "data" / "nse_bse" / "TWO.NS.csv", "Date,Open,High,Low,Close,Volume\n2026-11-13,81,90,80,70,1\n")
    pup.main([], root=tmp_path, now=NOW)
    p = load(tmp_path)
    assert [b["price"] for b in p["buy"] if b["symbol"] == "TWO.NS"] == [80.0]     # close not from the last session
    assert not any(s["symbol"] == "TWO.NS" for s in p["skipped"])


def test_safe_play_signals_feed_the_plan_as_momentum_buys(tmp_path):
    setup(tmp_path, momentum=json.dumps({"signals": [
        {"symbol": "BRK", "action": "BUY NOW", "close": 200.0, "score": 70.0, "stop_pct": -15.0},
        {"symbol": "SAFE", "action": "FORMING", "close": 98.0, "score": 80.0, "stop_pct": -15.0, "safe_play": True,
         "high52": 100.0},
        {"symbol": "WAT", "action": "FORMING", "close": 50.0, "score": 60.0, "stop_pct": -15.0, "safe_play": False}]}))
    pup.main([], root=tmp_path, now=NOW)
    p = load(tmp_path)
    assert [b["symbol"] for b in p["buy"]] == ["BRK.NS", "SAFE.NS"]
    assert p["buy"][1]["safe_play"] is True and p["buy"][1]["breakout_level"] == 100.0
