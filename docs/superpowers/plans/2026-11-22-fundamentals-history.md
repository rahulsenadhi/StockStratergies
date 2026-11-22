# Fundamentals History Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Preserve the user's inline execution preference; one fresh review at the end. Steps use checkbox syntax for tracking.

**Goal:** Collect company reports from Screener, preserve observations and revisions, and expose dated history for later factor research.

**Architecture:** A strict HTML parser feeds a transactional SQLite store under ignored `data/fundamentals/`. A single Python worker downloads slowly and resumes from durable status; existing update paths launch a bounded background batch. Research reads through a read-only dated API, with the limits of reconstructed history attached.

**Tech Stack:** Existing Python environment, requests, lxml, pandas; standard-library sqlite3, gzip and subprocess. Existing Next.js update step list only; no new UI or dependencies.

**Spec:** `docs/superpowers/specs/2026-11-15-fundamentals-history-design.md`

**Revision 2026-11-22:** User requested a stronger plan. Keep the selected source and project boundary;
add a representative pilot, explicit historical-data modes, input-readiness checks, issuer/period
validation and repeatable snapshots. A fresh builder check identified basis consistency, identity,
period duration and reparse semantics; all are resolved below. No product implementation yet.

## Delivery order and acceptance

1. Task 0 checks source feasibility. Tasks 1–3 build enough to collect and validate a small pilot.
2. Task 5's input-readiness and comparison report validates that pilot **before** enabling Task 4's
   automatic launcher or running the full download. Documentation can be finished after integration.
3. Download historical strategy tickers first, then the remaining universe. Missing records stay
   visible; do not claim complete research coverage just because the downloader finished.
4. Recheck quality on refresh; the last validated dataset remains usable if new pages fail checks.

This ordering is intentional: discover whether the source supports the desired research before
spending hours collecting it. No new source integration, factor scores or trading changes are added.

## Global constraints

- Stay on `redesign/nextjs-desk`; preserve unrelated changes. No push or merge.
- No factor scores, research, new pages, strategy changes or portfolio writes.
- No change to protected files/functions or checksum baselines. Existing `core/fundamentals.py` and `core/piotroski.py` remain unchanged.
- Only public company pages, no login or restricted quarter-source endpoints. One request at least every 3 seconds, including retries and redirects. Stop on 403/429.
- No new Python libraries. Keep user-facing output in plain words.
- Market/fetch calendar dates use India time; injected clocks in tests. Do not use the PC date.
- Read `web/AGENTS.md` and relevant installed Next.js documentation before any web implementation.
- Root `/portfolio/` remains ignored; web source folders named portfolio remain tracked.
- All automated tests use fixtures, fake HTTP, temporary data roots and clocks. No live requests or real holdings writes.

## Review focus

1. Restated/newly discovered/reparsed values: observed mode never backdates them; estimated mode is explicit and frozen snapshots remain reproducible (Task 2).
2. Issuer, basis, units and period duration: redirects, sparse tables, counts and fiscal transitions cannot silently contaminate cross-table or cross-year inputs (Tasks 1–2 and 5).
3. Concurrent/crashed runs: one worker, durable commits, safe resume and no automatic lock deletion based on age (Tasks 2–3).
4. HTTP block or malformed success response: stop requests on 403/429; reject login/challenge HTML and retain previous valid data (Tasks 1 and 3).
5. Slow/failed optional work: all strategy/holdings updates still complete; repeated update paths must not create overlapping workers (Task 4).

## Builder decisions

- SQLite is an implementation choice, not a new dependency. `history.sqlite3` contains observations, page metadata, company status and run summaries. Raw HTML lives in content-addressed `raw/<sha256>.html.gz` files written atomically before DB commit; orphan raw files are harmless.
- Each observation records stable issuer ID, repository symbol/alias, table, raw/canonical item label, period end and original period label, period kind/duration evidence, basis, nullable value, unit, estimated availability, collected_at, extracted_at, observed_from, estimated_from, bootstrap flag and raw-page digest. Store parser/schema/availability-policy versions and extraction-generation ID. Identity includes basis and period classification; revisions append and unchanged repeats do not.
- The first validated company download under an extraction generation is its bootstrap. `observed_from = max(estimated_available_from, IST date of max(collected_at, extracted_at) + 1 day)` for every value. In estimated mode, bootstrap rows may use lag-based dates; subsequent new rows/revisions use observed_from. A parser correction/newly recovered field starts a new extraction generation, never overwrites prior observations; backdating requires an explicitly new estimated snapshot. An unchanged reparse is not a source revision. Preserve explicit null observations, but do not infer withdrawal merely because an old period has rolled off the source page.
- `as_of` requires `mode="observed"` or `mode="estimated"` and a frozen `snapshot_id`. It selects the latest eligible observation in that snapshot and then consolidated per table/period when present, otherwise standalone; an optional explicit basis selects only that basis. It never fills individual missing fields from another basis. Return basis/period metadata and compatibility flags. Input-readiness checks reject mismatches across tables AND years, even when each individual row is valid.
- Estimates are not true filing dates. Bootstrap data can contain restatements, late filings and survivorship bias; do not call that bias small or guarantee no look-ahead. Attach explicit limitations to every history result. Today's sector/industry and face value stay in dated metadata, not historical factor inputs.
- The default rolling batch is 300 companies older than 30 days, oldest first, capped at 20 minutes and checked before each request/retry. Schedule never-fetched historical strategy names first, then other never-fetched names, then stale names; delayed failures cannot starve these queues. At most one automatic batch starts per IST date, reserved under the worker lock; manual `--full`/resume can continue explicitly. Full collection requires a passed pilot report. Fallback page requests make the original 2.5-hour estimate a lower bound, not a promise.
- Add `precompute_fundamentals.py` as a fast launcher in update lists. It starts the worker with the same Python executable, redirected file output and no visible Windows window. This meets the design's background/nonblocking requirement while preserving the existing script-only Streamlit list format.
- A held OS file lock (`msvcrt` on Windows; `fcntl` elsewhere) serializes workers for their whole run, including network waits. SQLite transactions remain short. Persist 403/429 cooldowns (at least 24 hours, or longer Retry-After) so later update clicks do not immediately retry a blocked service.

## Task 0: Establish source and input feasibility

**Files:** Create `docs/fundamentals-history-sources.md` (extended by later tasks); pilot artifacts stay under ignored `data/fundamentals/`.

- [ ] Inventory a representative 20-company sample from saved universe/trade files: cover consolidated, standalone-only, bank, other financial company, recent IPO, short consolidated history, BSE-only, encoded symbol, and at least one visible reporting-period/corporate-action discontinuity. Categories may overlap; record the actual selected list and reason, not just a large-cap sample.
- [ ] Inspect public company tables and make an input matrix: source row, unit, accounting basis, period coverage, and `present / missing / ambiguous / incompatible` for sales/profit growth, ROE, debt, historical P/B and the nine existing Piotroski input groups. Consult `core/piotroski.py` as an input contract, without modifying it. Do not compute scores or invent substitute fields.
- [ ] Record whether both shareholding views are retrievable under the allowed company-page-only scope. Limited coverage is an explicit outcome, not a reason to fetch disallowed paths.
- [ ] Resolve accessible field semantics before parser implementation. Missing detail narrows declared coverage; it does not silently expand scope into paid data, exchange APIs or synthetic historical inputs.

**Pilot gate after Tasks 1–3:** run this saved sample through the actual collector. Inspect every parsed financial table in the sample against archived HTML, with no unexplained identity/unit/alignment errors; unavailable fields may remain unavailable. Task 5 produces the quality report and records a `pilot_validated` marker tied to parser/policy versions and sample digests. Full/automatic runs remain disabled without that marker. A parser/policy change invalidates the marker until the fixtures/pilot are rechecked; re-use saved raw data without network where possible.

## Task 1: Parse and date company reports

**Files:** Create `core/screener_history.py`, `tests/test_screener_history.py`, `tests/fixtures/screener/` and `docs/fundamentals-history-sources.md`.

**Interfaces:**
- `estimated_available_from(table: str, period_end: date, *, filing_class: str, evidence: str) -> date`; filing class is annual/quarterly/half_year/shareholding/unknown; unknown or unsupported evidence uses the conservative 123-day fallback. The parsed row also retains the evidence and policy version.
- `parse_company_page(html: str, symbol: str, source_url: str, fetched_at: datetime) -> ParsedCompanyPage`.
- `ParsedCompanyPage` contains displayed company identity/exchange IDs, actual basis, normalized rows with period evidence, source URL, sector/industry/face-value facts, annual-period count and explicit table coverage. Raises `ParseError` on malformed/ambiguous financial data. Separate unknown-but-well-formed rows from malformed structure: preserve raw labels/unit evidence and exclude unsupported rows from factor readiness rather than dropping useful reports.
- Table names: `profit_loss`, `balance_sheet`, `cash_flow`, `ratios`, `quarters`, `shareholding_quarterly`, `shareholding_yearly`.

- [ ] Save a small set of public company-page fixtures: established consolidated, standalone-only, short-history company, bank, both shareholding views. Inspect actual HTML for both shareholding views; if the second view requires a non-company endpoint, record that missing coverage instead of fetching an unauthorized endpoint or fabricating years. Include minimal synthetic fixtures for malformed cases; record source URL/date for real fixtures.
- [ ] Write boundary tests with these assertions:

```python
assert estimated_available_from('profit_loss', date(2024, 3, 31), filing_class='annual', evidence='explicit_source') == date(2024, 8, 1)
assert estimated_available_from('quarters', date(2024, 6, 30), filing_class='quarterly', evidence='explicit_source') == date(2024, 8, 29)
assert estimated_available_from('quarters', date(2020, 3, 31), filing_class='quarterly', evidence='explicit_source') == date(2020, 8, 1)
assert estimated_available_from('quarters', date(2020, 6, 30), filing_class='quarterly', evidence='explicit_source') == date(2020, 9, 16)
assert estimated_available_from('shareholding_quarterly', date(2020, 3, 31), filing_class='shareholding', evidence='explicit_source') == date(2020, 5, 16)
```

- [ ] Add fixture assertions for known sales/profit values, percent/day/per-share/count units, blank versus zero, negative/comma numbers, non-March financial years, excluded TTM columns, ascending unique periods, separate annual/quarterly shareholding, and actual standalone basis after a redirect. Reject duplicate item keys, shifted cells, unparseable period headers, whole-page challenge/login responses and contradictory basis evidence. Well-formed unfamiliar units are retained as unsupported with raw evidence, never coerced. Explicitly empty sections may be absent with coverage notes; malformed present sections fail the company.
- [ ] Add fixtures for a September balance-sheet snapshot, half-year/irregular-length flow, fiscal-year transition and unknown duration. Preserve explicitly evidenced duration; mark inferred regular cadence as inferred, never as verified. An unsupported numeric row with unknown units is quarantined from normalized inputs with a reason, not coerced to crore. Tests distinguish a legitimate page with an unrelated login-only widget from a whole-page login/challenge response.
- [ ] Run `.venv/Scripts/python.exe -m pytest tests/test_screener_history.py -q -p no:cacheprovider --basetemp=.tmp-fundamentals-parser`; observe failure before implementation.
- [ ] Implement using lxml section/table selectors and strict header-to-cell alignment. Retain all displayed numeric rows with their labels and explicit units; never coerce missing values to zero. Validate total assets/liabilities where both exist with tolerance `max(1 crore, 0.1% of larger absolute total)`; report unavailable checks where not provided. Count annual P&L periods, excluding TTM, for fallback decisions.
- [ ] Document availability as max(base lag, next day after any applicable exceptional filing deadline). Base lags: annual 123 days, March quarterly 123, other quarterly 60, shareholding 30. Balance-sheet/cash-flow periods with unclear filing class use the conservative 123-day lag and an uncertainty flag; do not infer annual status from table name. June 2020 annual results also respect their 123-day base lag. Record verified SEBI references below; version every availability policy change.
- [ ] Re-run parser tests; expect all pass. Commit only Task 1 source, fixtures and source notes.

## Task 2: Durable observations and read-only dated access

**Files:** Create `core/fundamentals_store.py`, `core/fundamentals_writer.py`, `tests/test_fundamentals_store.py`; modify `.gitignore` to add `/data/fundamentals/`.

**Interfaces:**
- Writer: `save_company(root: Path, symbol: str, pages: list[ParsedCompanyPage], fetched_at: datetime) -> SaveResult` commits all requested pages together, returns inserted/revised/unchanged counts.
- Reader: `load(symbol: str, table: str | None = None, *, root: Path = DEFAULT_ROOT) -> pd.DataFrame` returns stored observations, explicitly including revisions.
- Writer: `create_snapshot(root: Path, *, mode: str, generation_id: str) -> str` commits an immutable manifest pinning observation IDs, issuer mappings, membership snapshot and parser/schema/availability-policy versions; returns snapshot ID. Only structurally/identity-validated observations enter a snapshot; the snapshot does **not** require the bulk-download pilot marker. This lets Task 5 assess a pilot snapshot before permitting bulk collection. Later writes are excluded, including later observations in the same generation.
- Reader: `as_of(symbol: str, on_date: date, *, mode: str, snapshot_id: str, basis: str | None = None, root: Path = DEFAULT_ROOT) -> HistorySnapshot`; snapshot has `rows`, `basis_by_period`, `period_metadata`, `limitations`, `coverage`, `mode`, `snapshot_id` (no unqualified current facts). Reject unsupported/mismatched modes or missing snapshot IDs; no implicit latest-dataset fallback.
- Reader: `coverage(*, root: Path = DEFAULT_ROOT) -> pd.DataFrame` reports symbols, tables, periods, basis, last success and missing sections.
- Missing store returns empty `load`/`coverage` results; `as_of` with an absent/unknown snapshot raises a useful error rather than fabricating a research result. Damaged stores raise an error. Read APIs never create files/directories and open SQLite with `mode=ro`.

- [ ] Write tests showing bootstrap value 100 usable at its estimated date only in explicit estimated mode and unavailable in observed mode until after collection/extraction; later 120 appears only after observation; a third return to 100 is retained. Assert prior snapshots/dates return prior answers. Test same-day ordering, snapshot-mode mismatch, and repeat-download idempotence.
- [ ] Test later-discovered old periods and a newly added basis are not backdated; a null revision hides an old value; consolidated preference applies to whole table/period; a missing consolidated field remains missing. Include a company whose first download occurs on a different day from another company.
- [ ] Test a parser correction/new field extracted from an old archive: original collection timestamp survives, extraction timestamp advances, observed mode excludes it until after extraction, and old snapshots remain byte-for-byte repeatable offline. Test disappearing old columns retain history while an explicit blank is recorded. Canonical item remapping must be versioned rather than silently merging two source concepts.
- [ ] Test creating/querying a structurally validated pilot snapshot without a pilot marker, while bulk/automatic downloads remain refused. Snapshot creation must not mark the pilot accepted.
- [ ] Test transaction rollback for second-page parse/write failure, reader behavior during writer transaction, raw digest provenance, coverage on empty/missing sections, retained history after a stock leaves the universe, and no filesystem writes from reading an absent store. Malicious symbol strings must not escape the root or be interpolated into SQL.
- [ ] Run `.venv/Scripts/python.exe -m pytest tests/test_fundamentals_store.py -q -p no:cacheprovider --basetemp=.tmp-fundamentals-store`; observe failures.
- [ ] Implement schema versioning, indexes, immutable observations and per-company transactions. Keep original labels and explicit units. SQLite WAL/busy timeout permit readers during short writes. Never silently reset unknown schema or corrupt status. Implement bootstrap/revision rules above and include the spec's historical-data caveats in `HistorySnapshot`.
- [ ] Re-run Tasks 1–2 tests; expect pass. Check `git check-ignore data/fundamentals/history.sqlite3 portfolio/ledger.json` and `git ls-files web/app/portfolio web/app/api/portfolio` to verify privacy and tracked source. Commit Task 2 files only.

## Task 3: Polite, resumable downloader

**Files:** Create `core/fundamentals_download.py`, `download_fundamentals.py`, `tests/test_fundamentals_download.py`; extend source notes.

**Interfaces:**
- `build_universe(repo_root: Path) -> list[CompanyTarget]`, target fields `symbol`, `screener_code`, `exchange`, `isin` (nullable), `included_by`, `aliases`, `identity_status`; preserve repository spelling as an alias to a stable verified issuer ID. No guessed rename/merger mappings.
- `run_download(config: DownloadConfig, *, session, clock, sleep) -> RunSummary` uses Tasks 1–2. Summary fields: fetched, unchanged, failed with reasons, remaining, stopped_reason, started_at, finished_at.
- CLI: `--full`, `--limit N` (rolling default 300), `--max-seconds N` (rolling default 1200), `--symbols SYMBOL ...`, `--data-dir PATH`, `--automatic` (daily admission), `--status`, `--stop`, `--resume-blocked` (explicit retry after an operator chooses to clear a block). Stop records a request checked between requests/companies and before retries, without killing unrelated Python processes; status never starts networking. Direct runs return nonzero on failure; optional launcher does not propagate failure to prices.

- [ ] Test union/deduplication of `data/universe/combined_universe.csv` column `Symbol`, `step1_download_data.NIFTY_50_STOCKS` keys and `ipo_data/ipo_summary.csv` column `Ticker`. Verify importing the Nifty constant does not execute downloads. Exclude indices/benchmark ETFs; map `.BO` to numeric BSE code and `.NS` to decoded NSE identifier, URL-encode exactly once (`M%26M.NS` and `M&M.NS` alias safely). Preserve aliases without duplicate requests.
- [ ] Include `Ticker` from momentum_edge_trades.csv/ipo_edge_trades.csv, `ticker` from pead_trades.csv, and comma-separated constituents from rebalance_log.csv (`Top5_Stocks`, `Stocks_Bought`, `Stocks_Sold`, `Stocks_Held`). Save membership/source hashes at run start; do not read a changing file halfway through a run. Test absent current-universe names still enter the queue and missing optional source files produce explicit coverage notes.
- [ ] Test a page redirecting to a different displayed NSE/BSE identifier: quarantine and keep prior validated data. Store requested/final URL, displayed exchange IDs and ISIN provenance. Only merge NSE/BSE/encoding aliases with matching issuer evidence; unknown historical mappings stay unresolved rather than guessed from names.
- [ ] Test first consolidated request, fallback on fewer than 10 annual periods/no consolidated page, retention of both bases, and rolling reuse of known page sets. A required fallback failure must not half-save the company; preserve already successful raw responses for safe resume.
- [ ] Test minimum 3-second spacing across ordinary requests, retries and redirects; only follow same-origin public company redirects, at most 3 hops, with automatic redirects disabled. Use bounded response sizes and timeouts (connect 10s/read 30s, at most 10 MB HTML).
- [ ] Test immediate stop on 403/429 and durable cooldown/Retry-After; 404 consolidated may trigger standalone, 404 standalone records not found without retry. Retry timeouts/5xx at most twice after the first attempt with waits 6s/12s plus the spacing rule; other permanent 4xx fail the company. A 200 challenge page is a parse failure, never success.
- [ ] Test 30-day eligibility, oldest-first order, stable resume, company and time budgets including fallback/retries, concurrent worker refusal, lock release on exceptions, and crash between raw archive and DB commit. Failed companies use at least a one-day retry delay so one bad symbol cannot starve the queue.
- [ ] Test only one automatic batch starts per IST date even when sequential strategy refreshes outlast an earlier worker; manual continuation still respects locks and provider cooldown. Test `--status` without network, graceful `--stop`, refused bulk/automatic run without a valid pilot marker, and stale-data status after a failed refresh. Last attempted fetch must not replace last validated fetch.
- [ ] Run `.venv/Scripts/python.exe -m pytest tests/test_fundamentals_download.py -q -p no:cacheprovider --basetemp=.tmp-fundamentals-download`; observe failures.
- [ ] Implement single-worker lock, request loop and per-company transactional save with persistent status/summary. Use a generic browser UA, no cookies/credentials. Verify robots at run start and stop if company paths are newly disallowed or robots cannot be checked; preserve previous data. Persist progress after each company and summarize missing tables explicitly.
- [ ] Re-run Tasks 1–3 tests and CLI `--help`; expect pass. Commit Task 3 files only.
- [ ] Run the saved pilot and Task 5 quality report before enabling any automatic refresh or full-universe run. Unknown fields must be reported as unsupported, not silently counted as a passing factor.

## Task 4: Launch optional refresh without delaying holdings

**Files:** Create `precompute_fundamentals.py`, `tests/test_fundamentals_launcher.py`; modify `refresh_data.bat`, `master_dashboard.py` (`_PRECOMPUTE_FOR` only), `web/lib/desk/update-steps.ts`, `tests/test_streamlit_updates_moved.py`, `web/tests/desk-update.test.ts`.

**Interfaces:** `launch_refresh(repo_root: Path, *, spawn, python_bin: str) -> LaunchResult` returns started/already-running/deferred/failed plus a plain message. Entry point defaults to the rolling worker and always exits 0 for optional launch failures.

- [ ] Write tests for same interpreter/repo cwd, bounded rolling arguments including `--automatic`, stdout/stderr redirected to ignored log, Windows `CREATE_NO_WINDOW` and detached handles, quick return, and no worker while locked/cooling down/already launched today/pilot incomplete. Spawn exceptions are logged without failing caller. Worker lock remains authoritative for admission races.
- [ ] Add launcher immediately before `portfolio_monitor.py` in each Python/TypeScript step list and the batch file; keep holdings followed by `precompute_ui_plan.py` at the end. Adjust positional tests to assert meaningful relative order, retaining charts/IPO feed guarantees.
- [ ] Add parity/integration assertions that launcher appears once per strategy and holdings/plan still run when the launch wrapper reports failure but exits 0. Simulate multiple update paths and confirm worker exclusivity with fake spawning/temporary roots; no real network workers in tests.
- [ ] Run targeted Python tests to observe failure, then implement launcher and integration. No change to protected refresh functions, `run_all.py`, or `core/refresh.py`.
- [ ] Run `.venv/Scripts/python.exe -m pytest tests/test_fundamentals_launcher.py tests/test_streamlit_updates_moved.py -q -p no:cacheprovider --basetemp=.tmp-fundamentals-launcher`.
- [ ] From `web/`, with `PYTHON_BIN=../.venv/Scripts/python.exe` and `PYTHONUTF8=1`, run `npx.cmd vitest run tests/desk-update.test.ts` and `npx.cmd tsc --noEmit`; expect pass. Commit Task 4 files only.

## Task 5: Validate real coverage, document operation and review

**Files:** Create `core/fundamentals_quality.py`, `scripts/check_fundamentals_history.py`, `tests/test_fundamentals_quality.py`, `tests/test_fundamentals_comparison.py`, `docs/fundamentals-history.md`; update handoff and ledger. Implement the quality/report portion immediately after Task 3 for the pilot gate; final checks/docs follow Task 4.

**Interfaces:** Comparison command reads saved history and existing yfinance snapshots; writes ignored JSON report. It compares matching symbol/basis/year/line item, converting crore to rupees explicitly. Zero references use absolute difference, not division by zero. Missing or unconfirmed-basis samples are reported as incomparable, not pass.

- `input_readiness(history: HistorySnapshot) -> list[InputReadiness]`: required inputs and period/basis compatibility for each named input group; returns ready/missing/ambiguous/incompatible with reasons and observation IDs, never a score. Use strict period evidence for readiness; inferred cadence is flagged separately until resolved. Treat bank/other-financial reporting formats separately; no generic industrial score assumptions.
- Coverage report takes frozen trade/selection-file copies plus snapshot ID/mode. Group counts by strategy/year/input group, retain every source row in the denominator and distinguish missing, malformed entry date, unresolved symbol and incompatible data. Monthly rows are selection events; execution-date alignment stays with Project 2. No return/performance comparison in this project.
- `--snapshot-id`, `--mode`, and `--pilot` select an explicit frozen snapshot for the validation CLI; `--pilot` writes the versioned pilot marker only after source/identity/unit checks have no unresolved errors. Missing factor groups remain declared unsupported, not falsely validated.

- [ ] Test matching values, percent differences above 5%, unit conversion, absent years, mismatched bases and zero denominator. Run failing test, implement comparison, rerun to pass.
- [ ] Test consolidated profit versus standalone assets and standalone-to-consolidated growth are incompatible; explicit same-basis history is usable when periods match. Test irregular/unknown duration, insufficient consecutive quarters, missing current assets/gross profit/long-term debt, and historical shares/price-basis uncertainty. None may become ready through a proxy or a zero fill.
- [ ] Test coverage denominators survive missing reports/unmapped symbols/malformed dates and every group reconciles `ready + missing + ambiguous + incompatible = total`. A repeated report from the same snapshot and input file hashes is identical. Do not claim 8-quarter growth support until required comparison quarters actually exist.
- [ ] Run `.venv/Scripts/python.exe -m pytest tests/test_fundamentals_quality.py tests/test_fundamentals_comparison.py -q -p no:cacheprovider --basetemp=.tmp-fundamentals-quality` before and after implementation; observe the initial failures and then all passing. The earlier Task 3 tests must also pass before running the live pilot.
- [ ] Run a small live sample containing a consolidated company, standalone company, bank, short history, encoded NSE symbol and BSE-only code. Verify exact displayed values against raw HTML; report inaccessible/missing sections honestly. Network sandbox failures require the normal escalation, not a workaround. A provider block stops validation/downloads.
- [ ] Compare yearly sales and net profit for about 20 large companies against yfinance overlap as a separate diagnostic alongside the diverse pilot; report comparable counts and each discrepancy above 5%, without changing either source. Where basis or statement definitions cannot be verified, label incomparable. Cached yfinance data is read offline without invoking cache refresh; report missing cache. Provider agreement is not proof of original filing accuracy. Do not download thousands of companies to compensate for failed spot checks.
- [ ] Run `.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider --basetemp=.tmp-fundamentals-full`, then web Vitest, typecheck and `.venv/Scripts/python.exe .superpowers/baseline/verify_protected.py`. Record known glossary failure and pre-existing protected/KPI drift separately; no automatic re-baseline. Record actual counts/output, never inherited pass claims.
- [ ] Request one fresh whole-change review, fix Critical/Important findings in one pass, then rerun affected checks. Preserve inline execution; do not invent an unavailable model.
- [ ] Document start/resume/status/stop, snapshot creation and versioned offline reparse procedure, storage, cooldown, no-login limits and historical bias. Reparse through parser/writer APIs into a new extraction generation; preserve collection times and old snapshots. Start the first full download hidden only after the pilot report is validated; verify PID/log/progress. Report both downloaded and research-ready counts. Implementation completion and universe-download completion are separate ledger entries; hand off actual remaining work if the latter runs for hours.
- [ ] Update `docs/HANDOFF.md`, `MEMORY.md` current state, and `.superpowers/sdd/2026-11-22-fundamentals-history/progress.md` with commits, actual checks, findings and blockers. Commit reviewed source/docs only; do not push.

## Verified source references (2026-11-22)

- [Screener robots](https://www.screener.in/robots.txt): public company pages are not disallowed; quarter-source path is disallowed. This is crawler guidance, not a promise of access or comprehensive licensing permission.
- [Representative company page](https://www.screener.in/company/RELIANCE/consolidated/): reached through the web tool; raw fixture selectors and both shareholding views still need validation in Task 1.
- [SEBI 2020/38, 19 March](https://www.sebi.gov.in/sebi_data/attachdocs/mar-2020/1584600148932.pdf): March shareholding extension to 15 May 2020; plan uses 16 May for date-only research.
- [SEBI 2020/140, 29 July](https://www.sebi.gov.in/sebi_data/attachdocs/jul-2020/1596017601726.pdf): June results extension to 15 September 2020 and confirms March results extension to 31 July; plan applies next-day floors with base lags.

## Plan self-review

All collection, retention, dated-read, politeness, integration and comparison requirements map to Tasks 0–5. Explicit mode/snapshot contracts distinguish estimated historical reconstruction from observation history. Identity, cross-table/year basis, period duration, parser corrections and missing factor inputs have owning tests. Quality reporting runs before bulk collection/automatic integration. No guarantee of complete Piotroski or historical P/B inputs remains. Actual raw HTML fixtures, both shareholding views and the representative pilot remain empirical acceptance checks, not completed validation claims.
