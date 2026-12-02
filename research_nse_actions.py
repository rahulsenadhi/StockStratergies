"""NSE bonuses and splits since 2005, as price factors for adjusting old prices.

  .venv/Scripts/python.exe research_nse_actions.py      # download into data/nse_actions/, print a summary

Source: NSE's corporate-action list (api/corporates-corporateActions), one quarter per request, saved
as data/nse_actions/YYYY-Qn.json (a saved quarter is not fetched again, except the current one).
factor(subject) reads the price factor from NSE's text: "Bonus a:b" -> b / (a + b); "Face Value Split
From Rs X To Rs Y" -> Y / X; "Consolidation ... From Rs X To Rs Y" -> Y / X. Dividends, rights and
other actions -> None (not adjusted). Prices before the ex-date are multiplied by the factor.
"""
from __future__ import annotations

import json
import re
import sys
import time
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
FOLDER = ROOT / "data" / "nse_actions"
API = "https://www.nseindia.com/api/corporates-corporateActions?index=equities&from_date={a}&to_date={b}"
FIRST_YEAR = 2005
SPACING_SECONDS = 2.0

_BONUS = re.compile(r"bonus\s*(\d+(?:\.\d+)?)\s*:\s*(\d+(?:\.\d+)?)", re.I)
_FROM_TO = re.compile(r"from\s*r[se]\.?\s*(\d+(?:\.\d+)?)\s*/?-?.*?to\s*r[se]\.?\s*(\d+(?:\.\d+)?)", re.I)


def factor(subject: str) -> float | None:
    s = subject or ""
    m = _BONUS.search(s)
    if m:
        new, held = float(m.group(1)), float(m.group(2))
        return held / (new + held) if new > 0 and held > 0 else None
    low = s.lower()
    if "split" in low or "sub-division" in low or "consolidat" in low:
        m = _FROM_TO.search(s)
        if m:
            old, new = float(m.group(1)), float(m.group(2))
            return new / old if old > 0 and new > 0 and old != new else None
    return None


def actions(rows: list[dict]) -> dict[str, list[tuple[str, float]]]:
    out: dict[str, list[tuple[str, float]]] = {}
    for r in rows:
        f = factor(r.get("subject", ""))
        try:
            ex = datetime.strptime(str(r.get("exDate", "")).strip(), "%d-%b-%Y").date().isoformat()
        except ValueError:
            continue
        sym = str(r.get("symbol", "")).strip()
        if f is None or not sym:
            continue
        if (ex, f) not in out.get(sym, []):
            out.setdefault(sym, []).append((ex, f))
    return {k: sorted(v) for k, v in out.items()}


def _quarters(today: date) -> list[tuple[str, date, date]]:
    out = []
    for y in range(FIRST_YEAR, today.year + 1):
        for q, (m1, m2, d2) in enumerate([(1, 3, 31), (4, 6, 30), (7, 9, 30), (10, 12, 31)], start=1):
            a, b = date(y, m1, 1), date(y, m2, d2)
            if a <= today:
                out.append((f"{y}-Q{q}", a, min(b, today)))
    return out


def download(today: date | None = None) -> list[dict]:
    import requests
    from core.nse_announce import _HEADERS
    today = today or date.today()
    FOLDER.mkdir(parents=True, exist_ok=True)
    session = requests.Session()
    session.headers.update(_HEADERS)
    session.get("https://www.nseindia.com", timeout=30)
    rows = []
    for name, a, b in _quarters(today):
        path = FOLDER / f"{name}.json"
        if not path.exists() or b >= today:
            for attempt in range(3):
                try:
                    time.sleep(SPACING_SECONDS)
                    r = session.get(API.format(a=a.strftime("%d-%m-%Y"), b=b.strftime("%d-%m-%Y")), timeout=60)
                    r.raise_for_status()
                    path.write_text(json.dumps(r.json()), encoding="utf-8")
                    break
                except Exception as exc:
                    print(f"{name} try {attempt + 1}: {str(exc)[:100]}", file=sys.stderr)
                    session.get("https://www.nseindia.com", timeout=30)
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            rows += data if isinstance(data, list) else data.get("data", [])
    return rows


def load() -> dict[str, list[tuple[str, float]]]:
    rows = []
    for p in sorted(FOLDER.glob("*.json")):
        data = json.loads(p.read_text(encoding="utf-8"))
        rows += data if isinstance(data, list) else data.get("data", [])
    return actions(rows)


def main() -> int:
    rows = download()
    acts = actions(rows)
    print(f"{len(rows)} NSE corporate actions, {sum(map(len, acts.values()))} bonuses/splits in {len(acts)} stocks")
    for sym in ("TCS", "INFY", "RELIANCE"):
        print(sym, acts.get(sym))
    return 0


if __name__ == "__main__":
    sys.exit(main())
