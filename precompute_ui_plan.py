"""Build Today's plan (ui_plan.json) from every strategy's saved picks, the holdings and the money settings.

Reads only saved files (no downloads): strategies_index.json, live_rankings.csv (Monthly top 5),
ui_momentum.json (BUY NOW signals), ui_ipo.json (Live Breakout signals), pead_data/live_signals.csv,
ui_portfolio.json (holdings and their sell signals), data/nse_bse/^NSEI.csv (market calendar) and
portfolio/settings.json (plan block).  A missing or broken file means that strategy has no picks
today; the plan is still written.  Money rules live in core/plan.py.

  python precompute_ui_plan.py
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd

from core import plan as P
from core.exit_monitor import IST, completed_cutoff
from core.incremental import trading_days_between
from core.portfolio import _atomic_write, load_settings

ROOT = Path(__file__).resolve().parent
OUT_NAME = "ui_plan.json"
VERSION = 1
TOO_FEW_TRADES = 30
MONTHLY_TOP_N = 5
PLAIN_NAMES = {"monthly_rotation": "Monthly rotation", "momentum_edge": "Momentum", "ipo_edge": "IPO", "pead": "PEAD"}


def _read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _num(v) -> float | None:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if x == x else None


def _ns(symbol: str) -> str:
    s = str(symbol)
    return s if "." in s else f"{s}.NS"


# ---------------------------------------------------------------- feeds

def _monthly(root: Path) -> list[P.Candidate]:
    df = pd.read_csv(root / "live_rankings.csv").sort_values("Rank").head(MONTHLY_TOP_N)
    return [P.Candidate(_ns(r.Ticker), "monthly_rotation", float(r.Current_Price), float(r.RS_Score), None)
            for r in df.itertuples() if _num(r.Current_Price)]


def _momentum(root: Path) -> list[P.Candidate]:
    """BUY NOW breakouts, then Safe play early buys (core.edge_filters.safe_play_ok, marked by the scanner)."""
    sigs = _read_json(root / "ui_momentum.json").get("signals") or []
    out = []
    for s in sigs:
        if not _num(s.get("close")):
            continue
        breakout = s.get("action") == "BUY NOW"
        safe = not breakout and s.get("safe_play") is True and _num(s.get("high52"))
        if breakout or safe:
            out.append(P.Candidate(_ns(s["symbol"]), "momentum_edge", float(s["close"]), float(s.get("score") or 0),
                                   _num(s.get("stop_pct")), None, _num(s.get("high52")) if safe else None))
    return out


def _ipo(root: Path) -> list[P.Candidate]:
    sigs = _read_json(root / "ui_ipo.json").get("signals") or []
    return [P.Candidate(_ns(s["symbol"]), "ipo_edge", float(s["close"]), float(s.get("score") or 0), None)
            for s in sigs if s.get("signal") == "Live Breakout" and _num(s.get("close"))]


def _last_close(root: Path, symbol: str, session) -> float | None:
    """Saved close on the session day (None when the file or that day is missing)."""
    try:
        df = pd.read_csv(root / "data" / "nse_bse" / f"{symbol}.csv", usecols=["Date", "Close"])
    except (OSError, ValueError):
        return None
    df = df[pd.to_datetime(df["Date"], errors="coerce").dt.date == session].dropna(subset=["Close"])
    return _num(df["Close"].iloc[-1]) if len(df) else None     # an older close would size the buy wrongly


def _last_weekday(d):
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    return d


def _pead(root: Path, session=None, cutoff=None) -> tuple[list[P.Candidate], list[str]]:
    """PEAD buys at the next open, as in pead_backtest: results dated on or after the last market day.

    The last market day is the later of the last price day and the last weekday up to `cutoff`, so a
    result whose next open already happened (prices not yet updated) counts as passed.

    Returns (candidates, symbols whose buy day has passed). A candidate is bought only if the open is
    at or above the close before the result (min_open = price_at_result).
    """
    path = root / "pead_data" / "live_signals.csv"
    if not path.read_text(encoding="utf-8").strip() or session is None:
        return [], []                               # an empty file means no picks today
    df = pd.read_csv(path)
    if not {"ticker", "result_date", "price_at_result"} <= set(df.columns):
        return [], []
    last_day = max(session, _last_weekday(cutoff)) if cutoff else session
    cands, passed = [], []
    for _, r in df.iterrows():
        symbol, min_open = _ns(r["ticker"]), _num(r["price_at_result"])
        day = pd.to_datetime(r["result_date"], errors="coerce")
        if min_open is None or pd.isna(day):
            continue
        if day.date() < last_day:
            passed.append(symbol)
            continue
        price = _last_close(root, symbol, session) or min_open
        cands.append(P.Candidate(symbol, "pead", price, _num(r.get("sue")) or 0.0, None, min_open))
    return cands, passed


FEEDS = {"monthly_rotation": (_monthly, "live_rankings.csv"), "momentum_edge": (_momentum, "ui_momentum.json"),
         "ipo_edge": (_ipo, "ui_ipo.json"), "pead": (_pead, "pead_data/live_signals.csv")}
PEAD_PASSED = "Buy day passed"
# Saved page file whose generated_at tells when a strategy's picks were last rebuilt.
FEED_DATED_BY = {"monthly_rotation": "ui_monthly.json", "momentum_edge": "ui_momentum.json", "ipo_edge": "ui_ipo.json"}
STATE_NAME = "ui_plan_state.json"
LATE_ROTATION_DAYS = 4


def _feed_date(root: Path, sid: str):
    """Date the strategy's picks were rebuilt (IST), or None when unknown."""
    name = FEED_DATED_BY.get(sid)
    try:
        stamp = _read_json(root / name).get("generated_at") if name else None
        return datetime.fromisoformat(stamp).astimezone(IST).date() if stamp else None
    except (OSError, ValueError, TypeError, AttributeError):
        return None


def _last_rotation(sessions: list):
    for i in range(len(sessions), 0, -1):
        if P.rotation_due(sessions[:i]):
            return sessions[i - 1]
    return None


def _rotation_candidates(root: Path, sessions: list, current: list[P.Candidate], monthly_held: set[str],
                         fresh: bool) -> tuple[list[P.Candidate], bool]:
    """Month-end picks frozen on the rotation day (or up to a few days late) and kept until bought."""
    last = _last_rotation(sessions)
    path = root / STATE_NAME
    try:
        state = _read_json(path)
    except (OSError, ValueError):
        state = {}
    if (last and fresh and current and state.get("date") != last.isoformat()
            and (sessions[-1] - last).days <= LATE_ROTATION_DAYS):
        state = {"date": last.isoformat(), "picks": [[c.symbol, c.price] for c in current]}
        _atomic_write(path, state)
    if not last or state.get("date") != last.isoformat():
        return current, False
    prices = {c.symbol: c.price for c in current}
    frozen = [P.Candidate(sym, "monthly_rotation", float(prices.get(sym, price)), float(len(state["picks"]) - i), None)
              for i, (sym, price) in enumerate(state["picks"])]
    pending = {c.symbol for c in frozen} != monthly_held
    return (frozen, True) if pending else (current, False)


# ---------------------------------------------------------------- inputs

def _years_of_data(root: Path, s: dict) -> int | None:
    """Years spanned by the strategy's trades (entry dates), else by its account file."""
    for key, cols in (("trades_csv", ("Entry_Date", "Date", "entry_date")), ("equity_csv", None)):
        try:
            df = pd.read_csv(root / s[key])
            col = next((c for c in cols if c in df.columns), None) if cols else df.columns[0]
            if col is None:
                continue
            dates = pd.to_datetime(df[col], errors="coerce").dropna()
            if len(dates):
                return max(1, round((dates.max() - dates.min()).days / 365.25))
        except (KeyError, OSError, ValueError, TypeError):
            continue
    return None


def _past_text(root: Path, s: dict) -> str:
    k = s.get("kpis_inline") or {}
    trades = k.get("num_trades")
    if trades is not None and trades < TOO_FEW_TRADES:
        return f"Too few trades to judge ({trades})"
    parts = []
    if _num(k.get("cagr")) is not None:
        parts.append(f"about {round(k['cagr'] * 100):.0f}% a year")
    if _num(k.get("max_dd")) is not None:
        parts.append(f"worst fall {round(k['max_dd'] * 100):.0f}%")
    years = _years_of_data(root, s)
    if years is not None:
        parts.append(f"{years} year{'s' if years != 1 else ''} of data")
    return ", ".join(parts) if parts else "No past results saved yet"


def _strategies(root: Path) -> list[dict]:
    try:
        index = _read_json(root / "strategies_index.json").get("strategies", [])
    except (OSError, ValueError):
        index = []
    out = []
    for s in index:
        if not isinstance(s, dict) or not s.get("id"):
            continue
        sid = str(s["id"])
        feed = FEEDS.get(sid)
        out.append({"id": sid, "name": PLAIN_NAMES.get(sid, s.get("name", sid)), "past": _past_text(root, s),
                    "has_feed": bool(feed and (root / feed[1]).exists())})
    return out


def _holdings(root: Path) -> list[P.Holding]:
    try:
        rows = _read_json(root / "ui_portfolio.json").get("positions") or []
    except (OSError, ValueError):
        return []
    out = []
    for r in rows:
        ev = r.get("evaluation") or {}
        qty = int(r.get("open_qty") or 0)
        price = _num(ev.get("last_close")) or _num(r.get("avg_price"))
        if qty <= 0 or price is None:
            continue
        out.append(P.Holding(r["symbol"], ev.get("strategy") or "momentum_edge", qty, round(qty * price, 2), price,
                             ev.get("action") or "HOLD", ev.get("rule"), ev.get("levels") or {},
                             _num(r.get("unrealised_pnl_pct")), ev.get("explanation")))
    return out


def _sessions(root: Path, now: datetime) -> list:
    try:
        idx = pd.to_datetime(pd.read_csv(root / "data" / "nse_bse" / "^NSEI.csv", usecols=[0]).iloc[:, 0],
                             errors="coerce").dropna()
    except (OSError, ValueError):
        return []
    cutoff = completed_cutoff(now)
    return sorted({d.date() for d in idx if d.date() <= cutoff})


# ---------------------------------------------------------------- entry point

def _pead_passed_rows(body: dict, passed: list[str], holdings: list[P.Holding], portfolio_ok: bool) -> list[dict]:
    """PEAD signals whose next-open buy day is over, listed only when PEAD has a share."""
    row = next((r for r in body["strategies"] if r["id"] == "pead"), None)
    if not portfolio_ok or row is None or not row["share_pct"]:
        return []
    held = {h.symbol for h in holdings} | {b["symbol"] for b in body["buy"]}
    return [{"symbol": sym, "strategy": "pead", "why": PEAD_PASSED} for sym in dict.fromkeys(passed)
            if sym not in held]


def build(root: Path, now: datetime) -> dict:
    strategies = _strategies(root)
    notes: list[str] = []
    candidates: dict[str, list[P.Candidate]] = {}
    sessions = _sessions(root, now)
    cutoff = completed_cutoff(now)
    session = sessions[-1] if sessions else None
    stale = session is None or trading_days_between(session, cutoff) > 1
    today = session or cutoff
    fresh: dict[str, bool] = {}
    pead_passed: list[str] = []
    for s in strategies:
        feed = FEEDS.get(s["id"])
        if not feed or not s["has_feed"]:
            continue
        try:
            if s["id"] == "pead":
                candidates["pead"], pead_passed = _pead(root, session, cutoff)
            else:
                candidates[s["id"]] = feed[0](root)
        except Exception:  # one bad file must not stop the plan
            notes.append(f"{s['name']}: no daily picks today (its saved file could not be read).")
            continue
        dated = _feed_date(root, s["id"])
        fresh[s["id"]] = dated is None or session is None or dated >= session
        if not fresh[s["id"]] and s["id"] != "monthly_rotation":
            candidates.pop(s["id"])
            notes.append(f"{s['name']}: picks were last updated on {P._day_text(dated)}, so none are used today. "
                         "Run Update data.")
    holdings = _holdings(root)
    try:
        portfolio_ok = (_read_json(root / "ui_portfolio.json").get("monitor") or {}).get("ok", True) is not False
    except (OSError, ValueError):
        portfolio_ok = True
    rotation_today = False
    if "monthly_rotation" in candidates and sessions:
        monthly_held = {h.symbol for h in holdings if h.strategy == "monthly_rotation"}
        candidates["monthly_rotation"], rotation_today = _rotation_candidates(
            root, sessions, candidates["monthly_rotation"], monthly_held, fresh.get("monthly_rotation", True))
    if not portfolio_ok:
        candidates = {k: v for k, v in candidates.items() if k == "monthly_rotation" and not rotation_today}
        notes.append("Your holdings could not be read, so buys are hidden until they can.")
    try:
        settings = load_settings(root / "portfolio" / "settings.json").get("plan", {})
    except Exception:
        settings = {}
        notes.append("Plan settings could not be read; enter your money and shares again.")
    body = P.build_plan(settings, strategies, holdings, candidates, today, P.next_rotation(today),
                        rotation_today, stale)
    body["notes"] = body["notes"] + notes
    body["skipped"] = body["skipped"] + _pead_passed_rows(body, pead_passed, holdings, portfolio_ok)
    return {"version": VERSION, "generated_at": datetime.now(IST).isoformat(timespec="seconds"),
            "prices_as_of": session.isoformat() if session else None, "stale": stale, **body}


def main(argv: list[str] | None = None, root: Path = ROOT, now: datetime | None = None) -> int:
    root = Path(root)
    doc = build(root, now or datetime.now(IST))
    _atomic_write(root / OUT_NAME, doc)
    print(f"precompute_ui_plan: {len(doc['sell'])} to sell, {len(doc['buy'])} to buy, "
          f"{len(doc['hold'])} holding; prices up to {doc['prices_as_of']}{' (old)' if doc['stale'] else ''}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
