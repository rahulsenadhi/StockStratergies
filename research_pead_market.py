"""Should PEAD buy only when Nifty is above its 200-day average? (checked 2 Dec 2026)

Two data sets:
  * long test (data/pead_long_events.csv from research_pead_long.py, 2008-2025): live-like results
    (top 10% price reaction, open at or above the close before, liquid), split by era and market state;
  * exact live rule (pead_trades.csv, 2021-2026), split by Nifty vs its 200-day average on the result day.

A filter is only worth a rule when it helps in every era. Writes pead_market_research.json.
Run by hand: .venv/Scripts/python research_pead_market.py
"""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent
ERAS = [(2008, 2014), (2015, 2020), (2021, 2025)]
AVG_DAYS = 200


def _stats(net: pd.Series, over: pd.Series | None = None) -> dict:
    out = {"n": int(len(net)), "avg": round(float(net.mean()), 2) if len(net) else None,
           "win_pct": round(float((net > 0).mean() * 100), 1) if len(net) else None}
    if over is not None:
        out["over_nifty"] = round(float(over.mean()), 2) if len(over) else None
    return out


def long_by_era(path: Path) -> dict:
    e = pd.read_csv(path, parse_dates=["day"])
    live = e[(e["reaction"] >= e["top_cut"]) & e["open_ok"] & e["liquid"]]
    out = {}
    for lo, hi in ERAS:
        era = live[live["day"].dt.year.between(lo, hi)]
        out[f"{lo}-{hi}"] = {state: _stats(g["net"], g["over_nifty"])
                             for state, g in (("market_up", era[era["market_up"]]),
                                              ("market_down", era[~era["market_up"]]))}
    return out


def live_rule(trades_path: Path, nifty_path: Path) -> dict:
    t = pd.read_csv(trades_path, parse_dates=["result_date"])
    close = pd.read_csv(nifty_path, index_col=0, parse_dates=True)["Close"].astype(float).sort_index()
    up = close > close.rolling(AVG_DAYS).mean()
    t["market_up"] = [bool(up.loc[:d].iloc[-1]) if len(up.loc[:d]) else False for d in t["result_date"]]
    return {"market_up": _stats(t.loc[t["market_up"], "return_pct"]),
            "market_down": _stats(t.loc[~t["market_up"], "return_pct"])}


def main() -> int:
    eras = long_by_era(ROOT / "data" / "pead_long_events.csv")
    rule = live_rule(ROOT / "pead_trades.csv", ROOT / "data" / "nse_bse" / "^NSEI.csv")
    held = all((v["market_up"]["over_nifty"] or 0) > (v["market_down"]["over_nifty"] or 0) for v in eras.values())
    doc = {"long_by_era": eras, "live_rule": rule, "holds_every_era": held,
           "decision": "rule" if held else "information only - not a buy rule"}
    (ROOT / "pead_market_research.json").write_text(json.dumps(doc, indent=1), encoding="utf-8")
    print(json.dumps(doc, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
