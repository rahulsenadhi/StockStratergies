# Today's Plan Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A `/plan` page and `ui_plan.json` that turn the user's total money, strategy shares, holdings and each strategy's saved picks into one plain list: Sell today, Buy today (shares and rupees), Keep holding; also sent by the 16:15 alerts.

**Architecture:** `core/plan.py` holds pure money rules on plain dicts. `precompute_ui_plan.py` reads saved files (`ui_monthly.json`, `ui_momentum.json`, `ui_ipo.json`, `pead_data/live_signals.csv`, `ui_portfolio.json`, `strategies_index.json`, `data/nse_bse/^NSEI.csv`, `portfolio/settings.json`) and writes `ui_plan.json`. Settings are written only by Python (`portfolio_monitor.py --plan-settings`). The web page reads `ui_plan.json`; an API route saves settings through Python.

**Tech Stack:** Python 3.13 + pandas, pytest; Next.js (see `web/AGENTS.md`), TypeScript, vitest.

**Spec:** `docs/superpowers/specs/2026-11-15-todays-plan-design.md` (its "Decisions from the builder check" override earlier sections).

## Global Constraints

- Python computes every number; TypeScript only words and lays out saved values. Plain words (memory plain-words-in-ui): no "T1", "p25", "CAGR", "out-of-sample", "median".
- Never write "sure", "guaranteed", "no loss", "risk-free", "must buy".
- Protected files are read-only (`.superpowers/baseline/checksums.txt`), including `strategies_index.json`, `run_all.py`, all backtests.
- Root `portfolio/` stays git-ignored; `ui_plan.json` (+ `.tmp`) git-ignored; writes atomic via `core.portfolio._atomic_write`.
- Defaults: shares `{"monthly_rotation": 70, "momentum_edge": 30}`; risk per trade 1.0% of total; max per stock 15.0%; default stop 15% Momentum, 10% others; "too few trades" below 30.
- Tests: `.venv/Scripts/python.exe -m pytest <files> -q -p no:cacheprovider`; web from `web/`: `npx vitest run <files>`, `npx tsc --noEmit`.

## Review Focus

1. **Total money unset or below current holdings value:** expect no buy amounts and a plain prompt / "cash 0", never negative cash or a crash. Test in Task 1.
2. **Strategy share for an id missing from the index (deleted strategy) or a new id not in settings:** expect the missing one ignored with a note and the new one at 0%. Test in Task 1.
3. **Signal with no stop or a zero/negative stop:** expect the strategy default stop, never a division by zero. Test in Task 1.
4. **A stock both a Monthly pick and a Momentum signal, or already held:** expect one buy at most, capped at 15% of total including what is held, never a re-buy. Test in Task 1.
5. **Corrupt or missing input file (any of the saved files):** expect that strategy shown as "no daily picks today" and the plan still written. Test in Task 3.

---

### Task 1: Money rules (`core/plan.py`)

**Files:** Create `core/plan.py`; Test `tests/test_plan.py`.

**Interfaces (produces):**
- `BASKET_IDS = ("monthly_rotation",)`; `kind_of(strategy_id: str) -> str` ("basket" | "signal").
- `rotation_day(calendar: list[date], today: date) -> date | None`: last trading day of `today`'s month from the Nifty calendar; if the calendar has no later dates in the month, the last calendar weekday (Mon-Fri) of the month.
- `@dataclass Holding: symbol, strategy, shares: int, value: float, price: float | None, action: str, rule: str | None, levels: dict, pnl_pct: float | None, explanation: str | None`
- `@dataclass Candidate: symbol, strategy, price: float, score: float, stop_pct: float | None`
- `build_plan(settings: dict, strategies: list[dict], holdings: list[Holding], candidates: dict[str, list[Candidate]], monthly_picks: list[str], today: date, rotation: date | None, stale: bool) -> dict` returning the `ui_plan.json` body without `version`/`generated_at`/`prices_as_of` (keys: `money`, `strategies`, `sell`, `buy`, `skipped`, `hold`, `notes`, `next_rotation`, `monthly_preview`).

Rules (exact): budget = total × share/100; strategy value = sum of its holdings' value; cash = max(total − sum(all holdings value), 0). Sells: holdings with action EXIT (non-Monthly) and, on a rotation day (`today == rotation`), Monthly holdings not in `monthly_picks`. Buys on a rotation day: Monthly picks not held, each target total×share/100/len(picks); signal buys: candidates by score desc, size = total × risk/100 / ((stop or default)/100), only while strategy value + new buys ≤ budget and cash remains; every buy capped so stock value (held + new) ≤ max_per_stock% of total; shares = floor(amount / price), skip below 1 share with reason; cash use order: Monthly first, then signals by score. Over-budget strategy: no buys, note "<Name> is above its <share>% share; no new <Name> buys until it shrinks". `stale=True`: buys listed without `shares`/`amount` and note "Prices are old. Update data first." Total money unset (None or ≤ 0): no buys, note "Enter your total money to see how much to buy." Hold lines: Monthly → "Hold until <Day DD Mon> (month-end rotation)"; Momentum → "Sell if it closes below ₹<ema220> (220-day line) or falls to ₹<hard_stop>" from `levels`; REVIEW adds "Close to its sell line - watch it"; other strategies → the holdings-check explanation.

- [ ] **Step 1: Write failing tests** in `tests/test_plan.py`, one per rule: basket equal split on rotation day; no Monthly buys off rotation day + `monthly_preview` filled; signal risk sizing (₹10,00,000, 1%, stop 15% → ₹66,666.67 → floor shares); room limit puts extra signals in `skipped`; 15% cap across held + new; no re-buy of a held stock; Monthly sell on rotation day for a dropped pick; EXIT → sell, REVIEW → hold with warning; over-budget note and no buys; cash limit and Monthly-first order; stale hides amounts; total unset; missing stop → default; rotation_day holiday case; unknown strategy id ignored with note; new index id appears at 0%; forbidden words absent from every string.
- [ ] **Step 2:** run → FAIL (ImportError).
- [ ] **Step 3:** implement.
- [ ] **Step 4:** run → PASS.
- [ ] **Step 5:** commit `feat(plan): money rules for Today's plan`.

### Task 2: Strategy ids in the ledger and monitor; plan settings writer

**Files:** Modify `core/portfolio.py` (`STRATEGIES` = `("monthly_rotation", "momentum_edge", "ipo_edge", "pead", "other")` plus ids read from `strategies_index.json` when present; `DEFAULT_SETTINGS["plan"]`; `validate_plan_settings(plan: dict, known_ids: list[str]) -> list[str]`), `core/exit_monitor.py` (any strategy other than `momentum_edge` takes the existing "No automated exit rules" path), `portfolio_monitor.py` (`_strategies`: the single strategy of all active BUYs, else `momentum_edge`; new flag `--plan-settings FILE` → validate, merge into `settings.json` under `plan`, print `{"ok": ...}`, exit 2 on rejection), `web/components/desk/portfolio/transaction-form.tsx` (strategy options: Monthly rotation, Momentum Edge, Newly listed (IPO), After earnings (PEAD), Other). Tests: `tests/test_portfolio_ledger.py`, `tests/test_exit_monitor.py`, `tests/test_portfolio_monitor.py`, web portfolio test.

- [ ] **Step 1: failing tests:** ledger accepts `monthly_rotation`; rejects `bogus`; a Monthly holding gets no Momentum EXIT; `--plan-settings` rejects shares not totalling 100, negative money, unknown id; accepts a valid block and keeps other settings keys; form renders the five options.
- [ ] **Step 2:** run → FAIL. **Step 3:** implement. **Step 4:** run → PASS (plus full `tests/test_portfolio_*.py`).
- [ ] **Step 5:** commit `feat(plan): strategy ids on purchases and plan settings writer`.

### Task 3: `precompute_ui_plan.py`, wiring and alerts

**Files:** Create `precompute_ui_plan.py`, `tests/test_precompute_ui_plan.py`; modify `.gitignore`, `master_dashboard._PRECOMPUTE_FOR` (append `precompute_ui_plan.py` after `portfolio_monitor.py` in every list), `web/lib/desk/update-steps.ts` (same), `refresh_data.bat` (step after the holdings check), `holdings_check.py` (run the plan after the monitor; add the plan message unless any failure reason exists), `core/notify.py` (`plan_message(plan: dict, today: str) -> dict | None`, key `plan:<today>:<sha1(lines)[:8]>`, `None` when no sells/buys).

**Interfaces:** `main(argv=None, root: Path = ROOT, now: datetime | None = None) -> int` writes `root/ui_plan.json`; each input read is guarded (bad file → that strategy has no picks today + note).

- [ ] **Step 1: failing tests:** builds a plan from synthetic files in `tmp_path`; a corrupt `ui_momentum.json` still writes the plan with a note; stale prices detected from the Nifty calendar vs holdings' last bar; `plan_message` lines and key; holdings_check sends the plan message only without failures.
- [ ] **Step 2:** FAIL. **Step 3:** implement + wiring. **Step 4:** PASS; vitest `tests/desk-update.test.ts` parity PASS; real run `python precompute_ui_plan.py` writes the file.
- [ ] **Step 5:** commit `feat(plan): build ui_plan.json in every update and send it with the alerts`.

### Task 4: `/plan` page

**Files:** Create `web/lib/desk/plan.ts` (loader, `loadVersionedJson(…, 1, …)`), `web/lib/desk/plan-text.ts` (plain copy), `web/app/plan/page.tsx`, `web/components/desk/plan/plan-desk.tsx`, `web/components/desk/plan/plan-settings.tsx`, `web/app/api/plan/settings/route.ts` (POST → `guardPost`, job lock, `runMonitor(["--plan-settings", file])` via `withTempJson`, then `precompute_ui_plan.py`); modify `web/lib/desk/nav.ts` (first item under "Find stocks": "Today's plan", `/plan`). Test: `web/tests/desk-plan.test.ts`.

Page order: header ("Today's plan", "Prices up to <date>"), stale banner, money line ("Your money ₹X · invested ₹Y · cash ₹Z"), **Sell today**, **Buy today**, skipped, **Keep holding**, Monthly next rotation + preview, notes, settings panel (total money; one share box per strategy with its past line; "Shares must add up to 100%"; Save).

- [ ] **Step 1: failing tests:** loader null cases; renders sections and empty lines ("Nothing to sell today", "Nothing to buy today"); stale banner hides amounts; settings validation messages; no forbidden words or jargon.
- [ ] **Step 2:** FAIL. **Step 3:** implement. **Step 4:** PASS; `npx tsc --noEmit` clean; full vitest (known glossary failure only); screenshots `next-plan-1280.png`, `next-plan-390.png` (no horizontal scroll).
- [ ] **Step 5:** commit `feat(web): Today's plan page`.

### Task 5: Checks and handoff

- [ ] Full pytest and vitest; `verify_protected` (KPI drift only); update `docs/HANDOFF.md` and `MEMORY.md`.
