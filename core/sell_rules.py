"""Sell-rule research: simulate one past trade under one sell rule, after Indian costs.

A rule is a hard stop plus at most one profit-taking part (target or trailing stop), an
optional time cap and an optional 220-day EMA exit.  Prices are daily OHLCV; the path
passed in holds only the bars strictly after the entry date.  Conservative fills: a
stop beats a target on the same day; a gap through a level fills at the open.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import pandas as pd

MIN_FORWARD_BARS = 20
HORIZON_DAYS = 250
MISMATCH_PCT = 30.0
TRAIL_ACTIVATE_PCT = 5.0
PRICE_COLS = ["Open", "High", "Low", "Close"]


def _fmt(x: float) -> str:
    return f"{x:g}"


@dataclass(frozen=True)
class Rule:
    stop_pct: float
    target_pct: float | None = None
    trail_pct: float | None = None
    max_days: int | None = None
    ema_exit: bool = False

    def key(self) -> str:
        parts = [f"s{_fmt(self.stop_pct)}"]
        if self.target_pct is not None:
            parts.append(f"t{_fmt(self.target_pct)}")
        if self.trail_pct is not None:
            parts.append(f"tr{_fmt(self.trail_pct)}")
        if self.ema_exit:
            parts.append("ema")
        if self.max_days is not None:
            parts.append(f"d{self.max_days}")
        return "_".join(parts)

    def label(self) -> str:
        exits = []
        if self.target_pct is not None:
            exits.append(f"sell at +{_fmt(self.target_pct)}%")
        if self.trail_pct is not None:
            exits.append(f"trail {_fmt(self.trail_pct)}% below the high")
        if self.ema_exit:
            exits.append("on a close below the 220-day EMA" if exits else "sell on a close below the 220-day EMA")
        text = f"Stop -{_fmt(self.stop_pct)}%"
        if exits:
            text += ", " + " or ".join(exits)
        if self.max_days is not None:
            text += f", or after {self.max_days} days"
        elif not exits:
            text += f", otherwise hold up to {HORIZON_DAYS} days"
        return text


@dataclass(frozen=True)
class TradeResult:
    ret_pct: float
    days: int
    exit_kind: str          # stop | target | trail | time | ema | horizon
    open_at_horizon: bool


def cost_pcts(charges: dict, position_rupees: float = 100_000, slippage_pct: float = 0.1) -> tuple[float, float]:
    """(buy %, sell %) of one side's charges plus slippage, for an NSE delivery trade."""
    exch = float(charges["exchange_txn_pct"]["NSE"])
    sebi = float(charges["sebi_pct"])
    brokerage = float(charges.get("brokerage_pct", 0.0))
    gst = (brokerage + exch + sebi) * float(charges["gst_pct"]) / 100.0
    buy = float(charges["stt_buy_pct"]) + float(charges["stamp_buy_pct"]) + brokerage + exch + sebi + gst
    dp = float(charges["dp_charge_per_sell"]) / position_rupees * 100.0
    sell = float(charges["stt_sell_pct"]) + brokerage + exch + sebi + gst + dp
    return buy + slippage_pct, sell + slippage_pct


def net_return(entry: float, fill: float, costs: tuple[float, float]) -> float:
    buy, sell = costs
    return ((fill / entry) * (1 - sell / 100.0) / (1 + buy / 100.0) - 1) * 100.0


def _usable(path: pd.DataFrame) -> pd.DataFrame:
    return path.dropna(subset=PRICE_COLS)


def check_entry(path: pd.DataFrame, entry_price: float) -> str | None:
    rows = _usable(path)
    if len(rows) < MIN_FORWARD_BARS:
        return "too_few_bars"
    first_open = float(rows["Open"].iloc[0])
    if abs(first_open / entry_price - 1) * 100.0 > MISMATCH_PCT:
        return "price_mismatch"
    return None


def simulate(path: pd.DataFrame, entry_price: float, rule: Rule, costs: tuple[float, float],
             horizon: int = HORIZON_DAYS) -> TradeResult | None:
    rows = _usable(path)
    if len(rows) < MIN_FORWARD_BARS or not entry_price or not math.isfinite(entry_price):
        return None
    rows = rows.head(horizon)
    stop = entry_price * (1 - rule.stop_pct / 100.0)
    target = entry_price * (1 + rule.target_pct / 100.0) if rule.target_pct is not None else None
    ema = rows["ema220"].to_numpy(dtype=float) if "ema220" in rows.columns else [math.nan] * len(rows)
    opens, highs, lows, closes = (rows[c].to_numpy(dtype=float) for c in PRICE_COLS)

    def done(fill: float, day: int, kind: str, at_horizon: bool = False) -> TradeResult:
        return TradeResult(net_return(entry_price, fill, costs), day, kind, at_horizon)

    queued: str | None = None
    peak = -math.inf
    for i in range(len(rows)):
        day, o, h, low, c = i + 1, opens[i], highs[i], lows[i], closes[i]
        if queued:
            return done(o, day, queued)
        if o <= stop:
            return done(o, day, "stop")
        if target is not None and o >= target:
            return done(o, day, "target")
        if low <= stop:
            return done(stop, day, "stop")
        if target is not None and h >= target:
            return done(target, day, "target")
        if rule.max_days is not None and day >= rule.max_days:
            return done(c, day, "time")
        peak = max(peak, c)
        if (rule.trail_pct is not None and peak >= entry_price * (1 + TRAIL_ACTIVATE_PCT / 100.0)
                and c < peak * (1 - rule.trail_pct / 100.0)):
            queued = "trail"
        elif rule.ema_exit and not math.isnan(ema[i]) and c < ema[i]:
            queued = "ema"
    return done(closes[-1], len(rows), "horizon", at_horizon=True)
