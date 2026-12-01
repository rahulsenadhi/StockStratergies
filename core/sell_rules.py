"""Sell-rule research: simulate one past trade under one sell rule, after Indian costs.

A rule is a hard stop plus at most one profit-taking part (target or trailing stop), an
optional time cap and an optional 220-day EMA exit.  Prices are daily OHLCV; the path
passed in holds only the bars strictly after the entry date.  Conservative fills: a
stop beats a target on the same day; a gap through a level fills at the open.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass

import pandas as pd

MIN_FORWARD_BARS = 20
HORIZON_DAYS = 250
MISMATCH_PCT = 30.0
JUMP_LOW, JUMP_HIGH = 0.6, 1.7   # overnight open / previous close outside this = data break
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


_PLAIN_NUMBER = re.compile(r"\d+(\.\d+)?")
_KEY_PARTS = {"s": "stop_pct", "t": "target_pct", "tr": "trail_pct", "d": "max_days"}


def parse_key(key: str) -> Rule:
    """Inverse of ``Rule.key()``: 's8_t10_d40' -> Rule(8, target_pct=10, max_days=40)."""
    parts = str(key).split("_") if key else []
    if not parts or not parts[0].startswith("s") or parts[0].startswith("s-"):
        raise ValueError(f"not a sell-rule key: {key!r}")
    found: dict = {}
    for part in parts:
        if part == "ema":
            name, value = "ema_exit", True
        else:
            prefix = "tr" if part.startswith("tr") else part[:1]
            name, text = _KEY_PARTS.get(prefix), part[len(prefix):]
            if not _PLAIN_NUMBER.fullmatch(text):
                raise ValueError(f"not a sell-rule key: {key!r}")
            try:
                value = int(text) if name == "max_days" else float(text)
            except ValueError:
                name = None
            if name is None or not math.isfinite(value) or value <= 0:
                raise ValueError(f"not a sell-rule key: {key!r}")
        if name in found:
            raise ValueError(f"not a sell-rule key: {key!r}")
        found[name] = value
    if "stop_pct" not in found:
        raise ValueError(f"not a sell-rule key: {key!r}")
    return Rule(**found)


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
    rows = _usable(path).head(HORIZON_DAYS)
    gaps = rows["Open"].to_numpy(dtype=float)[1:] / rows["Close"].to_numpy(dtype=float)[:-1]
    if ((gaps < JUMP_LOW) | (gaps > JUMP_HIGH)).any():
        return "price_jump"          # likely a split or bonus the price file did not adjust for
    if len(rows) < MIN_FORWARD_BARS:
        return "too_few_bars"
    first_open = float(rows["Open"].iloc[0])
    if abs(first_open / entry_price - 1) * 100.0 > MISMATCH_PCT:
        return "price_mismatch"
    return None


def cut_at_jump(path: pd.DataFrame) -> tuple[pd.DataFrame, pd.Timestamp | None]:
    """Cut the path just before the first overnight jump outside JUMP_LOW-JUMP_HIGH (a split or bonus
    the price file did not adjust for).  Returns (path up to the bar before the jump, jump date or None)."""
    rows = _usable(path)
    gaps = rows["Open"].to_numpy(dtype=float)[1:] / rows["Close"].to_numpy(dtype=float)[:-1]
    bad = ((gaps < JUMP_LOW) | (gaps > JUMP_HIGH)).nonzero()[0]
    if bad.size == 0:
        return path, None
    jump_at = rows.index[int(bad[0]) + 1]
    return path[path.index < jump_at], jump_at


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


# ---------------------------------------------------------------- grid, statistics, selection

STOPS = (5, 8, 10, 15)
TARGETS = (10, 15, 20, 30, 50)
TRAILS = (10, 15, 20)
TIME_CAPS = (None, 40, 90, 120)
SAFE_MAX_STOP = 8
MIN_TRAIN_TRADES = 30
SPLIT_TRAIN_SHARE = 0.6


def build_grid() -> list[Rule]:
    """156 rules: 4 stops x (none, 5 targets, 3 trails) x 4 time caps, plus 12 EMA variants."""
    exits: list[dict] = [{}] + [{"target_pct": t} for t in TARGETS] + [{"trail_pct": t} for t in TRAILS]
    grid = [Rule(s, max_days=cap, **e) for s in STOPS for e in exits for cap in TIME_CAPS]
    for s in STOPS:
        grid += [Rule(s, ema_exit=True), Rule(s, target_pct=20, ema_exit=True), Rule(s, target_pct=30, ema_exit=True)]
    return grid


def stats(results: list[TradeResult]) -> dict:
    keys = ("success_rate", "median_return", "mean_return", "worst_return", "median_days_held")
    if not results:
        return {"n": 0, "open_at_horizon": 0, **{k: None for k in keys}}
    rets = pd.Series([r.ret_pct for r in results], dtype=float)
    days = pd.Series([r.days for r in results], dtype=float)
    return {"success_rate": round(float((rets > 0).mean()), 3),
            "median_return": round(float(rets.median()), 2),
            "mean_return": round(float(rets.mean()), 2),
            "worst_return": round(float(rets.min()), 2),
            "median_days_held": int(round(float(days.median()))),
            "n": len(results),
            "open_at_horizon": sum(r.open_at_horizon for r in results)}


def results_matrix(paths: list[pd.DataFrame], entries: list[float], grid: list[Rule],
                   costs: tuple[float, float]) -> dict[str, list[TradeResult | None]]:
    return {rule.key(): [simulate(p, e, rule, costs) for p, e in zip(paths, entries)] for rule in grid}


def _picked(matrix: dict, rule: Rule, idx: list[int]) -> list[TradeResult]:
    row = matrix[rule.key()]
    return [row[i] for i in idx if row[i] is not None]


def choose(matrix: dict, grid: list[Rule], idx: list[int], style: str) -> Rule | None:
    """Best rule on trades ``idx``: safe = stop <= 8%, most winners; risk = highest mean return."""
    best, best_score = None, None
    for rule in grid:
        if style == "safe" and rule.stop_pct > SAFE_MAX_STOP:
            continue
        s = stats(_picked(matrix, rule, idx))
        if s["n"] == 0:
            continue
        score = ((s["success_rate"], s["median_return"]) if style == "safe"
                 else (s["mean_return"], s["median_return"]))
        if best_score is None or score > best_score:
            best, best_score = rule, score
    return best


def _scorable(matrix: dict, n: int) -> list[bool]:
    return [any(row[i] is not None for row in matrix.values()) for i in range(n)]


def walk_forward(matrix: dict, grid: list[Rule], entry_dates: list[pd.Timestamp], style: str, mode: str) -> dict:
    """Choose on earlier trades, score on later ones.  oos is keyed by trade index."""
    ok = _scorable(matrix, len(entry_dates))
    oos: dict[int, TradeResult] = {}
    picks: list[tuple[str, str]] = []

    def score(rule: Rule | None, label: str, test_idx: list[int]) -> None:
        if rule is None or not test_idx:
            return
        picks.append((label, rule.key()))
        row = matrix[rule.key()]
        oos.update({i: row[i] for i in test_idx if row[i] is not None})

    if mode == "yearly":
        for year in sorted({d.year for d in entry_dates}):
            train = [i for i, d in enumerate(entry_dates) if d.year < year and ok[i]]
            if len(train) < MIN_TRAIN_TRADES:
                continue
            test = [i for i, d in enumerate(entry_dates) if d.year == year and ok[i]]
            score(choose(matrix, grid, train, style), str(year), test)
    elif mode == "split":
        order = sorted((i for i in range(len(entry_dates)) if ok[i]), key=lambda i: entry_dates[i])
        cut = int(round(len(order) * SPLIT_TRAIN_SHARE))
        score(choose(matrix, grid, order[:cut], style), "latest 40%", order[cut:])
    else:
        raise ValueError(f"unknown walk-forward mode: {mode}")
    return {"oos": oos, "picks": picks, "periods": len(picks)}
