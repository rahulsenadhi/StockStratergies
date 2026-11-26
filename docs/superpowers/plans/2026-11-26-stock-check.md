# Stock check Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans. Steps use checkbox (`- [ ]`) syntax.

**Goal:** `ui_stock_check.json` from Python and a `/stock-check` desk page showing three evidence-weighted scores and the checklist per stock.

**Architecture:** `core/stock_check.py` = pure check functions (history snapshot + price frame → outcomes). `precompute_stock_check.py` = loads candidates, prices, newest snapshot, research verdicts; computes industry medians, weights and scores; writes JSON. Web: loader + text module, server page with URL search/filter, nav item.

**Tech Stack:** Python (.venv), pandas; Next.js app in `web/` (read `web/AGENTS.md` and the relevant `node_modules/next/dist/docs` page first), Vitest.

**Spec:** `docs/superpowers/specs/2026-11-26-stock-check-design.md`

## Global Constraints

- Python owns calculations; the page only reads `ui_stock_check.json` (version 1) via `loadVersionedJson`.
- Plain words on the page; "unknown" never counted as pass or fail; no strategy changes.
- Weights: 2 = research verdict "Helped" in any strategy; 0 = "Did not help" in every strategy that judged it; else 1.
- Score bands: < 45 low, 45-55 middle, > 55 high. Group score unknown when no known weighted checks.

## Review Focus

1. Stock with prices but no saved reports → all report checks unknown, trend checks still computed. Test in Task 1.
2. Bank (financing_profit rows) → low-debt check unknown, not fail. Test in Task 1.
3. Missing `factor_research.json` → every weight 1, evidence "not_researched". Test in Task 2.
4. Search text with regex characters (`M&M`, `(`) → plain substring match. Test in Task 3.
5. Missing/old-version JSON → page shows the not-ready message, no crash. Test in Task 3.

---

### Task 1: Check functions

**Files:** Create `core/stock_check.py`, `tests/test_stock_check.py`.

**Interfaces (produces):**
- `@dataclass Check: key: str; group: str; label: str; outcome: str; value: str | None`
- `report_checks(history: HistorySnapshot, close: float | None, *, price_at: Callable[[str], float | None]) -> list[Check]`:
  - group `strength`: the 9 `factor_checks.CHECKS`; `quality_count` (high → pass, low → fail, middle/unknown → unknown); `ttm_sales_grew`, `ttm_profit_grew` (sum of the latest 4 quarters vs the 4 before; needs 8 quarter ends each 3 months apart; banks use `revenue`); `roe_15` (latest annual `ratios.roe` ≥ 15); `low_debt` (latest `borrowings` or `borrowing` ≤ 0.5 × (`equity_capital` + `reserves`); financial → unknown); `net_cash_positive` (latest annual `net_cash_flow` > 0).
  - group `ownership`: `funds_buying` (fiis + diis latest quarter > previous quarter); `promoter_steady` (promoters latest ≥ previous − 0.5).
  - group `value`: `makes_profit` (latest annual net_profit > 0); `pe_below_own_median` (close / latest annual EPS below the median of `price_at(period_end) / EPS` over the up to 5 previous annual period ends with EPS > 0; needs ≥ 3 values; loss-making → fail).
- `price_checks(prices: pd.DataFrame, nifty: pd.Series) -> list[Check]` — group `trend`: `above_short` (close > SMA20 and > SMA50), `above_long` (close > SMA100 and > SMA200), `near_high` (close ≥ 0.9 × 252-day high), `beats_nifty_6m` (126-bar return > Nifty's over the same dates). Unknown when too few bars.

- [ ] Step 1: failing tests (synthetic rows/frames, exact outcomes): `test_quarterly_ttm_growth`, `test_roe_and_low_debt`, `test_bank_low_debt_unknown`, `test_no_history_report_checks_unknown`, `test_ownership_checks`, `test_pe_below_own_median`, `test_price_trend_checks`, `test_short_price_history_unknown`.
- [ ] Step 2: `.venv/Scripts/python.exe -m pytest tests/test_stock_check.py -q -p no:cacheprovider` → fail.
- [ ] Step 3: implement. Step 4: rerun → pass. Step 5: commit `feat(stock-check): check functions`.

### Task 2: Precompute

**Files:** Create `precompute_stock_check.py`, `tests/test_precompute_stock_check.py`; modify `.gitignore` (`/ui_stock_check.json`).

**Interfaces:**
- `candidates(root: Path) -> dict[str, list[str]]` symbol → tags among `'Momentum setup: <Signal>'`, `'Monthly top 5'`, `'IPO signal'`, `'PEAD signal'`, `'Holding'` (Momentum tickers without a suffix get `.NS`; missing files add nothing).
- `weights(research: dict | None) -> dict[str, tuple[int, str]]` check key → (weight, evidence), evidence 'helped' | 'did_not_help' | 'not_proven' | 'not_researched'; `pe_below_own_median` and `pe_cheapest_third_industry` use research key `pe`.
- `add_industry_checks(rows: list[dict]) -> None` — appends `sales_above_industry`, `profit_above_industry` (strength) and `pe_cheapest_third_industry` (value): industry = the most specific sector tag with ≥ 5 companies.
- `score(checks: list[dict], group: str) -> int | None` = round(100 × Σw·pass / Σw·known); `band(score) -> str | None`.
- `build(root: Path, history_root: Path, snapshot_id: str) -> dict` → `{'version': 1, 'generated_at', 'snapshot_id', 'prices_as_of', 'research_generated_at', 'not_available': [...], 'rows': [{'symbol', 'name', 'industry', 'tags', 'close', 'scores': {'strength', 'value', 'trend'}, 'bands', 'pass_pct', 'passed', 'failed', 'checks': [{'key', 'group', 'label', 'outcome', 'value', 'weight', 'evidence'}]}]}`; tagged rows first (strength score desc), then the rest by symbol.
- `main(argv=None) -> int`: newest snapshot (`research_factors.newest_snapshot`); atomic write; no snapshot → plain message, exit 0, nothing written.
- [ ] Step 1: failing tests (temp root: history via `save_company` + `create_snapshot`, tiny price CSVs in `data/nse_bse`, signal CSVs): `test_weights_from_research`, `test_weights_without_research`, `test_score_and_band`, `test_candidates_tags`, `test_build_writes_rows_with_tags_first`.
- [ ] Steps 2-4: fail → implement → pass. Step 5: real run; record time and row count. Step 6: commit `feat(stock-check): precompute ui_stock_check.json`.

### Task 3: Web page

**Files:** Create `web/lib/desk/stock-check.ts` (loader, types, `filterRows(rows, {q, view}, limit)`), `web/lib/desk/stock-check-text.ts`, `web/app/stock-check/page.tsx`, `web/components/desk/stock-check/*.tsx`, `web/tests/desk-stock-check.test.ts`; modify `web/lib/desk/nav.ts` (EVALUATE: `{ label: "Stock check", icon: "ClipboardCheck", href: "/stock-check" }`) and `web/tests/desk-nav.test.ts`.
- Page: server component; `searchParams` `q`, `view` ('candidates' default | 'holdings' | 'all'), `symbol`; header with snapshot and price dates; filter links; GET search form; dense table (stock, tags, three scores with bands, pass %, passed/failed counts), at most 200 rows; the selected `symbol` shows the grouped checklist with evidence tags and the "Not available" list.
- [ ] Step 1: failing Vitest: loader missing/old version → null; `filterRows` case-insensitive, regex-safe (`M&M`, `(`); view filters; limit.
- [ ] Steps 2-4 with `npx vitest run tests/desk-stock-check.test.ts tests/desk-nav.test.ts`, `npx tsc --noEmit`, eslint on changed files. Step 5: commit `feat(web): Stock check page`.

### Task 4: Wire into updates, real check, review

- [ ] Add `precompute_stock_check.py` after `precompute_ui_home.py` (Python `_PRECOMPUTE_FOR`, TS `UPDATE_STEPS`, `refresh_data.bat`) if the real run takes ≤ 60 s, else Momentum list only; update order tests.
- [ ] Full pytest, full vitest, tsc; run the app and load `/stock-check` once.
- [ ] One fresh review of projects 2 and 3 together; fix Critical/Important; handoff + ledger; commit.
