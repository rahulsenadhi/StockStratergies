"""Build ui_pead.json for the web PEAD page ("After earnings"), in plain words.

  .venv/Scripts/python.exe precompute_ui_pead.py

What the page shows (all numbers computed here):
  * picks: each recent pick (pead_data/live_signals.csv) and what the rule does with it -
    buy at the next open (buy_now), skipped (opened below the close before the result),
    holding (bought; change so far and the sell-by day), sold (after 60 trading days), or
    no_prices (the buy day passed but its prices are not saved yet)
  * funnel: of the recent results, how many passed each check of the buy rule (pead_screener.json)
  * recent_results: those results, one row each, for the "all recent results" table
  * market: Nifty against its 200-day average (the long test found PEAD lost to Nifty below it)
  * evidence: the live test (ui_compare.json) and the 2008-2025 test (pead_long_research.json)
The sell-by day is 60 trading days after the buy (weekends skipped; market holidays are not known
ahead, so it is an estimate). The rule also sells the day before the company's next result.
"""
from __future__ import annotations

import json
import sys
from datetime import date, datetime
from pathlib import Path

import numpy as np
import pandas as pd

from core.exit_monitor import IST
from core.portfolio import _atomic_write
from precompute_ui_plan import _last_weekday

ROOT = Path(__file__).resolve().parent
OUT_NAME = "ui_pead.json"
VERSION = 1
HOLD_DAYS = 60
RECENT_DAYS = 90                # live_signals.csv keeps picks from the last 90 days (pead_downloader.LIVE_DAYS)
MARKET_DAYS = 200
LONG_KEYS = {"all": "big_positive_open_ok (closest to live PEAD)", "early": "live_like_2008_2020",
             "late": "live_like_2021_on", "market_up": "live_like_market_up", "market_down": "live_like_market_down"}


def _num(v) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return None if np.isnan(f) else f


def _text(v) -> str | None:
    return v.strip() if isinstance(v, str) and v.strip() else None


def _day(ts) -> str:
    return pd.Timestamp(ts).strftime("%Y-%m-%d")


def _facts(sig: dict) -> dict:
    """The pick's result in numbers, for the plain-words lines on the page."""
    return {"symbol": str(sig["ticker"]).replace(".NS", ""), "sector": _text(sig.get("sector")),
            "result_date": str(sig["result_date"])[:10], "min_open": _num(sig.get("price_at_result")),
            "eps_actual": _num(sig.get("eps_actual")), "eps_expected": _num(sig.get("eps_expected")),
            "quality": _text(sig.get("quality")), "pb": _num(sig.get("pb")),
            "pb_sector_median": _num(sig.get("pb_sector_median")), "size": _text(sig.get("size"))}


def pick_status(sig: dict, prices: pd.DataFrame | None, last_day: date) -> dict:
    """What the PEAD rule does with one pick, judged on saved prices up to last_day."""
    out = _facts(sig)
    result = pd.Timestamp(out["result_date"])
    if result.date() >= last_day:
        return {**out, "status": "buy_now"}
    after = prices[prices.index > result] if prices is not None else None
    if after is None or after.empty:
        return {**out, "status": "no_prices"}
    buy_day, buy = after.index[0], float(after["Open"].iloc[0])
    out = {**out, "buy_date": _day(buy_day), "buy_price": round(buy, 2)}
    if out["min_open"] is not None and buy < out["min_open"]:
        return {**out, "status": "skipped"}
    if len(after) > HOLD_DAYS:
        sell = float(after["Close"].iloc[HOLD_DAYS])
        return {**out, "status": "sold", "sell_date": _day(after.index[HOLD_DAYS]), "sell_price": round(sell, 2),
                "change_pct": round((sell / buy - 1) * 100, 2)}
    last = float(after["Close"].iloc[-1])
    return {**out, "status": "holding", "last_close": round(last, 2), "last_date": _day(after.index[-1]),
            "change_pct": round((last / buy - 1) * 100, 2), "sell_by": str(np.busday_offset(_day(buy_day), HOLD_DAYS))}


def funnel(rows: list[dict], since: str) -> dict:
    """Recent results and how many passed each check of the buy rule, in the rule's order."""
    recent = [r for r in rows if str(r.get("resultDate") or "") >= since]
    big = [r for r in recent if _num(r.get("sueDecile")) == 10]
    cheap = [r for r in big if _num(r.get("pb")) is not None and _num(r.get("pbSectorMedian")) is not None
             and r["pb"] <= r["pbSectorMedian"]]
    good = [r for r in cheap if r.get("quality") == "high" and r.get("size") != "large"]
    return {"since": since, "results": len(recent), "big_surprise": len(big), "cheaper_than_sector": len(cheap),
            "quality_not_large": len(good), "picked": sum(1 for r in recent if r.get("qualifiesLong") is True)}


def recent_results(rows: list[dict], since: str) -> list[dict]:
    out = [{"symbol": str(r.get("ticker", "")).replace(".NS", ""), "sector": _text(r.get("sector")),
            "result_date": r.get("resultDate"), "surprise_rank": _num(r.get("sueDecile")), "quality": _text(r.get("quality")),
            "pb": _num(r.get("pb")), "pb_sector_median": _num(r.get("pbSectorMedian")), "size": _text(r.get("size")),
            "picked": r.get("qualifiesLong") is True}
           for r in rows if str(r.get("resultDate") or "") >= since]
    return sorted(out, key=lambda r: (r["result_date"] or "", r["surprise_rank"] or 0), reverse=True)


def market(nifty: pd.DataFrame | None) -> dict | None:
    """Nifty's last close against its 200-day average (None when too little data)."""
    if nifty is None or len(nifty) < MARKET_DAYS:
        return None
    close = nifty["Close"].astype(float)
    avg = float(close.tail(MARKET_DAYS).mean())
    last = float(close.iloc[-1])
    return {"date": _day(close.index[-1]), "nifty": round(last, 2), "avg200": round(avg, 2), "up": bool(last > avg)}


def _plain(block: dict) -> dict:
    net, over = block["after_charges"], block["over_nifty"]
    return {"n": int(net["n"]), "win_pct": net["win_pct"], "net": net["mean"], "over_nifty": over["mean"],
            "over_nifty_lo": over["mean_lo"], "over_nifty_hi": over["mean_hi"]}


def long_evidence(path: Path) -> dict | None:
    """The 2008-2025 test in a few plain numbers; None before research_pead_long.py has run."""
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
        return {"first": doc.get("first"), "last": doc.get("last"),
                **{k: _plain(doc[v]) for k, v in LONG_KEYS.items() if v in doc}}
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f"precompute_ui_pead: long test not read ({type(exc).__name__})", file=sys.stderr)
        return None


def _read_prices(path: Path) -> pd.DataFrame | None:
    try:
        df = pd.read_csv(path, index_col=0, parse_dates=True)
        return df.sort_index() if {"Open", "Close"} <= set(df.columns) else None
    except (OSError, ValueError):
        return None


def _read_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _recent_evidence(root: Path) -> dict | None:
    doc = _read_json(root / "ui_compare.json", {})
    return next((s.get("evidence") for s in doc.get("strategies", []) if s.get("id") == "pead"), None)


def _signals(root: Path) -> list[dict]:
    try:
        return pd.read_csv(root / "pead_data" / "live_signals.csv").to_dict("records")
    except (OSError, ValueError, pd.errors.EmptyDataError):
        return []                                   # an empty file means no picks


def build(root: Path = ROOT, today: date | None = None) -> dict:
    today = today or datetime.now(IST).date()
    nifty = _read_prices(root / "data" / "nse_bse" / "^NSEI.csv")
    prices_as_of = nifty.index[-1].date() if nifty is not None and len(nifty) else None
    last_day = max(prices_as_of, _last_weekday(today)) if prices_as_of else _last_weekday(today)
    picks = [pick_status(s, _read_prices(root / "data" / "nse_bse" / f"{s['ticker']}.csv"), last_day)
             for s in _signals(root)]
    rows = _read_json(root / "pead_screener.json", [])
    since = (pd.Timestamp(today) - pd.Timedelta(days=RECENT_DAYS)).strftime("%Y-%m-%d")
    return {"version": VERSION, "generated_at": datetime.now(IST).isoformat(timespec="seconds"),
            "prices_as_of": str(prices_as_of) if prices_as_of else None, "hold_days": HOLD_DAYS,
            "picks": sorted(picks, key=lambda p: p["result_date"], reverse=True),
            "funnel": funnel(rows, since), "recent_results": recent_results(rows, since), "market": market(nifty),
            "evidence": {"recent": _recent_evidence(root), "long": long_evidence(root / "pead_long_research.json")}}


def main() -> int:
    doc = build()
    _atomic_write(ROOT / OUT_NAME, doc)
    counts = pd.Series([p["status"] for p in doc["picks"]]).value_counts().to_dict() if doc["picks"] else {}
    print(f"precompute_ui_pead: {len(doc['picks'])} picks {counts}, {len(doc['recent_results'])} recent results")
    return 0


if __name__ == "__main__":
    sys.exit(main())
