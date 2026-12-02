"""When each NSE company filed its quarterly results, since 2008 (for a longer PEAD test).

  .venv/Scripts/python.exe research_nse_results.py      # download into data/nse_results/, print a summary

Source: NSE's results-filing list (api/corporates-financial-results, period=Quarterly), one month per
request, saved as data/nse_results/YYYY-MM.json (a saved month is not fetched again, except the current
one). events() keeps one event per company and quarter: the earliest filing (standalone or
consolidated), with its time. reaction_day() is the first trading day the market could react: the filing
day if it came before 15:30 India time, else the next trading day.
"""
from __future__ import annotations

import json
import sys
import time
from datetime import date, datetime, time as dtime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent
FOLDER = ROOT / "data" / "nse_results"
API = "https://www.nseindia.com/api/corporates-financial-results"
FIRST_MONTH = date(2008, 1, 1)
SPACING_SECONDS = 2.0
MARKET_CLOSE = dtime(15, 30)
QUARTER_DAYS = (80, 100)


def _when(v) -> datetime | None:
    s = str(v or "").strip()
    for fmt in ("%d-%b-%Y %H:%M:%S", "%d-%b-%Y %H:%M", "%d-%b-%Y"):
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            continue
    return None


def events(rows: list[dict]) -> list[dict]:
    best: dict[tuple[str, str], datetime] = {}
    for r in rows:
        sym = str(r.get("symbol") or "").strip()
        filed = _when(r.get("broadCastDate")) or _when(r.get("filingDate"))
        a, b = _when(r.get("fromDate")), _when(r.get("toDate"))
        if not sym or filed is None or a is None or b is None:
            continue
        if not QUARTER_DAYS[0] <= (b - a).days + 1 <= QUARTER_DAYS[1]:
            continue
        key = (sym, b.date().isoformat())
        if key not in best or filed < best[key]:
            best[key] = filed
    return [{"symbol": s, "filed": f, "quarter_end": q} for (s, q), f in sorted(best.items())]


def reaction_day(filed: datetime, trading_days: list[str]) -> str | None:
    """First trading day (YYYY-MM-DD, sorted list) on which the price can react to the filing."""
    day = filed.date().isoformat()
    same_day_ok = filed.time() < MARKET_CLOSE
    for d in trading_days:
        if d > day or (d == day and same_day_ok):
            return d
    return None


def _months(today: date) -> list[tuple[str, date, date]]:
    out, d = [], FIRST_MONTH
    while d <= today:
        nxt = date(d.year + (d.month == 12), d.month % 12 + 1, 1)
        out.append((d.strftime("%Y-%m"), d, min(nxt - timedelta(days=1), today)))
        d = nxt
    return out


def download(today: date | None = None) -> int:
    import requests
    from core.nse_announce import _HEADERS
    today = today or date.today()
    FOLDER.mkdir(parents=True, exist_ok=True)
    session = requests.Session()
    session.headers.update(_HEADERS)
    session.get("https://www.nseindia.com", timeout=30)
    fetched = 0
    for name, a, b in _months(today):
        path = FOLDER / f"{name}.json"
        if path.exists() and b < today:
            continue
        for attempt in range(3):
            try:
                time.sleep(SPACING_SECONDS)
                r = session.get(API, params={"index": "equities", "period": "Quarterly",
                                             "from_date": a.strftime("%d-%m-%Y"), "to_date": b.strftime("%d-%m-%Y")},
                                timeout=60)
                r.raise_for_status()
                path.write_text(json.dumps(r.json()), encoding="utf-8")
                fetched += 1
                break
            except Exception as exc:
                print(f"{name} try {attempt + 1}: {str(exc)[:100]}", file=sys.stderr)
                session.get("https://www.nseindia.com", timeout=30)
    return fetched


def load_events() -> list[dict]:
    rows = []
    for p in sorted(FOLDER.glob("*.json")):
        data = json.loads(p.read_text(encoding="utf-8"))
        rows += data if isinstance(data, list) else data.get("data", [])
    return events(rows)


def main() -> int:
    n = download()
    ev = load_events()
    years: dict[int, int] = {}
    for e in ev:
        years[e["filed"].year] = years.get(e["filed"].year, 0) + 1
    print(f"fetched {n} months; {len(ev)} company-quarters from {len({e['symbol'] for e in ev})} companies")
    print(dict(sorted(years.items())))
    return 0


if __name__ == "__main__":
    sys.exit(main())
