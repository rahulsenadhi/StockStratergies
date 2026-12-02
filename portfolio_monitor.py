"""Evaluate every open holding against the Momentum Edge exit rules.

Runs whenever data is updated (last step of every update path) or on demand.  Holdings
are evaluated even when they no longer pass the entry scanner.  Outputs:
  portfolio/evaluations.jsonl  - append-only audit history, one line per holding per run
  portfolio/alerts.json        - alerts raised on action changes (deduped) + acknowledgements
  ui_portfolio.json            - what the Next.js /portfolio page reads

Exit code: 0 normally (per-holding problems are listed in monitor.errors), 1 when the
ledger/settings/alerts file is corrupt, 2 for --validate-only/--append/--ack when the request is rejected.
  python portfolio_monitor.py [--dir D] [--ledger F] [--out F] [--validate-only CANDIDATE]
                              [--append TX.json] [--ack ALERT_ID] [--refresh-prices]
--refresh-prices first fetches Nifty's latest completed bar, so holdings behind it are refreshed too.
--append and --ack are the only writers of ledger.json / acknowledgements (the web app calls them).
"""
from __future__ import annotations

import argparse
import dataclasses
import json
import sys
from datetime import date, datetime
from pathlib import Path

from core.exit_monitor import IST, Evaluation, _as_ist, _trim_bars, completed_cutoff, evaluate_holding
from core.portfolio import (DEFAULT_SETTINGS, LedgerCorrupt, LedgerValidationError,
                            _atomic_write, append_transaction, estimated_exit_costs, known_strategy_ids, load_ledger,
                            load_settings, positions, universe_index, validate_plan_settings, validate_transaction)
from core.portfolio_alerts import (AlertsLockTimeout, acknowledge, load_alerts,
                                   update_saved_alerts, with_ack_status)
from core.sell_plan import SAFE_PLAY, apply_plan, breakout_level, check_plan, freeze_plan, with_entry

ROOT = Path(__file__).resolve().parent
PORTFOLIO_DIR = ROOT / "portfolio"
UI_OUT = ROOT / "ui_portfolio.json"
SELL_RESEARCH = ROOT / "sell_rules_research.json"   # research_sell_rules.py; a BUY's sell plan is copied from it
DATA_FOLDERS = ("data/nse_bse", "momentum_edge_data", "data")   # same order as the scanner
NIFTY_FILE = "^NSEI.csv"
UI_VERSION = 1


def _stub_streamlit() -> None:
    from precompute_momentum_signals import _install_streamlit_stub
    _install_streamlit_stub()


_md = None


def _dashboard():
    """master_dashboard with a Streamlit stub (same trick as precompute_momentum_signals)."""
    global _md
    if _md is None:
        import importlib.util
        _stub_streamlit()
        spec = importlib.util.spec_from_file_location("master_dashboard", str(ROOT / "master_dashboard.py"))
        _md = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(_md)
    return _md


def find_csv(symbol: str) -> Path | None:
    for folder in DATA_FOLDERS:
        p = ROOT / folder / f"{symbol}.csv"
        if p.exists():
            return p
    return None


def load_bars(symbol: str):
    """Bars + ema220 from the dashboard's own indicator code (no filters), or None."""
    p = find_csv(symbol)
    return None if p is None else _dashboard()._compute_full_indicators(str(p))


def refresh_behind(symbols, nifty, now: datetime) -> list[str]:
    """Re-fetch holdings whose saved bars end before Nifty's last session.

    The bulk downloader marks a symbol fresh for a day even when Yahoo returned no new
    bars, so a holding can stay behind until tomorrow; this closes that gap.  Only
    completed bars are fetched.  Returns per-symbol problems (never raises).
    """
    if nifty is None:
        return []
    from core import incremental
    behind: dict[Path, list[str]] = {}
    for sym in symbols:
        p = find_csv(sym)
        last = incremental.last_stored_date(p) if p else None
        if p is not None and last is not None and last < nifty:
            behind.setdefault(p.parent, []).append(sym)
    problems = []
    for folder, syms in behind.items():
        try:
            status = incremental.refresh_tickers(syms, folder, completed_cutoff(now),
                                                 incremental.yf_fetch, max_workers=4)
        except Exception as exc:  # network trouble must not stop the check; NSE may still have the days
            return problems + [f"price refresh failed: {type(exc).__name__}: {exc}"] + _fill_from_nse(symbols, nifty)
        problems += [f"{s}: price refresh {st}" for s, st in status.items() if st.startswith("failed")]
    return problems + _fill_from_nse(symbols, nifty)


def _fill_from_nse(symbols, nifty) -> list[str]:
    """Holdings Yahoo still leaves behind get the missing days from NSE's daily price files."""
    late = {}
    for sym in symbols:
        p = find_csv(sym)
        last = incremental_last(p) if p else None
        if p is not None and p.parent.name == "nse_bse" and sym.endswith(".NS") and last is not None and last < nifty:
            late.setdefault(p.parent, []).append(sym)
    problems = []
    for folder, syms in late.items():
        try:
            import nse_bhavcopy_fill as nbf
            from core.bhavcopy import DayFiles
            r = nbf.fill_behind(folder, nifty, DayFiles(nbf.CACHE, nbf.http_fetch), symbols=syms)
        except Exception as exc:  # NSE trouble must not stop the check
            problems.append(f"NSE price files: {type(exc).__name__}: {exc}")
            continue
        if r.get("error"):
            problems.append(f"NSE price files: {r['error']}")
    return problems


def incremental_last(path):
    from core import incremental
    return incremental.last_stored_date(path)


def refresh_nifty(now: datetime) -> list[str]:
    """Fetch Nifty's completed bars into data/nse_bse so refresh_behind sees today's session.

    Without this, a check only catches holdings up with the saved Nifty file, which moves
    only when a full Momentum update runs.  Returns problems (never raises).
    """
    from core import incremental
    try:
        status = incremental.refresh_tickers([NIFTY_FILE[:-4]], ROOT / "data" / "nse_bse",
                                             completed_cutoff(now), incremental.yf_fetch, max_workers=1)
    except Exception as exc:  # network trouble must not stop the check
        return [f"Nifty price refresh failed: {type(exc).__name__}: {exc}"]
    return [f"{s}: price refresh {st}" for s, st in status.items() if st.startswith("failed")]


def nifty_session_date(now: datetime):
    """Last completed session = last date in ^NSEI.csv (bar dated today only after 15:45 IST)."""
    import pandas as pd
    p = ROOT / "data" / "nse_bse" / NIFTY_FILE
    if not p.exists():
        return None
    try:
        idx = pd.to_datetime(pd.read_csv(p, usecols=[0]).iloc[:, 0], errors="coerce").dropna()
    except (OSError, ValueError):
        return None
    cutoff = completed_cutoff(now)
    done = [d.date() for d in idx if d.date() <= cutoff]
    return max(done) if done else None


def ensure_settings(path: Path) -> dict:
    if not path.exists():
        _atomic_write(path, DEFAULT_SETTINGS)
    return load_settings(path)


def _strategies(ledger: list[dict]) -> dict[str, str]:
    """The one strategy of all active BUYs of a symbol; momentum_edge when they are mixed."""
    voided = {t.get("voids") for t in ledger if t.get("type") == "VOID"}
    seen: dict[str, set] = {}
    for t in ledger:
        if t.get("type") == "BUY" and t.get("id") not in voided:
            seen.setdefault(t["symbol"], set()).add(t.get("strategy", "momentum_edge"))
    return {s: (next(iter(v)) if len(v) == 1 else "momentum_edge") for s, v in seen.items()}


def _sell_plans(ledger: list[dict]) -> dict[str, dict]:
    """Sell plan of each symbol: the one saved with its latest active BUY that has a plan."""
    voided = {t.get("voids") for t in ledger if t.get("type") == "VOID"}
    plans: dict[str, dict] = {}
    for t in ledger:
        if t.get("type") == "BUY" and t.get("id") not in voided and isinstance(t.get("sell_plan"), dict):
            plans[t["symbol"]] = t["sell_plan"]
    return {s: p for s, p in plans.items() if p.get("choice") != "own"}


def _with_plan(ev: Evaluation, pos, bars, plan: dict | None, now) -> Evaluation:
    if not plan:
        return ev
    done = None
    if bars is not None and len(bars):
        done, _ = _trim_bars(bars, now)
    buy_date = pos.first_buy_date if pos.date_known else None
    open_fill = pos.extra.get("strategy") != "monthly_rotation"   # Monthly buys at the close
    return apply_plan(ev, check_plan(plan, pos.avg_price, buy_date, done, include_buy_day=open_fill), plan)


def _unrealised(pos, ev: Evaluation) -> dict:
    if ev.last_close is None or not pos.open_qty:
        return {"unrealised_pnl": None, "unrealised_pnl_pct": None, "unrealised_pnl_net": None}
    cost = pos.avg_price * pos.open_qty
    gross = ev.last_close * pos.open_qty - cost
    net = None if pos.allocated_charges is None else round(gross - pos.allocated_charges, 2)
    return {"unrealised_pnl": round(gross, 2),
            "unrealised_pnl_pct": round(gross / cost * 100, 2) if cost else None,
            "unrealised_pnl_net": net}


def _position_row(pos, ev: Evaluation, universe: dict, settings: dict) -> dict:
    row = pos.to_dict()
    row["name"] = universe.get(pos.symbol, {}).get("name")
    row["evaluation"] = ev.to_dict()
    row.update(_unrealised(pos, ev))
    row["estimated_exit_costs"] = None
    if ev.last_close is not None:
        try:
            row["estimated_exit_costs"] = estimated_exit_costs(
                pos.symbol, pos.exchange, pos.open_qty, ev.last_close, settings)
        except (KeyError, ValueError):
            pass
    return row


def _evaluate_all(open_pos: dict, strategies: dict, nifty, now, settings, loader, plans: dict | None = None):
    evals: list[Evaluation] = []
    errors: list[str] = []
    for sym, pos in open_pos.items():
        pos = dataclasses.replace(pos, extra={**pos.extra, "strategy": strategies.get(sym, "momentum_edge")})
        try:
            bars = loader(sym)
            ev = _with_plan(evaluate_holding(pos, bars, nifty, now, settings), pos, bars, (plans or {}).get(sym), now)
        except Exception as exc:  # one bad holding must not stop the rest
            errors.append(f"{sym}: {type(exc).__name__}: {exc}")
            ev = Evaluation(symbol=sym, action="DATA UNAVAILABLE", rule=None,
                            explanation=f"Evaluation failed: {exc}", data_status="DATA UNAVAILABLE",
                            evaluated_at=_as_ist(now).isoformat(timespec="seconds"))
        evals.append((pos, ev))
    return evals, errors


def _append_jsonl(path: Path, rows: list[dict]) -> None:
    if not rows:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")


def _settings_summary(settings: dict) -> dict:
    c = settings["charges"]
    return {"charges_as_of": c.get("as_of"), "charges_note": c.get("note"),
            "bands": settings["bands"],
            "experimental_reduce": bool(settings.get("monitor", {}).get("experimental_reduce"))}


def _doc(now: datetime, ok: bool, errors: list[str], rows=(), closed=(), alerts=(),
         settings=None, last_good: str | None = None) -> dict:
    stamp = _as_ist(now).isoformat(timespec="seconds")
    return {"version": UI_VERSION, "generated_at": stamp,
            "monitor": {"last_run": stamp, "ok": ok, "errors": errors,
                        "last_good_check": stamp if ok else last_good},
            "positions": list(rows), "closed": list(closed), "alerts": list(alerts),
            "settings_summary": _settings_summary(settings or DEFAULT_SETTINGS),
            "scheduler": "none"}


def run(pdir: Path, ledger_path: Path, out: Path, now: datetime, loader, nifty,
        refresher=None, refresh_prices: bool = False) -> int:
    loaded = {}
    for kind, loader_fn, path in (("settings", ensure_settings, pdir / "settings.json"),
                                  ("ledger", load_ledger, ledger_path),
                                  ("alerts", load_alerts, pdir / "alerts.json")):
        try:
            loaded[kind] = loader_fn(path)
        except LedgerCorrupt as exc:
            _write_unreadable(out, now, f"{kind} file unreadable: {exc}")
            print(f"portfolio_monitor: {kind} file unreadable: {exc}", file=sys.stderr)
            return 1
    settings, ledger, alert_doc = loaded["settings"], loaded["ledger"], loaded["alerts"]
    allpos = positions(ledger)
    open_pos = {s: p for s, p in allpos.items() if p.open_qty > 0}
    universe = universe_index()
    if refresh_prices and open_pos and refresher is not None:  # before reading Nifty's date, so holdings behind it refresh too
        for problem in refresh_nifty(now):
            print(f"portfolio_monitor: {problem}", file=sys.stderr)
    nifty = nifty(now) if callable(nifty) else nifty
    if nifty is None and open_pos:
        errors_pre = ["Market calendar unavailable: data/nse_bse/^NSEI.csv missing or unreadable"]
    else:
        errors_pre = []
    if refresher is not None and open_pos:
        for problem in refresher(list(open_pos), nifty, now):
            print(f"portfolio_monitor: {problem}", file=sys.stderr)
    pairs, errors = _evaluate_all(open_pos, _strategies(ledger), nifty, now, settings, loader, _sell_plans(ledger))
    errors = errors_pre + errors
    evals = [ev.to_dict() for _, ev in pairs]
    _append_jsonl(pdir / "evaluations.jsonl", evals)
    try:
        alert_doc = update_saved_alerts(pdir / "alerts.json", evals, set(open_pos), now)
    except (LedgerCorrupt, AlertsLockTimeout) as exc:
        _write_unreadable(out, now, f"alerts update failed: {exc}")
        print(f"portfolio_monitor: alerts update failed: {exc}", file=sys.stderr)
        return 1
    rows = [_position_row(p, ev, universe, settings) for p, ev in pairs]
    closed = [dict(p.to_dict(), name=universe.get(s, {}).get("name"))
              for s, p in allpos.items() if p.closed]
    last_good = None
    if errors:
        try:
            previous = json.loads(out.read_text(encoding="utf-8"))
            if isinstance(previous, dict) and isinstance(previous.get("monitor"), dict):
                last_good = previous["monitor"].get("last_good_check")
        except (OSError, ValueError):
            pass
    _atomic_write(out, _doc(now, not errors, errors, rows, closed, with_ack_status(alert_doc),
                           settings, last_good=last_good))
    print(f"portfolio_monitor: {len(rows)} open, {len(closed)} closed, {len(errors)} errors")
    return 0


def _write_unreadable(out: Path, now: datetime, message: str) -> None:
    """Keep the last good positions (marked STALE) instead of blanking the page."""
    prev = {}
    try:
        prev = json.loads(out.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    if not isinstance(prev, dict):
        prev = {}
    old_mon = prev.get("monitor") if isinstance(prev.get("monitor"), dict) else {}
    last_good = old_mon.get("last_good_check") or (old_mon.get("last_run") if old_mon.get("ok") else None)
    rows = []
    for row in prev.get("positions") or []:
        ev = dict(row.get("evaluation") or {})
        ev.update(action="STALE", rule=None, data_status="STALE",
                  explanation=f"Ledger unreadable; showing the last good check from {last_good or 'an unknown time'}")
        rows.append(dict(row, evaluation=ev))
    doc = _doc(now, False, [message], rows, prev.get("closed") or [], prev.get("alerts") or [],
               last_good=last_good)
    _atomic_write(out, doc)


def validate_only(candidate: Path) -> int:
    """Validate the LAST transaction of a candidate ledger against the others."""
    try:
        txs = json.loads(candidate.read_text(encoding="utf-8")).get("transactions")
        if not isinstance(txs, list) or not txs:
            raise ValueError("candidate ledger has no transactions")
        last = {k: v for k, v in txs[-1].items() if k not in ("id", "created_at")}
        errors = validate_transaction(last, txs[:-1], universe_index())
    except Exception as exc:  # malformed input must give ok:false, never a traceback
        errors = [f"cannot validate candidate ledger: {type(exc).__name__}: {exc}"]
    print(json.dumps({"ok": not errors, "errors": errors}))
    return 0 if not errors else 2


def _emit(payload: dict, rc: int) -> int:
    print(json.dumps(payload))
    return rc


def _read_research() -> dict | None:
    try:
        return json.loads(SELL_RESEARCH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _safe_play_level(tx: dict, bars_loader) -> float | None:
    """52-week high before the buy day, for the Safe play exit (None when not that plan or unknown)."""
    if tx.get("sell_plan") != SAFE_PLAY or not tx.get("trade_date"):
        return None
    try:
        day = date.fromisoformat(str(tx["trade_date"])).isoformat()
    except ValueError:
        return None                         # the ledger check rejects the date with its own message
    try:
        return breakout_level(bars_loader(tx.get("symbol", "")), day)
    except Exception as exc:                # a bad price file only means the level is unknown
        print(f"safe play: prices for {tx.get('symbol')} not read ({exc})", file=sys.stderr)
        return None


def append_only(ledger_path: Path, tx_file: Path, bars_loader=None) -> int:
    """Validate and append one transaction (Python is the only ledger writer)."""
    try:
        tx = json.loads(tx_file.read_text(encoding="utf-8"))
        if not isinstance(tx, dict):
            raise ValueError("transaction must be a JSON object")
        if isinstance(tx.get("sell_plan"), str):
            try:
                frozen = freeze_plan(tx["sell_plan"], tx.get("strategy", "other"), _read_research(),
                                     breakout_level=_safe_play_level(tx, bars_loader or load_bars))
                tx["sell_plan"] = with_entry(frozen, tx.get("price") or 0.0, tx.get("trade_date"))
            except ValueError as exc:
                return _emit({"ok": False, "errors": [str(exc)]}, 2)
        stored = append_transaction(ledger_path, tx, universe_index())
    except LedgerValidationError as exc:
        return _emit({"ok": False, "errors": exc.errors}, 2)
    except LedgerCorrupt as exc:
        return _emit({"ok": False, "errors": [f"ledger unreadable, nothing written: {exc}"]}, 1)
    except Exception as exc:  # malformed input must give ok:false, never a traceback
        return _emit({"ok": False, "errors": [f"cannot append: {type(exc).__name__}: {exc}"]}, 2)
    return _emit({"ok": True, "transaction": stored}, 0)


def plan_settings_only(settings_path: Path, plan_file: Path) -> int:
    """Validate and save the Today's plan settings block; other settings keys are kept."""
    try:
        plan = json.loads(plan_file.read_text(encoding="utf-8"))
        if not isinstance(plan, dict):
            raise ValueError("plan settings must be a JSON object")
    except (OSError, ValueError) as exc:
        return _emit({"ok": False, "errors": [f"cannot read plan settings: {exc}"]}, 2)
    errors = validate_plan_settings(plan, known_strategy_ids())
    if errors:
        return _emit({"ok": False, "errors": errors}, 2)
    try:
        raw = json.loads(settings_path.read_text(encoding="utf-8")) if settings_path.exists() else {}
    except (OSError, ValueError) as exc:
        return _emit({"ok": False, "errors": [f"settings file unreadable, nothing written: {exc}"]}, 1)
    raw = raw if isinstance(raw, dict) else {}
    merged = dict(DEFAULT_SETTINGS["plan"])
    merged.update({k: v for k, v in plan.items() if k in merged})
    _atomic_write(settings_path, {**raw, "plan": merged})
    return _emit({"ok": True}, 0)


def ack_only(alerts_path: Path, alert_id: str) -> int:
    """Acknowledge an alert; never touches the ledger."""
    try:
        found = acknowledge(alerts_path, alert_id)
    except (LedgerCorrupt, AlertsLockTimeout) as exc:
        return _emit({"ok": False, "errors": [f"alerts acknowledgement failed: {exc}"]}, 1)
    if not found:
        return _emit({"ok": False, "errors": ["unknown alert id"]}, 2)
    return _emit({"ok": True}, 0)


def main(argv: list[str] | None = None, *, now: datetime | None = None,
         bars_loader=None, nifty_last_date=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--dir", type=Path, default=PORTFOLIO_DIR, help="portfolio data folder")
    ap.add_argument("--ledger", type=Path, help="ledger file (default: <dir>/ledger.json)")
    ap.add_argument("--out", type=Path, default=UI_OUT, help="ui_portfolio.json path")
    ap.add_argument("--validate-only", type=Path, metavar="CANDIDATE_LEDGER")
    ap.add_argument("--append", type=Path, metavar="TX_JSON", help="validate and append one transaction")
    ap.add_argument("--ack", metavar="ALERT_ID", help="acknowledge an alert (not a sale)")
    ap.add_argument("--plan-settings", type=Path, metavar="PLAN_JSON", help="validate and save Today's plan settings")
    ap.add_argument("--refresh-prices", action="store_true",
                    help="fetch Nifty's latest completed bar first, so holdings behind it are refreshed")
    args = ap.parse_args(argv)
    if args.plan_settings:
        return plan_settings_only(args.dir / "settings.json", args.plan_settings)
    if args.append:
        return append_only(args.ledger or args.dir / "ledger.json", args.append, bars_loader)
    if args.ack:
        return ack_only(args.dir / "alerts.json", args.ack)
    if args.validate_only:
        return validate_only(args.validate_only)
    return run(args.dir, args.ledger or args.dir / "ledger.json", args.out,
               now or datetime.now(IST), bars_loader or load_bars,
               nifty_last_date if nifty_last_date is not None else nifty_session_date,
               refresher=refresh_behind if bars_loader is None else None,
               refresh_prices=args.refresh_prices)


if __name__ == "__main__":
    sys.exit(main())
