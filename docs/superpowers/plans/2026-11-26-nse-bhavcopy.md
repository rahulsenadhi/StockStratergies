# NSE bhavcopy gap-fill Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans. Steps use checkbox (`- [ ]`) syntax.

**Goal:** Fill missing recent days and confirmed split/bonus adjustments in `data/nse_bse/*.NS.csv` from NSE's daily bhavcopy.
**Spec:** `docs/superpowers/specs/2026-11-26-nse-bhavcopy-design.md`
**Tech:** Python (`requests`, pandas), pytest. No new libraries.

## Global Constraints

- Price files keep their format `Date,Open,High,Low,Close,Volume` (atomic write).
- Rescale only when `PrvsClsgPric` / saved previous close is outside 0.97–1.03; never on a price jump alone.
- Gaps older than 30 calendar days are reported, not filled. `.BO` files and `^NSEI` are untouched.
- Network: ≥ 1 s between requests, timeout 30 s; 404 = holiday (remembered); any failure is reported, never raised to the caller.
- Tests use fake fetchers and temp folders; no live requests.

## Review Focus

1. Holiday inside a gap (404) → skipped, later days still filled. Test in Task 1.
2. A real crash (no corporate action, `PrvsClsgPric` matches) → no rescale in repair. Test in Task 2.
3. Day already saved (Yahoo caught up) → not duplicated or changed. Test in Task 1.
4. Symbol absent from a day's file (suspended) → that day skipped for it. Test in Task 1.
5. NSE unreachable → update continues; summary says so. Test in Task 2.

---

### Task 1: `core/bhavcopy.py`

**Interfaces:**
- `URL = 'https://nsearchives.nseindia.com/content/cm/BhavCopy_NSE_CM_0_0_0_{ymd}_F_0000.csv.zip'`; `SERIES = ('EQ','BE','BZ','SM','ST')`.
- `parse(csv_text: str) -> pd.DataFrame` indexed by `TckrSymb`, columns `Open, High, Low, Close, Volume, PrevClose`; equity series only; first row per symbol.
- `class DayFiles(folder: Path, fetch: Callable[[str], bytes | None])` with `.get(day: date) -> pd.DataFrame | None` — reads `folder/YYYYMMDD.csv` or `YYYYMMDD.holiday`; otherwise calls `fetch(url)` (None = 404 → writes `.holiday`), unzips, saves csv.
- `fill_file(path: Path, symbol: str, days: list[tuple[date, pd.DataFrame]]) -> dict` → `{'added': int, 'factor': float | None, 'skipped_days': int}`; for each day after the last saved date: skip if the symbol is missing; if `PrvsClsgPric / last saved Close` is outside 0.97–1.03, rescale earlier rows by that ratio (prices ×, volume ÷) and record `factor` (product); append the row. Atomic write.
- `rescale_before(df: pd.DataFrame, day: date, factor: float) -> pd.DataFrame`.

- [ ] Tests (`tests/test_bhavcopy.py`): `test_parse_keeps_equity_series`, `test_day_files_cache_and_holiday`, `test_fill_appends_missing_days`, `test_fill_skips_holiday_and_missing_symbol`, `test_fill_rescales_on_confirmed_split`, `test_fill_ignores_dividend_sized_gap`, `test_fill_leaves_saved_days_alone`. Run → fail; implement; run → pass; commit `feat(prices): NSE bhavcopy parsing and gap fill`.

### Task 2: `nse_bhavcopy_fill.py`

**Interfaces:**
- `http_fetch(url: str) -> bytes | None` (browser-like headers, 1 s spacing, 404 → None, other errors raise).
- `fill_behind(folder: Path, last_day: date, files: DayFiles, max_gap_days: int = 30, symbols: list[str] | None = None) -> dict` → `{'filled': {sym: added}, 'adjusted': {sym: factor}, 'too_old': [sym], 'error': str | None}`; candidate days = weekdays from last saved+1 to `last_day` (holidays drop out via 404).
- `repair(folder: Path, files: DayFiles, jump: float = 0.4) -> dict` → `{'fixed': {sym: [date, factor]}, 'unconfirmed': [...]}`.
- `main(argv) -> int` (`--repair`, `--symbols`), always exit 0, plain summary line.
- [ ] Tests (`tests/test_nse_bhavcopy_fill.py`): `test_fill_behind_only_late_nse_files`, `test_too_old_gap_reported`, `test_network_failure_is_reported`, `test_repair_confirms_split_and_leaves_crash`. Run → fail; implement; pass; commit `feat(prices): fill late NSE price files from bhavcopy`.

### Task 3: Wire in and run

- [ ] Momentum: `master_dashboard._PIPELINES['Momentum']` and `web/lib/desk/update-steps.ts` insert `nse_bhavcopy_fill.py` right after `nse_bse_downloader.py`; `refresh_data.bat` after the NSE/BSE download; update parity/order tests.
- [ ] `portfolio_monitor.refresh_behind`: after the Yahoo refresh, holdings still behind Nifty in `data/nse_bse` get `fill_behind(..., symbols=[...])`; problems printed. Test with fakes.
- [ ] Real run: `nse_bhavcopy_fill.py` then `--repair`; record filled/adjusted counts; spot-check SILVERTUC and MAHLOG; then `convert_to_parquet.py --sync nse_bse`; holdings check. Full pytest + vitest + tsc; handoff; commit.
