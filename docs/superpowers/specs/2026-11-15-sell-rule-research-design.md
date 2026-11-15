# Sell-rule research: success rate, safe and risk sell plans (design)

Date: 2026-11-15. Status: draft for the user's approval.

## Intent and why

The user buys stocks when a strategy signals (they also check Trendlyne scores, P/B and volume first) and
wants to know, from past data: how often each strategy succeeds, when to sell for the most profit with the
fewest losses, and which kinds of stocks each strategy suits. They asked for two styles: a **safe plan**
(fewest losses; they accept at most **8% loss on a single trade**) and a **risk plan** (more profit, bigger
swings), plus a **wait time**: after a dip below the buy price, how long it typically takes to recover.

Today the app's exit research (`core/exit_analyzer.py`, protected) only tries "sell on day N", picks the day
using all trades at once (in-sample), ignores charges, and for Momentum Edge sees only 30 of 144 trades. As
actually traded, Momentum Edge made money on 32% of trades (median -10.8%), with every exit from either the
220-day EMA break (90) or the -15% hard stop (54), yet most trades were in profit at some point. The sell
rule is the largest lever.

This research is a later input to two other projects (not built here): a sell plan saved with each buy
and monitored with alerts, and the sell-rule fields of the alerts.

## Goals

- For Momentum Edge, IPO Edge and Monthly rotation, publish:
  - **Success rate as traded**: share of the strategy's own past trades that made money after charges.
  - **Safe plan**: the sell rule with the highest out-of-sample success rate among rules whose hard stop is at
    most 8%, tie-broken by median return. Report its success rate, median and mean return, worst actual loss
    (including gaps past the stop), and typical days held.
  - **Risk plan**: the sell rule with the highest out-of-sample mean return after charges, hard stop up to 15%.
    Same statistics.
  - **Current rule** (the strategy's own exit) on the same footing, as the comparison line.
  - **Wait time**: for trades that closed below the buy price at some point, median trading days until the
    close was back at or above the buy price, the share that never recovered within the horizon, and the
    median depth of the dip.
  - **Works best on**: success rate and median return of the safe plan and the current rule split by
    features known on the buy day (below), with the sample size beside every figure.
- Every number is out-of-sample (walk-forward), after Indian charges, with its trade count.
- Show the results in the app on the existing Hold and exit card (Monthly and Momentum pages), computed in
  Python only.

## Non-goals

- No change to any strategy's entry rules or backtest engines (all protected; read-only).
- No portfolio-level backtest (capital, position limits, CAGR) of the new sell rules; this is trade-level.
- PEAD (4 trades) is excluded: too few trades.
- No Trendlyne DVM, P/B or other fundamentals: no history exists. Recording them going forward is a
  separate project.
- No saving of sell plans to the ledger and no new alerts (next project).

## Anti-goals (failure even if it works)

- Any wording that promises "no loss", "safe" in an absolute sense, or "guaranteed". The safe plan is "the
  fewest losses in past trades", and the worst gap-through loss is shown beside it.
- A best rule chosen and scored on the same trades (in-sample) and shown as if it were a forecast.
- A segment result shown without its trade count, or a segment with fewer than 15 trades shown as a finding.

## Constraints

- Python owns all numbers; the web app only displays a saved JSON (existing project rule).
- Protected files (`.superpowers/baseline/checksums.txt`) are not edited, including `core/exit_analyzer.py`,
  `core/rotation_trades.py`, `run_all.py`, `precompute_exit_recommendations.py`. New code may import and call them.
- No new dependencies (pandas and numpy are already used).
- Charges: `DEFAULT_SETTINGS["charges"]` in `core/portfolio.py` (buy: STT 0.1%, stamp 0.015%, exchange,
  SEBI, GST; sell: STT 0.1%, exchange, SEBI, GST, DP charge). The DP charge is a fixed ₹15.93 per sale, so
  the research assumes a **₹1,00,000 position** to turn it into a percentage; the assumption is printed
  with the results. Plus **0.1% slippage per side**.

## Approaches considered

- **A. New trade-level research script (chosen).** Replay each past trade's daily prices after the buy,
  apply a grid of sell rules, choose rules walk-forward, save JSON, show on the card. Fast, uses all trades,
  leaves the protected engines untouched.
- B. Re-run each strategy's full backtest per sell rule. More exact on portfolio returns, but needs edits to
  protected engines and is far slower. Rejected.
- C. A one-off written report. Quicker, but not in the app and never refreshed. Rejected.

## Design

### Data

| Strategy | Trades (entry date, entry price) | Prices (OHLCV) | Buy-day features |
|---|---|---|---|
| Momentum Edge | `momentum_edge_trades.csv` (144, 2017-2026) | `data/nse_bse/` (all 144 covered) | `Entry_Type` (ATH / 52W) |
| IPO Edge | `ipo_edge_trades.csv` (127, almost all 2026) | `ipo_data/`, then `data/nse_bse/` | `Setup_Type` |
| Monthly rotation | `core.rotation_trades.build(...)` (about 152) | `data/nse_bse/` OHLCV (the `data/*.csv` files are close-only) | none |

Features computed from prices up to and including the buy day, for every strategy: 20-day volatility
(stdev of daily returns), volume on the buy day vs its 20-day average, % distance above the 220-day EMA,
and price level. Each is split into thirds (low / middle / high) using the training trades' cut-offs.

### Sell-rule simulation

- The trade is bought at its recorded entry price. Day 1 is the first trading day after the entry date.
  Horizon: 250 trading days; a trade still open at the horizon (or at the last available bar) is closed at
  that close and marked "open at horizon".
- Rule components (each rule = one hard stop + at most one profit-taking part + optional time cap + optional
  EMA exit):
  - Hard stop: 5%, 8%, 10%, 15% below entry. Triggered when the day's low touches the level; fill at the
    level, or at the open if the open is already below it (gap).
  - Profit target: +10%, +15%, +20%, +30%, +50%. Triggered when the high touches it; fill at the target, or
    at the open if the open is already above it.
  - Trailing stop: 10%, 15%, 20% below the highest close since entry, active once the trade is up 5%.
    Triggered on a close below the trail; fill at the next day's open.
  - Time cap: sell at the close of day 20, 40, 60, 90 or 120.
  - EMA exit: a close below the 220-day EMA; fill at the next day's open (the current Momentum rule).
- When a stop and a target could both trigger on the same day, assume the stop came first (conservative).
- Return per trade = (fill / entry - 1) minus buy and sell charges and slippage. A success is a return > 0.
- The grid is about 150 rules, kept small on purpose to limit overfitting.

### Walk-forward

- Momentum Edge and Monthly rotation: expanding window by calendar year. For each test year Y from the
  first year with at least 30 training trades, choose the safe and risk rules on trades entered before Y,
  then score those rules on trades entered in Y. Out-of-sample statistics pool all test years.
- IPO Edge (one year of history): split by entry date into the earliest 60% (choose) and latest 40%
  (score). Results are labelled "short history: 1 year".
- The **published plan** for each style is the rule chosen on all trades (it is what a user would use from
  now on), and the out-of-sample statistics shown beside it come from the walk-forward. If the walk-forward
  picks differ between years, list how often each rule was chosen so the user can see how stable the choice is.

### Output

- New script `research_sell_rules.py` (project root) with logic in a new module `core/sell_rules.py`. It
  writes `sell_rules_research.json` (git-ignored, like the other generated results):

```
{ "version": 1, "generated_at": "<ISO IST>", "assumptions": {"position_rupees": 100000, "slippage_pct": 0.1,
  "horizon_days": 250, "charges_as_of": "2026-11-08"},
  "strategies": { "momentum_edge": {
      "trades": 144, "history": "2017-2026", "validation": "walk-forward by year, test years 2019-2026",
      "as_traded": {"success_rate": 0.31, "median_return": -11.2, "n": 144},
      "current_rule": {<stats>}, "safe_plan": {"rule": {<components>}, "label": "...", <stats>,
      "times_chosen": "6 of 8 test years"}, "risk_plan": {...},
      "wait_time": {"dipped": 120, "recovered": 70, "median_days_to_recover": 14, "never_recovered_pct": 0.42,
                    "median_dip_pct": -9.5},
      "segments": [{"feature": "volatility", "bucket": "low", "n": 48, "safe_success": 0.6,
                    "current_success": 0.35, "safe_median": 4.1, "small_sample": false}, ...] } } }
```

  `<stats>` = success_rate, median_return, mean_return, worst_return, median_days_held, n (out-of-sample),
  open_at_horizon. (Values above are illustrative, not results.)
- Run it by hand (`python research_sell_rules.py`) and as a new step in `refresh_data.bat` (not protected)
  and in the web app's update steps for Monthly and Momentum (`web/lib/desk/update-steps.ts`), after the
  existing exit-recommendation step.
- Web: the Hold and exit card gains a "Sell plans from past trades" section: success as traded; a three-column
  table (Current rule / Safe plan / Risk plan) with the rule in words, success rate, median return, worst
  loss and trades tested; the wait-time line; and a "Works best on" table listing only segments with at
  least 15 trades. Wording rules: "past trades", "out-of-sample", no promises; the worst loss is always shown
  beside the safe plan's 8% stop. A missing or old JSON shows the existing empty-state pattern.

## Decisions from the builder check (author's calls; the user can overturn any)

1. **Current rule = the recorded trades' own exits**, net of the same charges and slippage, for every
   strategy (Monthly: dropped at a rebalance; IPO: SMA10 trail with partial booking; Momentum: close below
   the 220-day EMA or a close 15% below entry, both filled at the next open). It is the "as traded" line, so
   the simulator does not reproduce those exits. The grid's EMA component stays as one option among others.
2. **Entry price = the recorded `Entry_Price`.** Momentum and IPO already record the next-day open fill on
   `Entry_Date`; Monthly records the rebalance-day close. The simulated path starts on the first trading day
   after `Entry_Date`.
3. **Stop convention differs on purpose.** Simulated stops act on the day's low (a stop-loss order placed with
   the broker) and fill at the open on a gap; the recorded Momentum stop is close-based, filled at the next open,
   which is why recorded stop exits reach -16% to -19%. The card says which is which.
4. **Low confidence.** A plan whose out-of-sample trade count is below 30 is published with a "low confidence:
   N trades" label. When the safe plan is no better than the current rule out-of-sample, it is still shown,
   with the plain line "No sell rule with an 8% stop beat the current rule on past trades."
5. **Open trades.** Trades still open in the trade files are left out of "as traded". In the simulation, a
   trade needs at least 20 bars after entry; a trade that reaches the last bar still open closes at that
   close and counts in `open_at_horizon`.
6. **Short price history.** The EMA component and the "% above the 220-day EMA" feature apply only to trades
   with at least 220 bars before entry (IPO prices: `ipo_data/` first, then `data/nse_bse/`). Without it, an
   EMA rule acts as the same rule minus the EMA part, and the trade sits out of that feature's segments.
7. **Wait time is measured on the unmanaged price path** (holding through, ignoring any sell rule), using
   closes for both the dip and the recovery, within the 250-day horizon. It answers "if I hold through a dip,
   how long until I am back at my buy price".
8. **Unstable choice.** Beside each published plan: "chosen in X of Y test years". When X/Y is below half, the
   card adds "the best rule changed from year to year; treat this plan as rough".
9. **Position size stays at the ₹1,00,000 assumption** for the DP charge; actual trade sizes are not used.

## Left to the builder

- Exact rule labels in words (for example "Sell at +20%, stop at -8%, or after 60 days").
- How the card fits the extra section at 1280x600 and phone width (follow the v2 desk styles and the fit audit).
- Whether the IPO page shows the card (the IPO page is not built yet; the JSON includes IPO either way).

## Testing

- Unit tests for the simulator on hand-built price paths: stop hit, gap below stop fills at the open,
  target hit, gap above target, same-day stop and target picks the stop, trailing activation and trigger,
  time cap, EMA exit, horizon close, charges applied once per side.
- Walk-forward test with synthetic trades: a rule that only works in the training years must not score well
  out-of-sample.
- Feature tests: no feature reads a bar after the buy day.
- A JSON shape test, and web tests for the card text (no forbidden words, sample sizes shown, small segments hidden).
