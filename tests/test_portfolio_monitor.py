import json
from datetime import date, datetime

import pandas as pd
import pytest

import portfolio_monitor as pm
from core.exit_monitor import IST
from core.portfolio import append_transaction, load_ledger, positions
from core.portfolio_alerts import acknowledge, load_alerts
from tests.test_exit_monitor import make_bars, uptrend
from tests.test_portfolio_ledger import buy, opening

NOW = datetime(2026, 11, 9, 18, 0, tzinfo=IST)
NIFTY = date(2026, 11, 6)
UNI = {"APLAPOLLO.NS": {"name": "APL", "exchange": "NSE", "isin": "X"},
       "BHARATGEAR.NS": {"name": "BG", "exchange": "NSE", "isin": "Y"}}


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(pm, "universe_index", lambda *a, **k: UNI)
    d = tmp_path / "portfolio"
    d.mkdir()
    return d, tmp_path / "ui.json"


def add(d, tx):
    return append_transaction(d / "ledger.json", tx, universe=UNI, today=date(2026, 11, 8))


def run(env, bars, now=NOW, nifty=NIFTY):
    d, out = env
    rc = pm.main(["--dir", str(d), "--out", str(out)], now=now,
                 bars_loader=lambda s: bars.get(s), nifty_last_date=nifty)
    return rc, json.loads(out.read_text(encoding="utf-8"))


def test_empty_ledger_gives_zero_positions(env):
    rc, ui = run(env, {})
    assert rc == 0 and ui["positions"] == [] and ui["monitor"]["ok"] is True
    assert ui["scheduler"] == "none" and ui["version"] == 1
    assert (env[0] / "settings.json").exists()


@pytest.mark.parametrize("previous", [None, [], "invalid", 42])
def test_corrupt_ledger_with_non_object_previous_snapshot(env, previous):
    d, out = env
    (d / "ledger.json").write_text("{broken", encoding="utf-8")
    out.write_text(json.dumps(previous), encoding="utf-8")
    rc, ui = run(env, {})
    assert rc == 1
    assert ui["monitor"]["ok"] is False
    assert ui["positions"] == []


def test_missing_calendar_is_not_a_successful_check(env):
    add(env[0], buy("APLAPOLLO.NS", d="2026-10-01"))
    _, ui = run(env, {"APLAPOLLO.NS": make_bars(uptrend(last=140))}, nifty=lambda now: None)
    assert ui["monitor"]["ok"] is False
    assert ui["monitor"]["last_good_check"] is None


def test_acknowledgement_during_evaluation_survives_monitor_write(env):
    d, out = env
    add(d, buy("APLAPOLLO.NS", d="2026-10-01"))
    bars = make_bars(uptrend(last=80))
    run(env, {"APLAPOLLO.NS": bars})
    aid = load_alerts(d / "alerts.json")["alerts"][0]["id"]

    def loader(symbol):
        assert acknowledge(d / "alerts.json", aid)
        return bars

    assert pm.main(["--dir", str(d), "--out", str(out)], now=NOW,
                   bars_loader=loader, nifty_last_date=NIFTY) == 0
    assert load_alerts(d / "alerts.json")["acknowledgements"][0]["alert_id"] == aid
    assert json.loads(out.read_text(encoding="utf-8"))["alerts"][0]["acknowledged_at"]


def test_holding_absent_from_scanner_is_still_evaluated(env):
    add(env[0], dict(opening("BHARATGEAR.NS", 10, 100.0), strategy="momentum_edge"))
    rc, ui = run(env, {"BHARATGEAR.NS": make_bars(uptrend(last=80))})
    ev = ui["positions"][0]["evaluation"]
    assert rc == 0 and (ev["action"], ev["rule"]) == ("EXIT", "hard stop")
    assert ui["positions"][0]["name"] == "BG"


def test_opening_balance_strategy_other_is_review(env):
    add(env[0], opening("APLAPOLLO.NS", 10, 100.0))   # helper uses strategy "other"
    _, ui = run(env, {"APLAPOLLO.NS": make_bars(uptrend(last=80))})
    assert ui["positions"][0]["evaluation"]["action"] == "REVIEW"


def test_missing_file_is_data_unavailable_not_hold(env):
    add(env[0], buy("APLAPOLLO.NS", d="2026-10-01"))
    _, ui = run(env, {})
    assert ui["positions"][0]["evaluation"]["action"] == "DATA UNAVAILABLE"


def test_audit_log_appends_every_run(env):
    add(env[0], buy("APLAPOLLO.NS", d="2026-10-01"))
    bars = {"APLAPOLLO.NS": make_bars(uptrend(last=140))}
    run(env, bars)
    run(env, bars)
    lines = (env[0] / "evaluations.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2 and json.loads(lines[0])["symbol"] == "APLAPOLLO.NS"


def test_alert_dedupe_and_action_change(env):
    add(env[0], buy("APLAPOLLO.NS", d="2026-10-01"))
    exit_bars = {"APLAPOLLO.NS": make_bars(uptrend(last=80))}
    run(env, exit_bars)
    run(env, exit_bars)
    assert len(load_alerts(env[0] / "alerts.json")["alerts"]) == 1
    run(env, {"APLAPOLLO.NS": make_bars(uptrend(last=140))})      # HOLD: no alert
    assert len(load_alerts(env[0] / "alerts.json")["alerts"]) == 1
    _, ui = run(env, {"APLAPOLLO.NS": make_bars(uptrend(last=100))})  # EMA exit: new alert
    alerts = load_alerts(env[0] / "alerts.json")["alerts"]
    assert [a["rule"] for a in alerts] == ["hard stop", "EMA220 break"]
    assert len(ui["alerts"]) == 2


def test_acknowledgement_changes_alerts_only(env):
    add(env[0], buy("APLAPOLLO.NS", d="2026-10-01"))
    run(env, {"APLAPOLLO.NS": make_bars(uptrend(last=80))})
    before = (env[0] / "ledger.json").read_bytes()
    alert = load_alerts(env[0] / "alerts.json")["alerts"][0]
    assert acknowledge(env[0] / "alerts.json", alert["id"], NOW.replace(tzinfo=None))
    assert (env[0] / "ledger.json").read_bytes() == before
    assert positions(load_ledger(env[0] / "ledger.json"))["APLAPOLLO.NS"].open_qty == 10
    _, ui = run(env, {"APLAPOLLO.NS": make_bars(uptrend(last=80))})
    assert ui["alerts"][0]["acknowledged_at"] and len(ui["alerts"]) == 1


def test_corrupt_ledger_exits_1_with_error_and_leaves_file(env):
    d, out = env
    (d / "ledger.json").write_text("{not json", encoding="utf-8")
    rc, ui = run(env, {})
    assert rc == 1 and ui["monitor"]["ok"] is False and ui["monitor"]["errors"]
    assert (d / "ledger.json").read_text(encoding="utf-8") == "{not json"


def test_per_holding_exception_is_listed_and_exit_zero(env):
    add(env[0], buy("APLAPOLLO.NS", d="2026-10-01"))
    d, out = env

    def boom(sym):
        raise RuntimeError("bad csv")
    rc = pm.main(["--dir", str(d), "--out", str(out)], now=NOW, bars_loader=boom, nifty_last_date=NIFTY)
    ui = json.loads(out.read_text(encoding="utf-8"))
    assert rc == 0 and "bad csv" in ui["monitor"]["errors"][0]


def test_closed_positions_listed_not_evaluated(env):
    from tests.test_portfolio_ledger import sell
    add(env[0], buy("APLAPOLLO.NS", qty=5, d="2026-10-01"))
    add(env[0], sell("APLAPOLLO.NS", qty=5, price=120.0, d="2026-10-20"))
    _, ui = run(env, {})
    assert ui["positions"] == [] and ui["closed"][0]["symbol"] == "APLAPOLLO.NS"


def test_validate_only(env, capsys):
    d, _ = env
    add(d, buy("APLAPOLLO.NS", qty=5, d="2026-10-01"))
    cand = json.loads((d / "ledger.json").read_text(encoding="utf-8"))
    bad = dict(buy("APLAPOLLO.NS", qty=50, d="2026-10-05"), type="SELL", id="x", created_at="t")
    cand["transactions"].append(bad)
    p = d.parent / "cand.json"
    p.write_text(json.dumps(cand), encoding="utf-8")
    assert pm.main(["--validate-only", str(p)]) == 2
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] is False and out["errors"]
    cand["transactions"][-1] = dict(bad, quantity=2)
    p.write_text(json.dumps(cand), encoding="utf-8")
    assert pm.main(["--validate-only", str(p)]) == 0
    assert json.loads(capsys.readouterr().out)["ok"] is True


def test_exit_stale_exit_raises_one_alert(env):
    add(env[0], buy("APLAPOLLO.NS", d="2026-10-01"))
    bars = {"APLAPOLLO.NS": make_bars(uptrend(last=80))}
    run(env, bars)
    run(env, bars, nifty=date(2026, 11, 9))          # STALE (bar behind Nifty)
    run(env, bars)                                    # EXIT again, same rule
    alerts = load_alerts(env[0] / "alerts.json")["alerts"]
    assert [a["action"] for a in alerts] == ["EXIT", "STALE"]


def test_missing_nifty_lists_error_and_stales_holdings(env):
    add(env[0], buy("APLAPOLLO.NS", d="2026-10-01"))
    d, out = env
    rc = pm.main(["--dir", str(d), "--out", str(out)], now=NOW,
                 bars_loader=lambda s: make_bars(uptrend(last=80)), nifty_last_date=lambda n: None)
    ui = json.loads(out.read_text(encoding="utf-8"))
    assert rc == 0 and ui["positions"][0]["evaluation"]["action"] == "STALE"
    assert any("calendar" in e for e in ui["monitor"]["errors"])


def test_validate_only_malformed_inputs(env, capsys):
    d, _ = env
    p = d.parent / "c.json"
    for text in ("{not json", json.dumps({"transactions": [5]}),
                 json.dumps({"transactions": [{"type": "BUY", "price": "x"}]}), "[]"):
        p.write_text(text, encoding="utf-8")
        assert pm.main(["--validate-only", str(p)]) == 2
        out = json.loads(capsys.readouterr().out)
        assert out["ok"] is False and out["errors"]
    assert pm.main(["--validate-only", str(d.parent / "nope.json")]) == 2


def test_corrupt_ledger_keeps_last_good_positions_marked_stale(env):
    d, out = env
    add(d, buy("APLAPOLLO.NS", d="2026-10-01"))
    run(env, {"APLAPOLLO.NS": make_bars(uptrend(last=140))})
    (d / "ledger.json").write_text("{bad", encoding="utf-8")
    rc, ui = run(env, {})
    ev = ui["positions"][0]["evaluation"]
    assert rc == 1 and ui["monitor"]["ok"] is False
    assert "ledger file unreadable" in ui["monitor"]["errors"][0] and "ledger.json" in ui["monitor"]["errors"][0]
    assert ev["data_status"] == "STALE" and "Ledger unreadable; showing the last good check from" in ev["explanation"]
    rc2, ui2 = run(env, {})                            # still corrupt: last good time preserved
    assert ui2["monitor"]["last_good_check"] == ui["monitor"]["last_good_check"] is not None


def test_corrupt_alerts_file_is_named(env):
    d, _ = env
    (d / "alerts.json").write_text("nope", encoding="utf-8")
    rc, ui = run(env, {})
    assert rc == 1 and "alerts file unreadable" in ui["monitor"]["errors"][0]


def test_append_stores_through_python(env, capsys):
    d, _ = env
    p = d.parent / "tx.json"
    p.write_text(json.dumps(buy("APLAPOLLO.NS", qty=5, d="2026-10-01")), encoding="utf-8")
    assert pm.main(["--dir", str(d), "--append", str(p)]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] is True and out["transaction"]["id"] and out["transaction"]["created_at"]
    assert [t["id"] for t in load_ledger(d / "ledger.json")] == [out["transaction"]["id"]]


def test_append_rejects_without_writing(env, capsys):
    d, _ = env
    p = d.parent / "tx.json"
    p.write_text(json.dumps(dict(buy("APLAPOLLO.NS"), type="SELL")), encoding="utf-8")
    assert pm.main(["--dir", str(d), "--append", str(p)]) == 2
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] is False and out["errors"] and not (d / "ledger.json").exists()
    p.write_text("{not json", encoding="utf-8")
    assert pm.main(["--dir", str(d), "--append", str(p)]) == 2
    assert json.loads(capsys.readouterr().out)["ok"] is False


def test_append_never_overwrites_corrupt_ledger(env, capsys):
    d, _ = env
    (d / "ledger.json").write_text("{broken", encoding="utf-8")
    p = d.parent / "tx.json"
    p.write_text(json.dumps(buy("APLAPOLLO.NS", d="2026-10-01")), encoding="utf-8")
    assert pm.main(["--dir", str(d), "--append", str(p)]) == 1
    assert json.loads(capsys.readouterr().out)["ok"] is False
    assert (d / "ledger.json").read_text(encoding="utf-8") == "{broken"


def test_refresh_behind_fetches_only_holdings_behind_nifty(tmp_path, monkeypatch):
    from core import incremental
    for sym, last in (("OLD.NS", "2026-11-04"), ("NEW.NS", "2026-11-06")):
        (tmp_path / f"{sym}.csv").write_text(f"Date,Open,High,Low,Close,Volume\n{last},1,1,1,1,1\n",
                                             encoding="utf-8")
    monkeypatch.setattr(pm, "find_csv", lambda s: tmp_path / f"{s}.csv")
    calls = []
    monkeypatch.setattr(incremental, "refresh_tickers",
                        lambda syms, folder, today, fn, **k: calls.append((syms, today)) or
                        {s: "failed(empty)" for s in syms})
    problems = pm.refresh_behind(["OLD.NS", "NEW.NS"], NIFTY, NOW)
    assert calls == [(["OLD.NS"], date(2026, 11, 9))]
    assert problems == ["OLD.NS: price refresh failed(empty)"]


def test_refresh_behind_never_raises(tmp_path, monkeypatch):
    from core import incremental
    (tmp_path / "OLD.NS.csv").write_text("Date,Close\n2026-11-04,1\n", encoding="utf-8")
    monkeypatch.setattr(pm, "find_csv", lambda s: tmp_path / f"{s}.csv")

    def boom(*a, **k):
        raise ConnectionError("offline")
    monkeypatch.setattr(incremental, "refresh_tickers", boom)
    assert pm.refresh_behind(["OLD.NS"], NIFTY, NOW) == ["price refresh failed: ConnectionError: offline"]
    assert pm.refresh_behind(["OLD.NS"], None, NOW) == []


def test_ack_marks_alert_and_touches_only_alerts(env, capsys):
    d, _ = env
    add(d, buy("APLAPOLLO.NS", d="2026-10-01"))
    run(env, {"APLAPOLLO.NS": make_bars(uptrend(last=80))})
    capsys.readouterr()
    ledger_before = (d / "ledger.json").read_bytes()
    aid = load_alerts(d / "alerts.json")["alerts"][0]["id"]
    assert pm.main(["--dir", str(d), "--ack", aid]) == 0
    assert json.loads(capsys.readouterr().out)["ok"] is True
    assert load_alerts(d / "alerts.json")["acknowledgements"][0]["alert_id"] == aid
    assert (d / "ledger.json").read_bytes() == ledger_before
    assert pm.main(["--dir", str(d), "--ack", "nope"]) == 2
    assert json.loads(capsys.readouterr().out)["ok"] is False


def test_plan_settings_writer_validates_and_keeps_other_keys(env, capsys, monkeypatch):
    d, _ = env
    monkeypatch.setattr(pm, "known_strategy_ids", lambda: ["monthly_rotation", "momentum_edge"])
    (d / "settings.json").write_text('{"bands": {"hard_stop_pct": 12.0}}', encoding="utf-8")
    bad = d / "bad.json"
    bad.write_text(json.dumps({"total_money": 100, "shares": {"monthly_rotation": 50}}), encoding="utf-8")
    assert pm.main(["--dir", str(d), "--plan-settings", str(bad)]) == 2
    assert "add up to 100%" in capsys.readouterr().out
    good = d / "good.json"
    good.write_text(json.dumps({"total_money": 1000000, "shares": {"monthly_rotation": 70, "momentum_edge": 30}}),
                    encoding="utf-8")
    assert pm.main(["--dir", str(d), "--plan-settings", str(good)]) == 0
    saved = json.loads((d / "settings.json").read_text(encoding="utf-8"))
    assert saved["bands"] == {"hard_stop_pct": 12.0}
    assert saved["plan"]["total_money"] == 1000000 and saved["plan"]["shares"]["momentum_edge"] == 30
    assert saved["plan"]["risk_per_trade_pct"] == 1.0


def test_refresh_nifty_fetches_completed_bars_into_nse_bse(tmp_path, monkeypatch):
    from core import incremental
    monkeypatch.setattr(pm, "ROOT", tmp_path)
    calls = []
    monkeypatch.setattr(incremental, "refresh_tickers",
                        lambda syms, folder, today, fn, **k: calls.append((syms, folder, today)) or
                        {s: "gap_appended(1)" for s in syms})
    assert pm.refresh_nifty(NOW) == []
    assert calls == [(["^NSEI"], tmp_path / "data" / "nse_bse", date(2026, 11, 9))]


def test_refresh_nifty_never_raises_and_reports_failures(tmp_path, monkeypatch):
    from core import incremental
    monkeypatch.setattr(pm, "ROOT", tmp_path)
    monkeypatch.setattr(incremental, "refresh_tickers",
                        lambda syms, *a, **k: {s: "failed(empty)" for s in syms})
    assert pm.refresh_nifty(NOW) == ["^NSEI: price refresh failed(empty)"]

    def boom(*a, **k):
        raise ConnectionError("offline")
    monkeypatch.setattr(incremental, "refresh_tickers", boom)
    assert pm.refresh_nifty(NOW) == ["Nifty price refresh failed: ConnectionError: offline"]


def test_refresh_prices_refreshes_nifty_before_reading_its_date(env, monkeypatch):
    d, out = env
    add(d, buy("APLAPOLLO.NS", d="2026-10-01"))
    order = []
    monkeypatch.setattr(pm, "refresh_nifty", lambda now: order.append("refresh") or [])
    pm.run(d, d / "ledger.json", out, NOW, lambda s: None, lambda now: order.append("read") or NIFTY,
           refresher=lambda *a: [], refresh_prices=True)
    assert order == ["refresh", "read"]


def test_injected_loader_never_refreshes_nifty(env, monkeypatch):
    d, out = env
    add(d, buy("APLAPOLLO.NS", d="2026-10-01"))
    monkeypatch.setattr(pm, "refresh_nifty", lambda now: pytest.fail("network used"))
    pm.main(["--dir", str(d), "--out", str(out), "--refresh-prices"], now=NOW,
            bars_loader=lambda s: None, nifty_last_date=NIFTY)


def test_refresh_prices_skips_network_without_holdings(env, monkeypatch):
    d, out = env
    monkeypatch.setattr(pm, "refresh_nifty", lambda now: pytest.fail("network used"))
    rc = pm.main(["--dir", str(d), "--out", str(out), "--refresh-prices"], now=NOW,
                 bars_loader=lambda s: None, nifty_last_date=NIFTY)
    assert rc == 0


def test_plain_check_does_not_refresh_nifty(env, monkeypatch):
    d, out = env
    add(d, buy("APLAPOLLO.NS", d="2026-10-01"))
    monkeypatch.setattr(pm, "refresh_nifty", lambda now: pytest.fail("network used"))
    rc = pm.main(["--dir", str(d), "--out", str(out)], now=NOW,
                 bars_loader=lambda s: None, nifty_last_date=NIFTY)
    assert rc == 0


def test_holdings_yahoo_leaves_behind_are_filled_from_nse(tmp_path, monkeypatch):
    from core import incremental
    import nse_bhavcopy_fill
    folder = tmp_path / 'nse_bse'
    folder.mkdir()
    (folder / 'OLD.NS.csv').write_text('Date,Open,High,Low,Close,Volume\n2026-11-04,1,1,1,1,1\n', encoding='utf-8')
    monkeypatch.setattr(pm, 'find_csv', lambda s: folder / f'{s}.csv')
    monkeypatch.setattr(incremental, 'refresh_tickers', lambda syms, *a, **k: {s: 'skipped' for s in syms})
    calls = []
    monkeypatch.setattr(nse_bhavcopy_fill, 'fill_behind',
                        lambda f, day, files, **k: calls.append((f, day, k.get('symbols'))) or
                        {'filled': {}, 'adjusted': {}, 'mismatch': {}, 'too_old': [], 'error': 'NSE unreachable'})
    problems = pm.refresh_behind(['OLD.NS'], NIFTY, NOW)
    assert calls == [(folder, NIFTY, ['OLD.NS'])]
    assert problems == ['NSE price files: NSE unreachable']


def test_nse_still_tried_when_yahoo_fails(tmp_path, monkeypatch):
    from core import incremental
    import nse_bhavcopy_fill
    folder = tmp_path / 'nse_bse'
    folder.mkdir()
    (folder / 'OLD.NS.csv').write_text('Date,Open,High,Low,Close,Volume\n2026-11-04,1,1,1,1,1\n', encoding='utf-8')
    monkeypatch.setattr(pm, 'find_csv', lambda s: folder / f'{s}.csv')

    def boom(*a, **k):
        raise ConnectionError('offline')
    monkeypatch.setattr(incremental, 'refresh_tickers', boom)
    calls = []
    monkeypatch.setattr(nse_bhavcopy_fill, 'fill_behind', lambda *a, **k: calls.append(k.get('symbols')) or
                        {'filled': {'OLD.NS': 1}, 'adjusted': {}, 'mismatch': {}, 'too_old': [], 'error': None})
    problems = pm.refresh_behind(['OLD.NS'], NIFTY, NOW)
    assert calls == [['OLD.NS']] and problems == ['price refresh failed: ConnectionError: offline']


# ---------------------------------------------------------------- sell plan saved with a buy

SAFE = {"choice": "safe", "rule_key": "s8_t10", "label": "Stop -8%, sell at +10%", "stop_pct": 8.0,
        "target_pct": 10.0, "trail_pct": None, "max_days": None, "ema_exit": False,
        "past_success_rate": 0.38, "past_mean_return": -1.56}
RESEARCH = {"generated_at": "2026-12-01T15:07:51+05:30", "strategies": {"momentum_edge": {
    "safe_plan": {"rule_key": "s8_t10", "label": "Stop -8%, sell at +10%", "success_rate": 0.381,
                  "mean_return": -1.56, "worst_return": -12.44, "n": 97}}}}


def test_reached_sell_plan_turns_hold_into_exit_and_alerts(env):
    add(env[0], buy("APLAPOLLO.NS", price=100.0, d="2026-10-01", sell_plan=SAFE))
    _, ui = run(env, {"APLAPOLLO.NS": make_bars(uptrend())})   # Momentum rules alone say HOLD
    ev = ui["positions"][0]["evaluation"]
    assert (ev["action"], ev["rule"]) == ("EXIT", "sell plan: target")
    assert ev["levels"]["sell_plan"]["target_price"] == 110.0
    assert [a["rule"] for a in load_alerts(env[0] / "alerts.json")["alerts"]] == ["sell plan: target"]


def test_waiting_sell_plan_shows_its_levels_and_keeps_hold(env):
    add(env[0], buy("APLAPOLLO.NS", price=125.0, d="2026-10-01", sell_plan=SAFE))
    _, ui = run(env, {"APLAPOLLO.NS": make_bars(uptrend())})
    ev = ui["positions"][0]["evaluation"]
    assert ev["action"] == "HOLD"
    plan = ev["levels"]["sell_plan"]
    assert (plan["state"], plan["stop_price"], plan["target_price"], plan["label"]) == \
        ("waiting", 115.0, 137.5, "Stop -8%, sell at +10%")


def test_own_exit_choice_adds_nothing(env):
    add(env[0], buy("APLAPOLLO.NS", price=100.0, d="2026-10-01", sell_plan={"choice": "own"}))
    _, ui = run(env, {"APLAPOLLO.NS": make_bars(uptrend())})
    ev = ui["positions"][0]["evaluation"]
    assert ev["action"] == "HOLD" and "sell_plan" not in ev["levels"]


def test_append_freezes_the_chosen_plan_from_the_research(env, capsys, monkeypatch):
    d, _ = env
    research = d.parent / "sell_rules_research.json"
    research.write_text(json.dumps(RESEARCH), encoding="utf-8")
    monkeypatch.setattr(pm, "SELL_RESEARCH", research)
    p = d.parent / "tx.json"
    p.write_text(json.dumps(buy("APLAPOLLO.NS", d="2026-10-01", sell_plan="safe")), encoding="utf-8")
    assert pm.main(["--dir", str(d), "--append", str(p)]) == 0
    stored = json.loads(capsys.readouterr().out)["transaction"]["sell_plan"]
    assert (stored["choice"], stored["stop_pct"], stored["target_pct"]) == ("safe", 8.0, 10.0)
    assert stored["research_at"] == "2026-12-01T15:07:51+05:30"


def test_append_rejects_a_plan_the_research_does_not_have(env, capsys, monkeypatch):
    d, _ = env
    monkeypatch.setattr(pm, "SELL_RESEARCH", d.parent / "missing.json")
    p = d.parent / "tx.json"
    p.write_text(json.dumps(buy("APLAPOLLO.NS", d="2026-10-01", sell_plan="risk")), encoding="utf-8")
    assert pm.main(["--dir", str(d), "--append", str(p)]) == 2
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] is False and "sell-plan research" in out["errors"][0]
    assert not (d / "ledger.json").exists()


def _year_of_closes(last="2026-09-30", top=130.0):
    idx = pd.bdate_range(end=last, periods=260)
    close = pd.Series(100.0, index=idx)
    close.iloc[-30] = top                                     # the 52-week high
    return pd.DataFrame({"Open": close, "High": close, "Low": close, "Close": close, "Volume": 1e6})


def test_append_freezes_the_safe_play_with_the_52_week_high_before_the_buy(env, capsys):
    d, _ = env
    p = d.parent / "tx.json"
    p.write_text(json.dumps(buy("APLAPOLLO.NS", price=127.0, d="2026-10-01", sell_plan="safe_play")), encoding="utf-8")
    assert pm.main(["--dir", str(d), "--append", str(p)], bars_loader=lambda s: _year_of_closes()) == 0
    stored = json.loads(capsys.readouterr().out)["transaction"]["sell_plan"]
    assert (stored["choice"], stored["stop_pct"], stored["breakout_level"]) == ("safe_play", 6.0, 130.0)
    assert (stored["entry_price"], stored["buy_date"]) == (127.0, "2026-10-01")


def test_append_rejects_a_safe_play_without_a_year_of_prices(env, capsys):
    d, _ = env
    p = d.parent / "tx.json"
    p.write_text(json.dumps(buy("APLAPOLLO.NS", d="2026-10-01", sell_plan="safe_play")), encoding="utf-8")
    assert pm.main(["--dir", str(d), "--append", str(p)], bars_loader=lambda s: None) == 2
    assert "52-week high" in json.loads(capsys.readouterr().out)["errors"][0]
    assert not (d / "ledger.json").exists()


def test_safe_play_level_needs_an_iso_buy_date_and_reports_unreadable_prices(capsys):
    tx = {"sell_plan": "safe_play", "symbol": "A.NS", "trade_date": "01/10/2026"}
    assert pm._safe_play_level(tx, lambda s: _year_of_closes()) is None

    def broken(symbol):
        raise OSError("disk")
    assert pm._safe_play_level({**tx, "trade_date": "2026-10-01"}, broken) is None
    assert "A.NS" in capsys.readouterr().err
