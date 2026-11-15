# Sell-Rule Research Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** For Momentum Edge, IPO Edge and Monthly rotation, compute out-of-sample success rates, a safe plan (stop ≤ 8%), a risk plan, wait-to-recover time and buy-day segments, save them to `sell_rules_research.json`, and show them on the Hold and exit card.

**Architecture:** `core/sell_rules.py` simulates one trade under one rule on its post-entry OHLCV path, then scores a 156-rule grid with walk-forward selection. `research_sell_rules.py` loads each strategy's trades and prices, adds the as-traded comparison, wait time and segments, and writes the JSON. The web app reads the JSON server-side and renders a new section inside `HoldExitCard`.

**Tech Stack:** Python 3.13, pandas, numpy, pytest; Next.js (repo version, see `web/AGENTS.md`), TypeScript, vitest.

**Spec:** `docs/superpowers/specs/2026-11-15-sell-rule-research-design.md` (including its "Decisions from the builder check").

## Global Constraints

- Protected files are read-only (`.superpowers/baseline/checksums.txt`): never edit `core/exit_analyzer.py`, `core/rotation_trades.py`, `core/data_io.py`, `run_all.py`, `precompute_exit_recommendations.py`, any `*_backtest.py`. Importing them is fine.
- No new dependencies. Python computes every number; TypeScript only formats saved values.
- Costs: charges from `core.portfolio.DEFAULT_SETTINGS["charges"]`, position ₹1,00,000, slippage 0.1% per side, horizon 250 trading days, minimum 20 bars after entry.
- Safe plan: hard stop ≤ 8%, highest out-of-sample success rate, tie → higher median return. Risk plan: any stop (≤ 15%), highest out-of-sample mean return, tie → higher median.
- Low-confidence label below 30 out-of-sample trades; segments shown only with ≥ 15 trades; unstable label when chosen in fewer than half the test periods.
- No text says "guarantee", "no loss", "100%", "risk-free" or calls a plan "safe" without "past trades" context.
- `sell_rules_research.json` (+ `.tmp`) is git-ignored; written atomically with `core.portfolio._atomic_write`.
- Python tests: `.venv/Scripts/python.exe -m pytest <files> -q -p no:cacheprovider`. Web tests (from `web/`): `npx vitest run <files>`; typecheck `npx tsc --noEmit`.

## Review Focus

1. **Price-adjustment mismatch:** recorded `Entry_Price` far from the price file's level (split/bonus adjusted differently). Expect the trade skipped as `price_mismatch` when the first usable open differs from the entry price by more than 30%, never an absurd return. Test in Task 1.
2. **Gaps and NaN bars:** rows with NaN Open/High/Low/Close inside the path. Expect those rows skipped, no NaN in any return. Test in Task 1.
3. **Missing price file or entry after the last bar:** expect the trade counted in `skipped` with a reason, and the strategy still produced. Test in Task 3.
4. **No eligible safe rule:** every stop ≤ 8% rule has no scored trades. Expect `choose` to return `None`, the JSON `safe_plan: null`, and the card to say "Not enough past trades to choose a safe plan." Tests in Tasks 2 and 4.
5. **Missing, unreadable or newer-version JSON:** expect the card to keep its existing content and show the section's empty line, never crash. Test in Task 4.

---

### Task 1: Trade simulator and costs (`core/sell_rules.py`)

**Files:**
- Create: `core/sell_rules.py`
- Test: `tests/test_sell_rules.py`

**Interfaces:**
- Produces:
  - `MIN_FORWARD_BARS = 20`, `HORIZON_DAYS = 250`, `MISMATCH_PCT = 30.0`
  - `@dataclass(frozen=True) class Rule: stop_pct: float; target_pct: float | None = None; trail_pct: float | None = None; max_days: int | None = None; ema_exit: bool = False` with `label() -> str` (e.g. `"Stop -8%, sell at +20%, or after 90 days"`, `"Stop -8%, trail 15% below the high"`, `"Stop -15%, sell on a close below the 220-day EMA"`) and `key() -> str` (e.g. `"s8_t20_d90"`, `"s8_tr15"`, `"s15_ema"`).
  - `@dataclass(frozen=True) class TradeResult: ret_pct: float; days: int; exit_kind: str; open_at_horizon: bool` (`exit_kind` ∈ `stop, target, trail, time, ema, horizon`).
  - `cost_pcts(charges: dict, position_rupees: float = 100_000, slippage_pct: float = 0.1) -> tuple[float, float]`: (buy %, sell %) including slippage.
  - `net_return(entry: float, fill: float, costs: tuple[float, float]) -> float`: `((fill / entry) * (1 - sell/100) / (1 + buy/100) - 1) * 100`.
  - `simulate(path: pd.DataFrame, entry_price: float, rule: Rule, costs: tuple[float, float], horizon: int = HORIZON_DAYS) -> TradeResult | None`. `path` = rows strictly after the entry date with columns `Open, High, Low, Close, ema220` (`ema220` may be NaN). Returns `None` when fewer than `MIN_FORWARD_BARS` usable rows.
  - `check_entry(path: pd.DataFrame, entry_price: float) -> str | None`: `"too_few_bars"`, `"price_mismatch"` (first usable open differs by more than `MISMATCH_PCT`%), or `None`.

Per-day order inside `simulate` (stop wins ties):
1. A queued exit (trail or EMA triggered at yesterday's close) fills at today's open.
2. Gap: open ≤ stop level → fill at open (`stop`); else target set and open ≥ target level → fill at open (`target`).
3. Intraday: low ≤ stop level → fill at stop level (`stop`); else high ≥ target level → fill at target level (`target`).
4. Close: day == `max_days` → fill at close (`time`); trail active once the highest close ≥ entry × 1.05, triggered when close < highest close × (1 − trail/100) → queue; `ema_exit` and ema220 not NaN and close < ema220 → queue.
5. Last usable row within the horizon with nothing triggered → fill at close (`horizon`, `open_at_horizon=True`).
Rows with any NaN in Open/High/Low/Close are skipped (day count uses usable rows).

- [ ] **Step 1: Write the failing tests** (`tests/test_sell_rules.py`; helper `bars(rows)` builds a DataFrame from `(open, high, low, close)` tuples, ema220 NaN unless given; `ZERO = (0.0, 0.0)` costs; flat rows at 100 appended so paths reach `MIN_FORWARD_BARS`):

```python
def test_stop_hit_intraday_fills_at_stop_level(): # low 91 on day 3, stop 8% -> ret -8.0, exit_kind "stop", days 3
def test_gap_below_stop_fills_at_open():           # day 2 opens 85 -> ret -15.0, "stop"
def test_target_hit_fills_at_target():             # high 121 on day 4, target 20 -> ret 20.0, "target"
def test_gap_above_target_fills_at_open():         # day 2 opens 130, target 20 -> ret 30.0
def test_stop_and_target_same_day_takes_stop():    # day 2 low 90 and high 125 -> "stop", ret -8.0
def test_trailing_stop_activates_after_5pct_and_fills_next_open():
    # closes 100,106,112,95 (trail 15: 112*0.85=95.2 -> triggered day 4), day 5 open 94 -> "trail", ret -6.0
def test_trail_not_active_below_5pct_gain():       # closes never reach 105 -> no "trail" exit
def test_time_cap_sells_at_close():                # max_days 3 -> fill at day-3 close, "time"
def test_ema_exit_queues_to_next_open():           # close below ema220 on day 2, day 3 open 97 -> "ema", ret -3.0
def test_horizon_close_marks_open():               # 30 flat rows, horizon 25 -> "horizon", open_at_horizon True, days 25
def test_nan_rows_are_skipped():                   # a NaN row mid-path; result ret is finite, days counts usable rows
def test_too_few_bars_returns_none_and_check_entry_says_why():
    # 10 rows -> simulate None, check_entry == "too_few_bars"
def test_price_mismatch_detected():                # entry 100, first open 160 -> check_entry == "price_mismatch"
def test_costs_applied_once_per_side():
    buy, sell = sell_rules.cost_pcts(DEFAULT_SETTINGS["charges"])
    assert 0.2 < buy < 0.3 and 0.2 < sell < 0.3          # STT 0.1 + slippage 0.1 + small fees
    assert sell_rules.net_return(100, 100, (buy, sell)) < 0
    assert round(sell_rules.net_return(100, 110, (0.0, 0.0)), 6) == 10.0
def test_rule_labels_and_keys():
    r = sell_rules.Rule(8, target_pct=20, max_days=90)
    assert r.key() == "s8_t20_d90" and r.label() == "Stop -8%, sell at +20%, or after 90 days"
    assert sell_rules.Rule(15, ema_exit=True).label() == "Stop -15%, sell on a close below the 220-day EMA"
```

Write each commented test body with the stated path and assertions.

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv/Scripts/python.exe -m pytest tests/test_sell_rules.py -q -p no:cacheprovider`
Expected: FAIL (`ImportError: cannot import name 'sell_rules'`).

- [ ] **Step 3: Implement the Task 1 interfaces in `core/sell_rules.py`** following the per-day order above. `cost_pcts`: buy % = STT buy + stamp + exchange (NSE) + SEBI + GST on (exchange + SEBI) + slippage; sell % = STT sell + exchange + SEBI + GST + `dp_charge_per_sell / position_rupees * 100` + slippage.

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv/Scripts/python.exe -m pytest tests/test_sell_rules.py -q -p no:cacheprovider`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add core/sell_rules.py tests/test_sell_rules.py
git commit -m "feat(research): sell-rule trade simulator with Indian costs"
```

### Task 2: Grid, statistics, selection and walk-forward

**Files:**
- Modify: `core/sell_rules.py`
- Test: `tests/test_sell_rules.py`

**Interfaces:**
- Consumes: Task 1.
- Produces:
  - `build_grid() -> list[Rule]`: for stop in (5, 8, 10, 15): for exit in (none, target 10/15/20/30/50, trail 10/15/20): for cap in (None, 40, 90, 120) → 144 rules; plus for stop in (5, 8, 10, 15): `Rule(stop, ema_exit=True)`, `Rule(stop, target_pct=20, ema_exit=True)`, `Rule(stop, target_pct=30, ema_exit=True)` → 12. Total 156, no duplicates.
  - `stats(results: list[TradeResult]) -> dict` with `success_rate` (share of `ret_pct > 0`, 0–1, 3 dp), `median_return`, `mean_return`, `worst_return` (2 dp), `median_days_held` (int), `n`, `open_at_horizon` (count). Empty list → `{"n": 0}` plus `None` for the others.
  - `results_matrix(paths: list[pd.DataFrame], entries: list[float], grid: list[Rule], costs) -> dict[str, list[TradeResult | None]]` keyed by `rule.key()`, aligned to the trade list.
  - `choose(matrix, grid, idx: list[int], style: str) -> Rule | None`: scores rules on trades `idx` only; `style="safe"` filters `stop_pct <= 8`, maximises `success_rate` then `median_return`; `style="risk"` maximises `mean_return` then `median_return`. Rules with `n == 0` on `idx` are ignored; none left → `None`.
  - `walk_forward(matrix, grid, entry_dates: list[pd.Timestamp], style: str, mode: str) -> dict`: `{"oos": dict[int, TradeResult], "picks": list[tuple[str, str]], "periods": int}` (oos keyed by trade index; pick = (period label, rule key)). `mode="yearly"`: for each calendar year Y with ≥ 30 scorable trades before Y, choose on trades before Y, score that rule on trades in Y. `mode="split"`: sort by date, choose on the first 60%, score on the last 40% (one period, label `"latest 40%"`).

- [ ] **Step 1: Write the failing tests**

```python
def test_grid_has_156_unique_rules():
    g = sell_rules.build_grid()
    assert len(g) == 156 and len({r.key() for r in g}) == 156
def test_stats_of_empty_and_basic():
    assert sell_rules.stats([])["n"] == 0
    s = sell_rules.stats([TradeResult(10, 5, "target", False), TradeResult(-8, 3, "stop", False), TradeResult(2, 9, "time", False)])
    assert s["success_rate"] == 0.667 and s["median_return"] == 2.0 and s["worst_return"] == -8.0 and s["n"] == 3
def test_choose_safe_only_considers_stops_up_to_8(): # matrix where an s15 rule has higher success -> safe pick has stop_pct <= 8
def test_choose_returns_none_when_no_eligible_results(): # every s5/s8 entry None -> choose(..., "safe") is None
def test_walk_forward_never_scores_training_trades():
    # synthetic: rule A wins every trade before 2022 and loses every trade from 2022; rule B the opposite.
    # 40 trades 2018-2021, 20 trades 2022-2023. Yearly walk-forward picks A for 2022 and scores it on 2022 only,
    # so oos success for 2022 trades is 0.0 and picks[0] == ("2022", A.key()).
def test_walk_forward_skips_years_without_30_prior_trades(): # first test year is the first with >= 30 earlier trades
def test_split_mode_uses_latest_40_percent():         # 10 trades -> 4 oos results, periods == 1
```

Write each commented test body as described, building `matrix` dicts by hand (a two-rule grid is enough).

- [ ] **Step 2: Run tests to verify they fail** — same command as Task 1. Expected: FAIL (`AttributeError ... build_grid`).
- [ ] **Step 3: Implement the Task 2 interfaces** in `core/sell_rules.py`.
- [ ] **Step 4: Run tests to verify they pass** — same command. Expected: all pass.
- [ ] **Step 5: Commit**

```bash
git add core/sell_rules.py tests/test_sell_rules.py
git commit -m "feat(research): rule grid, stats, safe/risk selection and walk-forward"
```

### Task 3: Research runner and JSON (`research_sell_rules.py`)

**Files:**
- Create: `research_sell_rules.py`
- Modify: `.gitignore` (add `sell_rules_research.json`, `sell_rules_research.json.tmp`), `refresh_data.bat` (new step after "[4/12] Pre-computing exit recommendations", labelled `[4b]`, same echo/errorlevel pattern), `web/lib/desk/update-steps.ts` (add `["research_sell_rules.py"]` right after each `["precompute_exit_recommendations.py"]`)
- Test: `tests/test_research_sell_rules.py`, and any existing vitest that pins the update-step lists

**Interfaces:**
- Consumes: Tasks 1–2; `core.data_io.load_ohlcv`-style CSV reading (or plain `pd.read_csv(..., parse_dates=["Date"], index_col="Date")`); `core.rotation_trades.build(rebalance_csv, data_folder)`; `core.portfolio.DEFAULT_SETTINGS`, `_atomic_write`; ema220 = `Close.ewm(span=220, adjust=False).mean()`.
- Produces:
  - `@dataclass class Trade: ticker: str; entry_date: pd.Timestamp; entry_price: float; as_traded_exit: float | None; is_open: bool; category: str | None`
  - `load_trades(strategy: str, root: Path) -> list[Trade]` for `"momentum_edge"` (`momentum_edge_trades.csv`, category `Entry_Type`, all closed), `"ipo_edge"` (`ipo_edge_trades.csv`, category `Setup_Type`, open when `Status` or `Exit_Reason` is `"Open"`), `"monthly_rotation"` (`rotation_trades.build(root/"rebalance_log.csv", root/"data")`, open when `Result == "Open"`, category `None`).
  - `price_frame(ticker: str, root: Path, strategy: str) -> pd.DataFrame | None`: OHLCV indexed by date with `ema220`; IPO looks in `ipo_data/` then `data/nse_bse/`; others `data/nse_bse/`.
  - `buy_day_features(prices: pd.DataFrame, entry_date) -> dict`: from bars strictly before `entry_date` (the buy fills at the entry-day open, so its close is unknown): `volatility_20d` (stdev of daily % returns, last 20), `volume_surge` (last bar volume / mean of the 20 before it), `ema_distance_pct` (None with fewer than 220 bars), `price` (last close).
  - `wait_time(paths: list[pd.DataFrame], entries: list[float]) -> dict` on closes of the unmanaged path up to 250 bars: `dipped`, `recovered`, `median_days_to_recover`, `never_recovered_pct` (0–1), `median_dip_pct`.
  - `segments(features: list[dict], categories: list[str | None], category_name: str | None, safe_oos: dict[int, TradeResult], current: dict[int, float]) -> list[dict]`: tercile buckets `low/middle/high` per numeric feature (cut-offs over trades with both a feature value and a safe OOS result), plus the category feature when `category_name` is set; each row `{feature, bucket, n, safe_success, safe_median, current_success, small_sample: n < 15}`.
  - `research_strategy(strategy: str, root: Path, costs) -> dict` with the spec's JSON keys plus `skipped: {reason: count}`, `short_history: bool`, `safe_beats_current: bool`, per plan `rule_key`, `label`, `low_confidence: bool`, `times_chosen: {"chosen": int, "periods": int}`.
  - `main(argv=None, root: Path = ROOT) -> int`: writes `root/sell_rules_research.json` (`version: 1`), prints one summary line per strategy, returns 0; a strategy that fails becomes `{"error": "<Type>: <msg>"}` and the others still write.

Published plan per style = `choose` on all scorable trades; its displayed stats = the walk-forward OOS stats; `times_chosen.chosen` = number of walk-forward periods whose pick equals the published rule. `current_rule` = `stats` of as-traded net returns on the same OOS trade set as the safe plan (closed trades only); `as_traded` = the same over all closed trades. `safe_beats_current` = safe OOS success rate > current-rule success rate on that set. Momentum and Monthly use `mode="yearly"`, IPO `mode="split"` with `short_history: true`.

- [ ] **Step 1: Write the failing tests** (`tests/test_research_sell_rules.py`, synthetic `root` in `tmp_path` with a tiny trades CSV and price CSVs; monkeypatch `rotation_trades.build` where needed):

```python
def test_features_never_read_the_entry_day_or_later(): # mutate bars on/after entry_date -> features unchanged
def test_missing_price_file_is_skipped_with_reason(): # result["skipped"] == {"no_prices": 1}, other trades scored
def test_price_mismatch_trade_is_skipped():            # skipped == {"price_mismatch": 1}
def test_wait_time_counts_recovery_on_closes():        # path dips to 90 on day 3, back to 100 on day 7 -> median_days_to_recover 4
def test_segments_mark_small_samples():                # 20 trades -> each tercile n < 15 -> small_sample True
def test_open_trades_excluded_from_as_traded():        # 1 open + 2 closed -> as_traded["n"] == 2
def test_main_writes_versioned_json_and_survives_a_failing_strategy(tmp_path, monkeypatch):
    # monkeypatch research_strategy to raise for "ipo_edge" -> file has version 1, ipo_edge == {"error": ...}, rc 0
def test_json_shape_keys():                            # section has as_traded, current_rule, safe_plan, risk_plan,
                                                       # wait_time, segments, validation, trades, skipped
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv/Scripts/python.exe -m pytest tests/test_research_sell_rules.py -q -p no:cacheprovider`
Expected: FAIL (`ModuleNotFoundError: research_sell_rules`).

- [ ] **Step 3: Implement `research_sell_rules.py`**, the `.gitignore` lines, the `refresh_data.bat` step and the update-steps entries.

- [ ] **Step 4: Run tests, then the real research**

Run: `.venv/Scripts/python.exe -m pytest tests/test_research_sell_rules.py tests/test_sell_rules.py -q -p no:cacheprovider` → all pass.
Run: `.venv/Scripts/python.exe research_sell_rules.py` → one summary line per strategy, exit 0, `sell_rules_research.json` written. Record the summary lines in the ledger. Sanity: Momentum `trades` close to 144 minus skipped; `as_traded.success_rate` within 0.03 of 0.32.
Run (from `web/`): any vitest referencing `update-steps` → pass.

- [ ] **Step 5: Commit**

```bash
git add research_sell_rules.py tests/test_research_sell_rules.py .gitignore refresh_data.bat web/lib/desk/update-steps.ts
git commit -m "feat(research): sell-rule research runner writing sell_rules_research.json"
```

### Task 4: Sell plans on the Hold and exit card

**Files:**
- Create: `web/lib/desk/sell-plans.ts` (server loader + types), `web/lib/desk/sell-plans-text.ts` (pure text), `web/components/desk/sell-plans-section.tsx`
- Modify: `web/components/desk/hold-exit-card.tsx` (optional prop `plans?: SellPlans | null`, section rendered after the existing notes and before the curve disclosure; when `rec` is null but `plans` exists, still render the section), `web/app/monthly/page.tsx`, `web/app/momentum/page.tsx`, `web/components/desk/momentum/momentum-desk.tsx` (load and pass plans)
- Test: `web/tests/sell-plans.test.ts`

**Interfaces:**
- Consumes: the JSON from Task 3.
- Produces:
  - `loadSellPlans(strategy: "momentum_edge" | "monthly_rotation" | "ipo_edge", dataDir = process.env.DATA_DIR ?? "..") -> Promise<SellPlans | null>` using `loadVersionedJson(file, 1, hasShape)`; null on any problem or when the strategy has `error`.
  - `sellPlanText(p: SellPlans)` in `sell-plans-text.ts` returning every display string below.

Exact copy (constants in `sell-plans-text.ts`):
- Title: `Sell plans from past trades`
- As traded: `Made money as traded: {pct}% of {n} past trades (after charges)`
- Table columns: `["", "Current rule", "Safe plan (stop at most 8%)", "Risk plan"]`; rows `Rule`, `Success rate`, `Median return`, `Worst loss`, `Trades tested`; current-rule rule cell: `As traded (strategy's own exits)`.
- Notes: `Tested out-of-sample: each plan was chosen on earlier trades and scored on later trades it had not seen. After charges and 0.1% slippage per side, for a ₹1,00,000 position.` · `A stock can open below the stop, so the worst loss can be larger than the stop.` · `These stops act like a stop-loss order on the day's low; the strategy's own Momentum stop acts on the close and sells at the next open.`
- Per plan: `Chosen in {x} of {y} test periods`; `Low confidence: {n} trades`; unstable: `The best rule changed from period to period; treat this plan as rough.`; not better: `No sell rule with an 8% stop beat the current rule on past trades.`; null safe plan: `Not enough past trades to choose a safe plan.`; IPO: `Short history: 1 year`.
- Wait time: `If you hold through a dip: {recovered} of {dipped} trades that dipped got back to the buy price, typically in {d} trading days; {never}% had not within 250 days. Typical dip: {dip}%.`
- Segments heading `Works best on (safe plan, past trades)`; columns `["Buy-day feature", "Group", "Trades", "Safe plan success", "Current rule success"]`; feature names `Volatility (20 days)`, `Volume surge`, `Distance above 220-day EMA`, `Price`, `Entry type`, `Setup type`; rows with `small_sample` are not shown; none left → `No group has 15 or more trades yet.`
- Empty (no JSON): `Sell-plan research not run yet. It runs with Update data.`

- [ ] **Step 1: Write the failing tests** (`web/tests/sell-plans.test.ts`, fixture JSON in the test; temp dir for the loader):

```ts
it("loads a strategy and returns null for missing, broken, newer-version or errored files")
it("formats the table, notes and wait time with exact copy")
it("hides small-sample segments and shows the none-left line")
it("shows low-confidence, unstable, not-better and null-safe-plan lines")
it("never uses forbidden words") // all strings: no guarantee|no loss|100%|risk-free (case-insensitive)
it("renders inside HoldExitCard when rec is null but plans exist") // renderToStaticMarkup contains the title
```

- [ ] **Step 2: Run tests to verify they fail**

Run (from `web/`): `npx vitest run tests/sell-plans.test.ts` → FAIL (module not found).

- [ ] **Step 3: Implement** the loader, text module, section component (use `DeskTable`, `SectionHead`, `rd-note`, existing v2 classes), the card prop, and page wiring.

- [ ] **Step 4: Verify**

Run (from `web/`): `npx vitest run tests/sell-plans.test.ts tests/hold-exit-card.test.ts` → pass. `npx tsc --noEmit` → clean. Full `PYTHONUTF8=1 PYTHON_BIN=../.venv/Scripts/python.exe npx vitest run` → only the known `tests/glossary.test.ts` failure.
Start `npx next dev -p 3100`, open `/momentum` and `/monthly` at 1280×720 and 390×844, screenshot the card to `C:/Users/User/Documents/Stocks/.superpowers/audit/next-sellplans-{page}-{width}.png`, and check: no horizontal scroll, table readable, notes wrap. Stop the server.

- [ ] **Step 5: Commit**

```bash
git add web/lib/desk/sell-plans.ts web/lib/desk/sell-plans-text.ts web/components/desk/sell-plans-section.tsx web/components/desk/hold-exit-card.tsx web/app/monthly/page.tsx web/app/momentum/page.tsx web/components/desk/momentum/momentum-desk.tsx web/tests/sell-plans.test.ts
git commit -m "feat(web): sell plans from past trades on the Hold and exit card"
```

### Task 5: Full checks and handoff

- [ ] **Step 1:** `.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider --ignore=tests/test_store.py` → all pass. `.venv/Scripts/python.exe .superpowers/baseline/verify_protected.py` → functions and files unchanged (KPI drift from the uncommitted data refresh is known).
- [ ] **Step 2:** Update `docs/HANDOFF.md` and `MEMORY.md` (top section) with commits, checks, the three strategies' headline results, and next steps (sell plan saved with each buy; alerts on the plan's levels). These files are not committed (untracked/ignored).
