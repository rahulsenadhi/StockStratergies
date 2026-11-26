# Factor research Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Judge 11 fixed company-report checks against every past signal of Momentum Edge, Monthly rotation and IPO Edge, and save plain verdicts to `factor_research.json`.

**Architecture:** Per-strategy replays produce `Signal` records (entry, exit, net return) without cash limits. `core/factor_checks.py` tags each signal from the frozen company-history snapshot as of its date. `core/factor_scoring.py` turns tagged signals into comparisons and verdicts. `research_factors.py` orchestrates and writes the JSON.

**Tech Stack:** Python 3 (`.venv`), pandas/numpy, pytest. No new libraries.

**Spec:** `docs/superpowers/specs/2026-11-26-factor-research-design.md`

## Global Constraints

- Run and test with `.venv/Scripts/python.exe` (system Python lacks lxml).
- Never edit protected functions (`.superpowers/baseline/protected-functions.json`) or strategy files; import and call only.
- Company history only through `core.fundamentals_store` (`mode="estimated"`, one explicit snapshot ID recorded in the output).
- Charges: `sr.cost_pcts(DEFAULT_SETTINGS["charges"], research_sell_rules.POSITION_RUPEES, research_sell_rules.SLIPPAGE_PCT)` and `sr.net_return(entry, fill, costs)`.
- Win = net return > 0. Unknown is its own group, never pass or fail.
- Verdict thresholds (fixed): a year qualifies with ≥ 10 pass and ≥ 10 fail closed signals and ≤ 25% of that year's signals still open; helped that year = pass has higher win rate AND higher average return; **Helped** ≥ 70% of qualifying years AND ≥ 4 qualifying years AND pass beats fail on average return in both halves; **Did not help** ≤ 30%; **Too few cases** < 4 qualifying years; else **Mixed**.
- Plain words in every printed/saved message. No strategy rule, backtest, KPI or price-update change.
- Unit tests use synthetic data and temp folders. Parity tests that read real repo data are marked `@pytest.mark.slow` (marker registered in `pyproject.toml` in Task 3) and skip unless the environment variable `RUN_SLOW=1` is set or the data files are absent.

## Review Focus

1. A company with no history (unmapped symbol, new listing) → every check "unknown", signal still counted. Test in Task 2.
2. A signal on the same day a report becomes available (`estimated_from` == signal date) → the report counts (as_of uses `<=`). Test in Task 1.
3. A Momentum ticker that hits the stop and signals again at the same close → allowed; an EMA exit queued → no new signal until the exit bar. Test in Task 3.
4. A year where many signals are still open → excluded from voting, counts still shown. Test in Task 6.
5. Zero or negative EPS → P/E group "loss_making", never a negative or huge P/E inside the thirds. Test in Task 6.

---

### Task 1: Fast dated history for many dates

**Files:**
- Modify: `core/fundamentals_store.py` (`as_of`, new `as_of_many`)
- Test: `tests/test_fundamentals_store.py`

**Interfaces:**
- Produces: `as_of_many(symbol: str, dates: list[date], *, mode: str, snapshot_id: str, root: Path = DEFAULT_ROOT) -> dict[date, HistorySnapshot]` — loads the issuer's snapshot rows once; each value equals `as_of(symbol, d, ...)`. `as_of` keeps its signature and becomes load + shared helper `_select(records: list[dict], on_date: date, mode: str, basis: str | None) -> list[dict]`.

- [ ] **Step 1: Failing tests** `test_as_of_many_matches_as_of` (two revisions saved on different days as in `test_bootstrap_modes_revisions_and_frozen_snapshot`; for 2024-08-01, 2026-11-23, 2026-11-25 assert `as_of_many(...)[d].rows.equals(as_of(..., d).rows)`) and `test_report_counts_on_its_availability_day` (a row with `estimated_from` 2024-08-01 is present on 2024-08-01, absent on 2024-07-31).
- [ ] **Step 2:** `.venv/Scripts/python.exe -m pytest tests/test_fundamentals_store.py -q -p no:cacheprovider` → new tests fail.
- [ ] **Step 3:** Move the existing filter/basis-preference body into `_select`; `as_of` = load + `_select`; `as_of_many` = one load + `_select` per date.
- [ ] **Step 4:** Rerun → all pass.
- [ ] **Step 5:** Commit `feat(fundamentals): as_of_many for many dates with one load`.

### Task 2: Company-report checks for one signal

**Files:**
- Create: `core/factor_checks.py`
- Test: `tests/test_factor_checks.py`

**Interfaces:**
- Produces:
  - `CHECKS = ('sales_grew', 'profit_grew', 'profitable', 'roa_improved', 'cash_flow_positive', 'cash_above_profit', 'asset_turnover_improved', 'borrowing_fell', 'margin_improved')`
  - `@dataclass CheckResult: outcomes: dict[str, str]; pe: float | None; loss_making: bool | None; financial: bool; values: dict[str, float | None]` — `outcomes` has every name in CHECKS ('pass' | 'fail' | 'unknown') plus `'quality_count'` ('high' 6-8 | 'middle' 4-5 | 'low' 0-3 | 'unknown').
  - `evaluate(history: HistorySnapshot, close: float | None) -> CheckResult`
- Rules: annual rows only (`period_kind == 'annual'`, tables `profit_loss`, `balance_sheet`, `cash_flow`); the latest two years 12 months apart on one basis (the basis `as_of` preferred). An input is unusable when missing, null, `quality != 'ok'`, or its `duration_evidence` not in `core.fundamentals_quality.ESTABLISHED_DURATION` (balance-sheet instants are fine) → that check 'unknown'. Items: `sales` (financial companies: `revenue`), `net_profit`, `total_assets`, `cash_from_operating_activity`, `borrowings`, `opm`, `eps_in_rs`. `financial` = any row item in (`deposits`, `financing_profit`); then `asset_turnover_improved`, `borrowing_fell`, `margin_improved` are 'unknown'. Checks 1-3 and 5-6 need only the latest year where that suffices (profitable, cash_flow_positive, cash_above_profit). `quality_count` over the first 8 checks; 'unknown' when more than two are unknown. P/E = close / latest annual EPS when EPS > 0; EPS ≤ 0 → `loss_making=True, pe=None`; EPS or close missing → both None.

- [ ] **Step 1: Failing tests** (build `HistorySnapshot` from row dicts as `tests/test_fundamentals_quality.py::history` does):
  - `test_growth_and_cash_checks` — sales 100→120, net_profit 10→8, total_assets 200→200, cash 15, borrowings 50→40 ⇒ sales_grew pass, profit_grew fail, profitable pass, roa_improved fail, cash_flow_positive pass, cash_above_profit pass, asset_turnover_improved pass, borrowing_fell pass.
  - `test_no_history_is_all_unknown` — empty rows ⇒ every outcome 'unknown', pe None.
  - `test_inferred_older_year_makes_growth_unknown` — older year `duration_evidence='inferred_cadence'` ⇒ sales_grew 'unknown', profitable still computed.
  - `test_financial_company` — rows with `financing_profit` and `revenue` ⇒ sales_grew from revenue; asset_turnover_improved / borrowing_fell / margin_improved 'unknown'; quality_count 'unknown'.
  - `test_pe_and_loss_making` — eps 20, close 400 ⇒ pe 20.0; eps -1 ⇒ loss_making True, pe None.
  - `test_quality_count_groups` — 7 pass ⇒ 'high'; 3 unknown ⇒ 'unknown'.
- [ ] **Step 2:** `.venv/Scripts/python.exe -m pytest tests/test_factor_checks.py -q -p no:cacheprovider` → import failure.
- [ ] **Step 3:** Implement `core/factor_checks.py`.
- [ ] **Step 4:** Rerun → pass.
- [ ] **Step 5:** Commit `feat(research): company-report checks for one signal`.

### Task 3: Momentum Edge signal replay

**Files:**
- Create: `core/factor_signals.py` (shared `Signal`, Momentum replay)
- Modify: `pyproject.toml` (register marker `slow: reads real repository data; runs only with RUN_SLOW=1`)
- Test: `tests/test_factor_signals_momentum.py`

**Interfaces:**
- Produces:
  - `@dataclass Signal: strategy: str; ticker: str; signal_date: date; entry_date: date; entry_price: float; exit_date: date | None; exit_price: float | None; net_return_pct: float | None; status: str; reason: str; close_on_signal: float | None; extra: dict` (status 'closed' | 'open').
  - `momentum_signals(indicators: dict[str, pd.DataFrame], regime: pd.Series | None, cfg: dict, costs: tuple[float, float]) -> list[Signal]` — pure.
  - `load_momentum_inputs() -> tuple[dict[str, pd.DataFrame], pd.Series | None, dict]` — `momentum_edge_backtest.load_ohlcv(CFG)`, `load_benchmark`, `build_regime_series`, `load_indicators_parallel(ohlcv, mtimes, CFG)`; returns `CFG` too.
- Replay rules (copy of `run_backtest`, no capital or slots): ticker signals at the close of bar d when `_entry_eligibility(ind, cfg)[d]` is true, d ≥ its first sequential-valid date (same walk as `run_backtest`'s `seq_first_valid`, via `_validate_seq_arrays`; wrap it as `_first_valid_date(ind, cfg) -> pd.Timestamp | None` so tests can patch it), the regime is bull on d when `cfg['use_regime_filter']` (missing date → last prior value; none → bull), d is not the last date of the union of all tickers' dates, and the ticker holds no simulated position at that close. Entry: next bar's open (close when open is NaN); skip if ≤ 0. Each bar from the entry bar: a queued EMA exit fills at that bar's open first; then close < entry × (1 − `stop_loss_pct`) ⇒ exit at that close, reason "15% Hard Stop"; elif close < ema220 ⇒ queue exit at next bar's open, reason "220 EMA Break". A stop frees the ticker for a signal at that same close; a queued exit frees it at the exit bar's close. No exit by the last bar ⇒ status 'open'. `net_return_pct = sr.net_return(entry, exit, costs)`.

- [ ] **Step 1: Failing tests** with tiny synthetic frames (`open, close, ema220`; patch `factor_signals._entry_eligibility` and `factor_signals._first_valid_date`):
  - `test_stop_exits_at_close_and_can_resignal_same_day`
  - `test_ema_break_exits_next_open_and_blocks_signals_until_then`
  - `test_bear_regime_blocks_new_signals`
  - `test_no_signal_on_last_date_and_open_status`
  - `test_entry_uses_next_open_or_close_when_open_missing`
- [ ] **Step 2:** Run → fail.
- [ ] **Step 3:** Implement (numpy arrays per ticker; no pandas row lookups in loops).
- [ ] **Step 4:** Rerun → pass.
- [ ] **Step 5: Slow parity** `test_actual_momentum_trades_are_reproduced`: real inputs; for each row of `momentum_edge_trades.csv` find a signal with the same ticker and `entry_date == Entry_Date`. Assert ≥ 80% found; for every found one `exit_date == Exit_Date` and `abs(exit_price − Exit_Price) < 0.01` (trades still open in the file excluded). Print the miss count (misses come from the backtest's waitlist entering later, or the replay already holding the ticker from a signal the backtest had no cash for).
- [ ] **Step 6:** `RUN_SLOW=1 .venv/Scripts/python.exe -m pytest tests/test_factor_signals_momentum.py -q -p no:cacheprovider -m slow` → pass; record the match rate.
- [ ] **Step 7:** Commit `feat(research): replay every Momentum Edge signal`.

### Task 4: Monthly rotation events

**Files:**
- Modify: `core/factor_signals.py`
- Test: `tests/test_factor_signals_monthly.py`

**Interfaces:**
- Produces: `monthly_signals(closes: dict[str, pd.Series], benchmark: pd.Series, costs, top_n: int = 10) -> list[Signal]` — month-ends from `benchmark.resample('ME').last()` (same unfinished-month relabelling as `MomentumRotationBacktest._date_unfinished_month`: an unfinished last month is dropped); RS = 1-month stock return − 1-month benchmark return, in %, exactly as `calculate_relative_strength`; events = ranks 1..`top_n` among stocks with RS > 0; entry = month-end close, exit = next month-end close; `extra={'rank', 'rs'}`; last month ⇒ 'open'. `load_monthly_inputs(root: Path) -> tuple[dict[str, pd.Series], pd.Series]` — tickers = stems of `data/*.csv` except `NIFTYBEES.NS`; closes from `data/nse_bse/<ticker>.csv` column `Close`; benchmark `data/nse_bse/^NSEI.csv` `Close` (no long NIFTYBEES file; the benchmark is subtracted from every stock, so it never changes the order — only the RS > 0 cut near zero).
- [ ] **Step 1: Failing tests** `test_rank_and_next_month_return` (3 stocks, 3 months; exact ranks and net returns), `test_negative_rs_excluded`, `test_last_month_open`.
- [ ] **Step 2–4:** fail → implement → pass.
- [ ] **Step 5: Slow parity** `test_monthly_order_matches_backtest`: `MomentumRotationBacktest().load_data(); prepare_monthly_data()` on `data/`; per overlapping month compare the top-5 order by RS with `monthly_signals` on long data. Assert identical in ≥ 95% of months; print mismatches.
- [ ] **Step 6:** Commit `feat(research): Monthly rotation events from long price history`.

### Task 5: IPO Edge signals

**Files:**
- Modify: `core/factor_signals.py`
- Test: `tests/test_factor_signals_ipo.py`

**Interfaces:**
- Produces: `ipo_signals(ohlcv: dict[str, pd.DataFrame], cfg: dict, promoter: dict, costs) -> list[Signal]` — per stock: `compute_base(df, cfg)`; skip None or not `liquidity_ok`; `simulate_stock_trades(ticker, df, base, cfg, promoter)` on the full history; keep trades whose entry bar position < `cfg['max_ipo_age_days']` (age at the signal, not today). Net return: `PnL_Pct` from the trade (it already blends the partial sale) minus round-trip charges `costs[0] + costs[1]`; `extra['return_basis'] = 'trade_pnl_pct'`. `Status == 'Open'` ⇒ status 'open'. `load_ipo_inputs() -> tuple[dict, dict, dict]` via `ipo_edge_backtest.load_ohlcv(CFG['data_folder'])`, `_load_promoter_quality(CFG['promoter_quality_file'])`, `CFG`.
- [ ] **Step 1: Failing tests** (patch `compute_base` / `simulate_stock_trades`): `test_age_measured_at_signal_date` (entry at bar 300 dropped, bar 100 kept, stock 600 bars old), `test_illiquid_skipped`, `test_open_trade_status`.
- [ ] **Step 2–4:** fail → implement → pass.
- [ ] **Step 5: Slow parity** `test_actual_ipo_trades_are_signals`: ≥ 95% of `ipo_edge_trades.csv` rows appear (ticker + entry date).
- [ ] **Step 6:** Commit `feat(research): IPO Edge signals with age at signal date`.

### Task 6: Comparisons and verdicts

**Files:**
- Create: `core/factor_scoring.py`
- Test: `tests/test_factor_scoring.py`

**Interfaces:**
- Consumes: `Signal`.
- Produces:
  - `score_check(rows: list[tuple[Signal, str]], pass_group: str = 'pass', fail_group: str = 'fail') -> dict` → `{'groups': {name: {'n', 'open', 'win_rate', 'avg_return', 'median_return'}}, 'years': [{'year', 'qualifies', 'helped', 'pass', 'fail', 'open_share'}], 'halves': {'earlier': bool | None, 'later': bool | None}, 'helped_years', 'qualifying_years', 'verdict', 'verdict_text'}`. Only pass/fail groups vote; others are shown. Halves split qualifying years at the middle (earlier half gets the extra year when odd); a half "beats" when pass avg return > fail avg return over its pooled closed signals.
  - `pe_groups(items: list[tuple[int, int, float | None, bool | None]]) -> dict[int, str]` — items are (signal index, year, pe, loss_making); returns 'loss_making' / 'cheap' / 'middle' / 'expensive' / 'unknown' by thirds of positive P/E within each year (ties to the lower third). P/E votes cheap vs expensive; quality_count votes 'high' vs 'low'.
- [ ] **Step 1: Failing tests** with exact numbers: `test_year_qualifies_only_with_ten_each_and_quarter_open` (9 pass ⇒ no; 30% open ⇒ no), `test_helped_needs_both_win_rate_and_return`, `test_verdict_rules` (5 qualifying, 4 helped, both halves ⇒ 'Helped'; 1 of 5 ⇒ 'Did not help'; 3 qualifying ⇒ 'Too few cases'; 3 of 5 ⇒ 'Mixed'; 4 of 5 but later half loses ⇒ 'Mixed'), `test_unknown_never_votes`, `test_pe_thirds_per_year_and_loss_making`.
- [ ] **Step 2–4:** fail → implement → pass.
- [ ] **Step 5:** Commit `feat(research): fixed-rule comparisons and verdicts`.

### Task 7: Research runner and output

**Files:**
- Create: `research_factors.py`, `tests/test_research_factors.py`
- Modify: `.gitignore` (add `/factor_research.json`), `docs/fundamentals-history.md` (section "Factor research": how and when to run it)

**Interfaces:**
- Consumes: Tasks 1–6.
- Produces: `run(root: Path, snapshot_id: str, *, loaders: dict | None = None, history_root: Path | None = None) -> dict` (loaders `'momentum' | 'monthly' | 'ipo'` → `list[Signal]`, injectable); `main(argv: list[str] | None = None) -> int` with `--snapshot-id` (default: newest snapshot whose manifest mode is 'estimated' and generation is the current `PARSER_VERSION:POLICY_VERSION`; none → print a plain message, return 1). Writes `factor_research.json` with `core.portfolio._atomic_write`: `{'version': 1, 'generated_at', 'snapshot_id', 'mode': 'estimated', 'limits': [...], 'luck_note': ..., 'strategies': {name: {'signals': {'total', 'closed', 'open', 'by_year'}, 'checks': {check: score_check(...)}, 'actual_trades': {check: score_check(...)}, 'financial_signals', 'unknown_history'}}, 'pead': 'Not enough history (4 trades)', 'not_available': ['Price to book', 'Piotroski current ratio', 'Piotroski long-term debt', 'Piotroski gross margin', 'Piotroski share issue', 'Return on equity']}`. History via `as_of_many(ticker, dates)` (one load per ticker). Close for P/E: `Signal.close_on_signal`. Actual-trades view = signals matched to the strategy's trade file with the Task 3/4/5 matching rules (Monthly: `rebalance_log.csv` `Stocks_Bought` on that date). Prints one plain line per strategy and check, e.g. "Momentum · Sales grew: Helped in 6 of 8 years (pass 54% wins, avg +4.1%; fail 41%, avg -0.8%; 312 unknown)". One strategy's exception is saved as `{'error': ...}` and does not stop the others.
- [ ] **Step 1: Failing tests** with injected loaders and a temp history root: `test_writes_versioned_json_with_snapshot`, `test_one_strategy_error_does_not_stop_others`, `test_missing_snapshot_exits_1`, `test_output_has_limits_and_luck_note`.
- [ ] **Step 2–4:** fail → implement → pass.
- [ ] **Step 5:** Commit `feat(research): research_factors.py writes factor_research.json`.

### Task 8: Real run, checks, review

- [ ] **Step 1:** After the company download ends: `download_fundamentals.py --reparse` if needed; `scripts/check_fundamentals_history.py --mode estimated --pilot`; `scripts/check_fundamentals_history.py --mode estimated` (full snapshot). Record downloaded vs research-ready counts.
- [ ] **Step 2:** `.venv/Scripts/python.exe research_factors.py`; record run time, signal counts, verdicts, unknown shares.
- [ ] **Step 3:** `.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider`, then `RUN_SLOW=1 ... -m slow`; record parity match rates.
- [ ] **Step 4:** One fresh whole-change review; fix Critical/Important; rerun affected tests.
- [ ] **Step 5:** Update `docs/HANDOFF.md` and MEMORY.md current state; commit `docs: factor research results and handoff`.
