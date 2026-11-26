# Factor research (project 2) — design

Date: 2026-11-26. Branch `redesign/nextjs-desk`. Follows the company-history project
(`2026-11-15-fundamentals-history-design.md`), whose saved history this reads.

## Intent

The user wants to know which company-report checks (sales growth, profit growth, cash flow,
debt, valuation, ...) would have improved their strategies' buys, judged only on what was
knowable on each buy date. The answer decides which checks the Stock check page (project 3)
shows as trusted, and may later justify adding a check to a strategy (a separate decision).

The user asked for "100 percent success". No check can deliver that; a check tuned until the
past shows 100% wins only memorises the past and fails on new trades. The accurate goal is
checks that raise the odds consistently, year after year, reported with honest counts.

## Goals

1. For Momentum Edge, Monthly rotation and IPO Edge, build the set of **all signals** the
   strategy's own entry rules produced in the past (not limited by cash or position count),
   each with its outcome under the strategy's own exit rule, after charges.
2. Tag each signal with company-report checks computed from the frozen company-history
   snapshot as of the signal date (estimated mode).
3. For every check: compare signals that pass vs fail (vs unknown) — win rate, average and
   median return, counts — overall, per year, and in an earlier/later split.
4. Give each check a plain verdict: **Helped**, **Mixed**, **Did not help**, or **Too few
   cases**, with "helped in X of Y years".
5. Repeat the comparison on the trades actually taken, as a second view.
6. Save results as `factor_research.json` (git-ignored) for project 3, and print a plain summary.

## Non-goals

- No change to any strategy's entry or exit rules, backtests, KPIs or protected code.
- No web page in this project (project 3 shows the results).
- PEAD (4 trades, no replay of its rules here): listed as "not enough history".
- No price-to-book (history lacks book value per share / share count) and no Piotroski
  checks whose inputs Screener's public pages lack; they are listed as "not available".

## Anti-goals (failure even if it runs)

- Thresholds tuned on the same past they are judged on, or many variants tried and the best
  one reported. Thresholds are fixed below before any result is seen.
- Unknown data counted as pass or fail. Unknown is its own group.
- Claims of certainty: every verdict carries counts, the years it covers and the data limits
  (estimated dates, restated numbers, delisted companies mostly missing).
- A check judged on today's numbers for a past signal (look-ahead).

## Constraints

- Python computes; outputs are files the web app reads later. Run with `.venv` Python.
- Protected functions may be imported and called, never edited (`.superpowers/baseline/
  protected-functions.json`), e.g. Momentum `_entry_eligibility`, `validate_sequential_signals`.
- Company history is read only through `core.fundamentals_store.as_of(..., mode="estimated",
  snapshot_id=...)` on one explicit frozen snapshot, recorded in the output.
- Charges and slippage: the same `core.sell_rules.cost_pcts` inputs research_sell_rules.py uses.
- Plain words in all user-facing text (see memory: plain-words-in-ui).

## Approaches considered

1. **Actual trades only** — simple and exactly what the user lived through, but only 10-15
   trades a year per strategy; "X of Y years" would mostly measure luck.
2. **All signals from the strategy rules (chosen)** — replays each strategy's entry rules on
   every past date without the cash limit, so each check is judged on hundreds to thousands
   of cases. Costs more compute and a faithful replay of each strategy's rules.
3. **All stocks, fixed holding period** — largest sample, but tests "is this a good stock"
   rather than "does this check improve *our* buys"; rejected as off-target.

The user handed over the how ("do what's best and accurate"); approach 2 is the builder's call,
with approach 1 kept as the second view (goal 5).

## Signals and outcomes per strategy

- **Momentum Edge:** for every ticker in the backtest's price universe, every bar where the
  backtest's own eligibility and sequential-signal checks pass **and the Nifty market-trend
  gate (`use_regime_filter`) allows new entries** is a signal, entered as the backtest enters.
  The sequential check copies the backtest exactly (a pattern stays valid once it first passes).
  Outcome: a faithful copy of `run_backtest`'s own exit logic — 15% stop judged on the close and
  sold at that close, close below the 220-day average sold at the next open, no time limit —
  after charges. It is *not* the `core/sell_rules.py` rule, which differs (intraday stop,
  250-day cap). A ticker that signals again while its simulated position is open does not
  create a second signal. Parity test: every actual Momentum trade appears among the signals
  with the same entry date and, where prices allow, the same exit date and return.
- **Monthly rotation:** at every month-end, every stock the strategy scores is an event,
  using the same relative-strength formula and the same stock list as `step2_backtest_momentum`,
  but on the longer `data/nse_bse` price files (from 2016) instead of `data/*.csv` (from late 2023
  only, which would allow at most three years and so never a verdict). Parity test: on the
  overlapping months the ranks match the backtest's. Outcome = next month's return after
  charges. Main comparison inside the top 10 (the top 5 are what the strategy buys). The stock
  list is today's Nifty 50 names, so earlier years carry survivorship bias; stated in the output.
- **IPO Edge:** every setup the per-stock simulation (`ipo_edge_backtest.simulate_stock_trades`)
  produces, before any portfolio-level cash limit; outcome = that simulated trade's result.
  The backtest's "listed within the last 252 trading days" filter is measured at each signal
  date rather than today, which is what the rule means for past signals. IPO price history is
  mostly 2024-2026 and new listings have little report history, so IPO will most likely end as
  "Too few cases". That is the honest result; the yearly unit is not shortened to force a verdict.

Win = return after charges above zero.

**Still-open signals** (no exit by the last saved price) are left out of win rates and returns
and counted as "still open". A year where more than a quarter of its signals are still open
does not count towards a verdict (otherwise quick stop-losses would dominate recent years).

## Checks (fixed in advance)

All use the latest annual figures whose estimated availability date is on or before the signal
date, on one accounting basis per company (consolidated where present), comparing the latest
year with the year before. "Unknown" when an input is missing, ambiguous or incompatible
(the readiness rules from `core/fundamentals_quality.py`).

1. Sales grew (latest year sales > previous year).
2. Net profit grew.
3. Profitable (net profit > 0).
4. Return on assets improved (net profit / total assets up).
5. Operating cash flow positive.
6. Cash flow above profit (operating cash flow > net profit).
7. Asset turnover improved (sales / total assets up).
8. Borrowing fell relative to assets (borrowings / total assets down). Our own check, not
   Piotroski's long-term-debt test, and named as such.
9. Operating margin improved (where the company reports it; banks unknown).
10. **Quality count:** number of checks 1-8 passed, grouped 0-3 / 4-5 / 6-8 (unknown when
    more than two of the eight are unknown).
11. **Valuation (P/E):** signal-day close / latest annual EPS. Groups: loss-making, cheap /
    middle / expensive by thirds of that strategy's signals in the same calendar year
    (relative, so market-wide P/E swings do not decide it).

**Banks and other financial companies** (companies whose reports have `deposits` or
`financing_profit` rows — the same test `core/fundamentals_quality.py` uses) are computed for
checks 1-3, 5, 6 and P/E, with `revenue` standing in for sales; these checks are not ambiguous
for them, so this research overrides the generic readiness flag for those checks only. Asset
turnover, borrowing and margin are "unknown" for them, so their quality count is unknown.
They stay in the main pass/fail groups; the output also gives their counts separately.

## Verdict rules (fixed in advance)

For each strategy and check, per calendar year with at least 10 passing and 10 failing signals:
the check "helped that year" when passing signals had both a higher win rate and a higher
average return than failing ones.

- **Helped:** helped in at least 70% of qualifying years, at least 4 qualifying years, and
  passing beat failing on average return in both the earlier and the later half of the years.
- **Did not help:** helped in at most 30% of qualifying years.
- **Too few cases:** fewer than 4 qualifying years.
- **Mixed:** everything else.

Each verdict line also shows: signals passing / failing / unknown, win rate and average return
for each, and the years covered. With 11 checks there is a real chance one looks good by luck;
the summary says so in plain words.

## Output

`factor_research.json`: snapshot ID and mode, generation time, data limits text, and per strategy:
signal counts by year, per check the overall/yearly/half comparisons, verdict and the
actual-trades view. Script `research_factors.py`; a summary printed in plain words.

When it runs: on demand, and once after each company-history snapshot (the builder decides
whether that is an update-list step or a manual step; it must not slow down price updates).

## Calls made by the designer (user delegated the how)

- Momentum includes the market-trend gate; outcome uses the backtest's own exit logic.
- Monthly runs on `data/nse_bse` prices to reach enough years; ranks checked against the backtest.
- IPO's age filter measured at each signal date; likely "Too few cases", reported as such.
- Still-open signals excluded and counted; years with over 25% still open do not vote.
- Financial companies computed for the checks that mean the same for them.
- The actual-trades view will mostly say "Too few cases" (about 14 Momentum trades a year).

## Left to the builder

- Exact module split (signal replay per strategy, check computation, scoring, report).
- How to make the replays fast (reuse cached indicators/parquet; share price loading).
- Parity tests proving the replays reproduce the backtests' actual trades as a subset.
- Whether the run is an update step or manual (must stay off the price-update critical path).
