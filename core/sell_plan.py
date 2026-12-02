"""Sell plan saved with a buy, and its daily check.

At the buy the user picks the strategy's own exit, the safe or risk plan from
``sell_rules_research.json``, or (Momentum Edge only) the Safe play exit: a 6% stop on the close until
the close passes the 52-week high, then the strategy's own exits (core.edge_filters).  ``freeze_plan`` copies that plan's levels into the BUY, so a
later research run never changes a plan already chosen.  ``check_plan`` replays the
completed daily bars since the buy with the same order of checks as ``core.sell_rules``
(stop before target; a gap through a level counts at the open).  ``apply_plan`` turns a
HOLD or REVIEW into EXIT when the plan's level is reached; it never hides a stronger
EXIT or a data problem.  Pure functions: no file I/O.
"""
from __future__ import annotations

import dataclasses
import math
from typing import Any

from core import sell_rules as sr
from core.edge_filters import SAFE_PLAY_STOP_PCT

CHOICES = ("own", "safe", "risk", "safe_play")
SAFE_PLAY = "safe_play"
SAFE_PLAY_STRATEGY = "momentum_edge"
YEAR_BARS = 252
SAFE_PLAY_LABEL = (f"Sell if it closes {SAFE_PLAY_STOP_PCT:g}% below the buy price before it passes "
                   "its 52-week high; after that the strategy's own exits")
PLAN_KEYS = {"safe": "safe_plan", "risk": "risk_plan"}
_NUM_FIELDS = ("stop_pct", "target_pct", "trail_pct")
MAX_LABEL = 120
ALLOWED_KEYS = {"choice", "rule_key", "label", "stop_pct", "target_pct", "trail_pct", "max_days", "ema_exit",
                "past_success_rate", "past_mean_return", "past_worst_return", "past_trades", "research_at",
                "entry_price", "buy_date", "breakout_level"}
WEAKER = ("HOLD", "REVIEW")           # actions a reached plan may replace

REACHED_TEXT = {
    "stop": "Sell plan: price fell to the stop",
    "target": "Sell plan: price reached the profit target",
    "time": "Sell plan: the time limit is up",
    "trail": "Sell plan: price fell back from its high (trailing stop)",
    "ema": "Sell plan: close fell below the 220-day average",
    "safe_stop": f"Safe play: closed {SAFE_PLAY_STOP_PCT:g}% below the buy price before the breakout",
}
AFTER_TEXT = ("If your broker order already sold the shares, record the sale. "
              "Otherwise the plan says sell at the next session.")


def _round(x: float | None) -> float | None:
    return None if x is None else round(float(x), 2)


def _positive(v: Any) -> bool:
    return not isinstance(v, bool) and isinstance(v, (int, float)) and math.isfinite(v) and v > 0


def breakout_level(bars: Any, buy_date: str) -> float | None:
    """52-week high the Safe play waits for: highest close of the 252 sessions before the buy day."""
    if bars is None or len(bars) == 0 or "Close" not in bars.columns:
        return None
    before = bars["Close"][[d.strftime("%Y-%m-%d") < buy_date for d in bars.index]].dropna()
    return _round(float(before.iloc[-YEAR_BARS:].max())) if len(before) >= YEAR_BARS else None


def freeze_plan(choice: str, strategy: str, research: dict | None, breakout_level: float | None = None) -> dict:
    """Plan to store on a BUY.  Raises ValueError when the chosen plan does not exist."""
    if choice == "own":
        return {"choice": "own"}
    if choice == SAFE_PLAY:
        if strategy != SAFE_PLAY_STRATEGY:
            raise ValueError("the Safe play exit is only for Momentum Edge buys")
        if not _positive(breakout_level):
            raise ValueError("no 52-week high is known for this stock before the buy date; choose another sell plan")
        return {"choice": SAFE_PLAY, "label": SAFE_PLAY_LABEL, "stop_pct": SAFE_PLAY_STOP_PCT,
                "breakout_level": _round(breakout_level)}
    if choice not in PLAN_KEYS:
        raise ValueError(f"sell plan must be one of {CHOICES}")
    entry = ((research or {}).get("strategies") or {}).get(strategy)
    if not isinstance(entry, dict) or "error" in entry:
        raise ValueError(f"no sell-plan research for {strategy}; run Update data or choose the strategy's own exit")
    saved = entry.get(PLAN_KEYS[choice])
    if not isinstance(saved, dict) or not saved.get("rule_key"):
        raise ValueError(f"no {choice} plan found for {strategy}; choose another sell plan")
    rule = sr.parse_key(saved["rule_key"])
    return {"choice": choice, "rule_key": saved["rule_key"], "label": saved.get("label") or rule.label(),
            "stop_pct": float(rule.stop_pct), "target_pct": rule.target_pct, "trail_pct": rule.trail_pct,
            "max_days": rule.max_days, "ema_exit": rule.ema_exit,
            "past_success_rate": saved.get("success_rate"), "past_mean_return": saved.get("mean_return"),
            "past_worst_return": saved.get("worst_return"), "past_trades": saved.get("n"),
            "research_at": (research or {}).get("generated_at")}


def with_entry(plan: dict, entry_price: float, buy_date: str | None) -> dict:
    """Plan plus the buy it belongs to, so a later buy of the same stock never moves its levels."""
    return plan if plan.get("choice") == "own" else {**plan, "entry_price": float(entry_price), "buy_date": buy_date}


def plan_errors(plan: Any) -> list[str]:
    """Shape check for a stored plan (empty list = valid)."""
    if not isinstance(plan, dict) or plan.get("choice") not in CHOICES:
        return [f"sell_plan must be an object with choice one of {CHOICES}"]
    extra = sorted(str(k) for k in set(plan) - ALLOWED_KEYS)
    if extra:
        return [f"sell_plan has unknown field(s): {', '.join(extra)[:100]}"]
    if plan["choice"] == "own":
        return []
    if plan["choice"] == SAFE_PLAY:
        return _safe_play_errors(plan)
    errs = []
    label, key = plan.get("label"), plan.get("rule_key")
    if not isinstance(label, str) or not label or len(label) > MAX_LABEL:
        errs.append(f"sell_plan.label must be text of at most {MAX_LABEL} characters")
    try:
        sr.parse_key(key)
    except ValueError:
        errs.append("sell_plan.rule_key is not a known sell rule")
    for k in _NUM_FIELDS:
        v = plan.get(k)
        if v is None and k != "stop_pct":
            continue
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v <= 0:
            errs.append(f"sell_plan.{k} must be a number > 0")
    days = plan.get("max_days")
    if days is not None and (isinstance(days, bool) or not isinstance(days, int) or days <= 0):
        errs.append("sell_plan.max_days must be a whole number > 0")
    if not isinstance(plan.get("ema_exit", False), bool):
        errs.append("sell_plan.ema_exit must be true or false")
    return errs


def _safe_play_errors(plan: dict) -> list[str]:
    errs = []
    label = plan.get("label")
    if not isinstance(label, str) or not label or len(label) > MAX_LABEL * 2:
        errs.append("sell_plan.label must be text")
    for k in ("stop_pct", "breakout_level"):
        if not _positive(plan.get(k)):
            errs.append(f"sell_plan.{k} must be a number > 0")
    return errs


def _col(bars: Any, name: str):
    return bars[name] if name in bars.columns else bars["Close"]


def _levels(plan: dict, entry: float) -> dict:
    target = plan.get("target_pct")
    return {"stop_price": _round(entry * (1 - plan["stop_pct"] / 100.0)),
            "target_price": _round(entry * (1 + target / 100.0)) if target else None,
            "sell_by_day": plan.get("max_days")}


def _clean(bars: Any) -> Any:
    """Rows with a close; a missing open/high/low falls back to the close (research drops such rows)."""
    b = bars[bars["Close"].notna()].copy()
    for c in ("Open", "High", "Low"):
        b[c] = b[c].fillna(b["Close"]) if c in b.columns else b["Close"]
    return b


def check_plan(plan: dict, entry_price: float, buy_date: str | None, bars: Any,
               include_buy_day: bool = True) -> dict:
    """Where the holding stands against its plan on completed bars (``bars`` already trimmed).

    The plan's own ``entry_price``/``buy_date`` (saved with its buy) win over the arguments.
    ``include_buy_day``: True for buys at the open (a stop order is live that day), False for
    Monthly, which buys at the close (research starts the next day there too)."""
    entry_price = plan.get("entry_price") or entry_price
    buy_date = plan["buy_date"] if "buy_date" in plan else buy_date
    if plan.get("choice") == SAFE_PLAY:
        return _check_safe_play(plan, entry_price, buy_date, bars, include_buy_day)
    levels = _levels(plan, entry_price)
    out = {"state": "unknown", "date": None, "level": None, "days_held": None,
           "date_known": bool(buy_date), **levels}
    if bars is None or len(bars) == 0 or "Close" not in bars.columns:
        return out
    bars = _clean(bars)
    dates = [d.strftime("%Y-%m-%d") for d in bars.index]
    first = (lambda d: d >= buy_date) if include_buy_day else (lambda d: d > buy_date)
    start = next((i for i, d in enumerate(dates) if first(d)), None) if buy_date else len(dates) - 1
    if start is None:
        return out
    stop, target = levels["stop_price"], levels["target_price"]
    opens, highs, lows, closes = (_col(bars, c).tolist() for c in sr.PRICE_COLS)
    ema = bars["ema220"].tolist() if "ema220" in bars.columns else [math.nan] * len(dates)
    peak = -math.inf
    for i in range(start, len(dates)):
        day = i - start + 1
        o, h, low, c = opens[i], highs[i], lows[i], closes[i]
        hit = None
        if o <= stop:
            hit = ("stop", o)
        elif target is not None and o >= target:
            hit = ("target", o)
        elif low <= stop:
            hit = ("stop", stop)
        elif target is not None and h >= target:
            hit = ("target", target)
        elif buy_date and plan.get("max_days") and day >= plan["max_days"]:
            hit = ("time", c)
        else:
            peak = max(peak, c)
            trail = plan.get("trail_pct")
            if trail and peak >= entry_price * (1 + sr.TRAIL_ACTIVATE_PCT / 100.0) and c < peak * (1 - trail / 100.0):
                hit = ("trail", peak * (1 - trail / 100.0))
            elif plan.get("ema_exit") and not math.isnan(ema[i]) and c < ema[i]:
                hit = ("ema", ema[i])
        if hit:
            return {**out, "state": hit[0], "date": dates[i], "level": _round(hit[1]),
                    "days_held": day if buy_date else None}
    return {**out, "state": "waiting", "days_held": len(dates) - start if buy_date else None}


def _check_safe_play(plan: dict, entry_price: float, buy_date: str | None, bars: Any, include_buy_day: bool) -> dict:
    """Close-based, as research_prebreakout_variants: a close above the 52-week high ends the plan
    ('broke_out', own exits from then); a close under the stop before that sells ('safe_stop')."""
    stop, level = _round(entry_price * (1 - plan["stop_pct"] / 100.0)), plan["breakout_level"]
    out = {"state": "unknown", "date": None, "level": None, "days_held": None, "date_known": bool(buy_date),
           "stop_price": stop, "target_price": None, "sell_by_day": None, "breakout_level": level}
    if bars is None or len(bars) == 0 or "Close" not in bars.columns:
        return out
    closes = bars["Close"].dropna()
    dates = [d.strftime("%Y-%m-%d") for d in closes.index]
    first = (lambda d: d >= buy_date) if include_buy_day else (lambda d: d > buy_date)
    start = next((i for i, d in enumerate(dates) if first(d)), None) if buy_date else len(dates) - 1
    if start is None:
        return out
    values = closes.tolist()
    for i in range(start, len(dates)):
        day = i - start + 1 if buy_date else None
        if values[i] > level:
            return {**out, "state": "broke_out", "date": dates[i], "level": level, "days_held": day}
        if values[i] < stop:
            return {**out, "state": "safe_stop", "date": dates[i], "level": _round(values[i]), "days_held": day}
    return {**out, "state": "waiting", "days_held": len(dates) - start if buy_date else None}


def apply_plan(ev: Any, status: dict, plan: dict) -> Any:
    """Return a copy of the Evaluation with the plan attached; EXIT when the plan was reached."""
    shown = {**status, "choice": plan.get("choice"), "label": plan.get("label"),
             "past_success_rate": plan.get("past_success_rate"), "past_mean_return": plan.get("past_mean_return")}
    levels = {**(ev.levels or {}), "sell_plan": shown}
    state = status.get("state")
    if state in REACHED_TEXT and ev.action in WEAKER:
        level = status.get("level")
        text = (f"{REACHED_TEXT[state]}"
                + (f" (₹{level:,.2f})" if level is not None else "")
                + (f" on {status['date']}" if status.get("date") else "") + f". {AFTER_TEXT}"
                + (f" Strategy's own rules: {ev.explanation}" if ev.explanation else ""))
        return dataclasses.replace(ev, action="EXIT", rule=f"sell plan: {state}", explanation=text, levels=levels)
    return dataclasses.replace(ev, levels=levels)
