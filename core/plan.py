"""Today's plan: money rules that turn holdings and each strategy's picks into one list.

Pure functions on plain data (no file access).  One money pot: the user's total money is
split by strategy share.  Basket strategies (Monthly) hold their top picks equally and
rotate at month-end; signal strategies buy on a fresh signal with risk-based size.  Only a
strategy's own sell rule creates a sell; money rules only limit new buys.
Spec: docs/superpowers/specs/2026-11-15-todays-plan-design.md
"""
from __future__ import annotations

import calendar
import math
from dataclasses import dataclass
from datetime import date, timedelta

from core.edge_filters import SAFE_PLAY_STOP_PCT

BASKET_IDS = ("monthly_rotation",)
DEFAULT_STOP_PCT = {"momentum_edge": 15.0}
OTHER_STOP_PCT = 10.0
MOMENTUM = "momentum_edge"
PEAD = "pead"
PEAD_HOLD_TEXT = "Sell after 60 trading days, or the day before its next result"
RULE_TEXT = {"EMA220 break": "Closed below its 220-day line",
             "hard stop": "Fell to its stop level (15% below your buy price)"}


def kind_of(strategy_id: str) -> str:
    return "basket" if strategy_id in BASKET_IDS else "signal"


@dataclass
class Holding:
    symbol: str
    strategy: str
    shares: int
    value: float
    price: float | None
    action: str
    rule: str | None
    levels: dict
    pnl_pct: float | None
    explanation: str | None


@dataclass
class Candidate:
    symbol: str
    strategy: str
    price: float
    score: float
    stop_pct: float | None
    min_open: float | None = None    # buy only if the next open is at or above this (PEAD)
    safe_play_level: float | None = None   # Momentum Safe play: the 52-week high it has not passed yet


# ---------------------------------------------------------------- rotation dates

def _last_weekday(year: int, month: int) -> date:
    d = date(year, month, calendar.monthrange(year, month)[1])
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    return d


def next_rotation(today: date) -> date:
    """Monthly rotation day on or after ``today``: the last weekday of the month."""
    d = _last_weekday(today.year, today.month)
    if d >= today:
        return d
    nxt = today.replace(day=28) + timedelta(days=4)
    return _last_weekday(nxt.year, nxt.month)


def rotation_due(sessions: list[date]) -> bool:
    """True when the latest session is the month's last weekday, or the first session of a month
    whose previous month ended on a holiday (that rotation is then done one day late)."""
    if not sessions:
        return False
    s = sessions[-1]
    if s == _last_weekday(s.year, s.month):
        return True
    if len(sessions) >= 2:
        prev = sessions[-2]
        if (prev.year, prev.month) != (s.year, s.month) and prev < _last_weekday(prev.year, prev.month):
            return True
    return False


def _inr(v: float) -> str:
    """Indian digit grouping: 600000 -> '6,00,000'."""
    s = f"{round(v):d}"
    head, tail = s[:-3], s[-3:]
    parts = []
    while len(head) > 2:
        parts.insert(0, head[-2:])
        head = head[:-2]
    return ",".join(([head] if head else []) + parts + [tail]) if head or parts else tail


def _day_text(d: date) -> str:
    return f"{d:%a} {d.day} {d:%b}"


# ---------------------------------------------------------------- plan

def _stop(c: Candidate) -> float:
    s = abs(c.stop_pct) if c.stop_pct is not None and math.isfinite(c.stop_pct) else 0.0
    return s if s > 0 else DEFAULT_STOP_PCT.get(c.strategy, OTHER_STOP_PCT)


def _hold_rule(h: Holding, rotation_text: str) -> str:
    if kind_of(h.strategy) == "basket":
        return f"Hold until {rotation_text} (month-end rotation)"
    if h.strategy == MOMENTUM and h.levels.get("ema220") is not None and h.levels.get("hard_stop") is not None:
        rule = (f"Sell if it closes below ₹{h.levels['ema220']:,.2f} (220-day line) "
                f"or falls to ₹{h.levels['hard_stop']:,.2f}")
        return rule + (". Close to its sell line - watch it" if h.action == "REVIEW" else "")
    return h.explanation or "No automatic sell rule; review it yourself"


def _buy_hold_text(c: Candidate, stop: float, after_rotation: str) -> str:
    if kind_of(c.strategy) == "basket":
        return f"Hold until {after_rotation} (month-end rotation)"
    level = c.price * (1 - stop / 100.0)
    if c.strategy == MOMENTUM and c.safe_play_level is not None:
        safe = c.price * (1 - SAFE_PLAY_STOP_PCT / 100.0)
        return (f"Safe play: sell if it closes below ₹{safe:,.2f} ({SAFE_PLAY_STOP_PCT:g}% under the buy price) "
                f"before it closes above ₹{c.safe_play_level:,.2f}; after that, sell if it closes below its "
                f"220-day line or falls to ₹{level:,.2f} (-{stop:g}%)")
    if c.strategy == MOMENTUM:
        return f"Sell if it closes below its 220-day line or falls to ₹{level:,.2f} (-{stop:g}%)"
    if c.strategy == PEAD:
        return PEAD_HOLD_TEXT          # fixed stops hurt PEAD in research (sell_rules_research), so none shown
    return f"Sell on this strategy's own rule; stop at ₹{level:,.2f} (-{stop:g}%)"


def build_plan(settings: dict, strategies: list[dict], holdings: list[Holding],
               candidates: dict[str, list[Candidate]], today: date, rotation: date | None,
               rotation_today: bool, stale: bool) -> dict:
    notes: list[str] = []
    total = settings.get("total_money")
    total = float(total) if isinstance(total, (int, float)) and total > 0 else None
    shares_cfg = settings.get("shares") or {}
    risk = float(settings.get("risk_per_trade_pct", 1.0))
    cap_pct = float(settings.get("max_per_stock_pct", 15.0))
    known = {s["id"]: s for s in strategies}
    for sid in shares_cfg:
        if sid not in known:
            notes.append(f"A share was set for {sid}, which is no longer a strategy; it is ignored.")

    invested = round(sum(h.value for h in holdings), 2)
    cash = max((total or 0.0) - invested, 0.0)
    value_by: dict[str, float] = {}
    for h in holdings:
        value_by[h.strategy] = value_by.get(h.strategy, 0.0) + h.value
    held = {h.symbol: h for h in holdings}
    rotation_text = _day_text(rotation) if rotation else "month-end"
    after = next_rotation(today + timedelta(days=1)) if rotation_today else rotation
    after_text = _day_text(after) if after else "month-end"

    rows = []
    for s in strategies:
        share = float(shares_cfg.get(s["id"], 0) or 0)
        rows.append({"id": s["id"], "name": s.get("name", s["id"]), "kind": kind_of(s["id"]), "share_pct": share,
                     "budget": round(total * share / 100, 2) if total else None,
                     "value": round(value_by.get(s["id"], 0.0), 2), "past": s.get("past"),
                     "has_feed": bool(s.get("has_feed"))})

    sell, hold = [], []
    monthly_picks = [c.symbol for c in candidates.get("monthly_rotation", [])]
    for h in holdings:
        if kind_of(h.strategy) == "basket" and rotation_today and h.symbol not in monthly_picks:
            sell.append({"symbol": h.symbol, "strategy": h.strategy, "shares": h.shares,
                         "why": "Dropped out of the Monthly top 5"})
        elif kind_of(h.strategy) != "basket" and h.action == "EXIT":
            sell.append({"symbol": h.symbol, "strategy": h.strategy, "shares": h.shares,
                         "why": RULE_TEXT.get(h.rule or "", h.rule) or h.explanation or "Its sell rule was met"})
        else:
            hold.append({"symbol": h.symbol, "strategy": h.strategy, "shares": h.shares,
                         "pnl_pct": h.pnl_pct, "rule": _hold_rule(h, rotation_text)})

    sold = {s["symbol"] for s in sell}
    proceeds = sum(h.value for h in holdings if h.symbol in sold and kind_of(h.strategy) == "basket")
    after_sells: dict[str, float] = {}
    for h in holdings:
        if h.symbol not in sold:
            after_sells[h.strategy] = after_sells.get(h.strategy, 0.0) + h.value
    buy, skipped = [], []
    spent: dict[str, float] = {}
    bought: set[str] = set()
    if total is None:
        notes.append("Enter your total money to see how much to buy.")
    elif total < invested:
        notes.append(f"Your total money is less than what you hold now (₹{_inr(invested)}). Update it to see buys.")
    else:
        cash += proceeds
        cap = total * cap_pct / 100
        basket_first = list(candidates.get("monthly_rotation", [])) if rotation_today else []
        signals = sorted((c for sid, cands in candidates.items() if kind_of(sid) == "signal" for c in cands),
                         key=lambda c: (c.safe_play_level is not None, -c.score))   # breakouts before Safe plays
        over_noted: set[str] = set()
        for c in basket_first + signals:
            row = next((r for r in rows if r["id"] == c.strategy), None)
            if row is None or not row["share_pct"]:
                continue
            name, budget = row["name"], row["budget"]
            if c.symbol in held and c.symbol not in sold:
                skipped.append({"symbol": c.symbol, "strategy": c.strategy, "why": "Already held"})
                continue
            if c.symbol in bought:
                skipped.append({"symbol": c.symbol, "strategy": c.strategy, "why": "Already on today's buy list"})
                continue
            value_now = after_sells.get(c.strategy, 0.0)
            if value_now > budget:
                if c.strategy not in over_noted:
                    notes.append(f"{name} is above its {row['share_pct']:g}% share; no new {name} buys until it shrinks.")
                    over_noted.add(c.strategy)
                continue
            stop = _stop(c)
            room = budget - value_now - spent.get(c.strategy, 0.0)
            if kind_of(c.strategy) == "basket":
                want = min(total * row["share_pct"] / 100 / max(len(monthly_picks), 1), room)
                if want <= 0:
                    skipped.append({"symbol": c.symbol, "strategy": c.strategy,
                                    "why": f"No free room in {name}'s {row['share_pct']:g}% share"})
                    continue
            else:
                want = total * risk / 100 / (stop / 100)
                if min(want, cap) > room + 1e-6:
                    skipped.append({"symbol": c.symbol, "strategy": c.strategy,
                                    "why": f"No free room in {name}'s {row['share_pct']:g}% share"})
                    continue
            amount = min(want, cap, cash)
            n = int(amount // c.price) if c.price > 0 else 0
            if n < 1:
                why = "Not enough cash left" if cash < c.price else "Price is above this buy's amount"
                skipped.append({"symbol": c.symbol, "strategy": c.strategy, "why": why})
                continue
            cost = round(n * c.price, 2)
            cash -= cost
            bought.add(c.symbol)
            spent[c.strategy] = spent.get(c.strategy, 0.0) + cost
            row_out = {"symbol": c.symbol, "strategy": c.strategy, "price": c.price, "shares": n,
                       "amount": cost, "hold": _buy_hold_text(c, stop, after_text)}
            if c.min_open is not None:
                row_out = {**row_out, "min_open": c.min_open}
            if c.safe_play_level is not None:
                row_out = {**row_out, "safe_play": True, "breakout_level": c.safe_play_level}
            buy.append(row_out)
    if buy and proceeds > 0 and any(b["strategy"] in BASKET_IDS for b in buy):
        notes.append("Buys include the money from today's sales.")
    if stale:
        notes.append("Prices are old. Update data first.")
        buy = [{k: v for k, v in b.items() if k not in ("shares", "amount")} for b in buy]

    return {"money": {"total": settings.get("total_money") if total else None, "invested": invested,
                      "cash": round(max((total or 0.0) - invested, 0.0), 2)},
            "strategies": rows, "sell": sell, "buy": buy, "skipped": skipped, "hold": hold, "notes": notes,
            "next_rotation": rotation.isoformat() if rotation else None,
            "monthly_preview": [] if rotation_today else monthly_picks}
