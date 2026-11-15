# Today's plan: one list of what to buy, hold and sell (design)

Date: 2026-11-15. Status: draft for the user's approval. The user asked Claude to decide the money rules "as an expert";
every rule below marked *(Claude's call)* can be changed by the user.

## Intent and why

The user's goal is to grow their money. They want to open one page each day and see, in plain words, what to buy, how
much money to put in each, how long to hold, and what to sell, across all strategies, so decisions are fast. They chose
**one money pot**: they enter their total money and a split between strategies, and get one combined list. Strategies
added later must appear automatically.

## Goals

- A new desk page **Today's plan** (`/plan`) listing, in this order: **Sell today**, **Buy today**, **Keep holding**,
  each line with the stock, shares and rupee amount, the strategy, and the rule in plain words ("hold until Fri 26 Dec",
  "sell if it closes below ₹1,993 or falls to ₹1,872").
- One pot: total money (including what is already invested), split by strategy share; invested value and cash left shown.
- Works for every strategy in `strategies_index.json`, now and later.
- The daily 16:15 holdings check also sends the plan's sell and buy lines by Telegram and email.
- Plain words throughout (memory: plain-words-in-ui). Decision first.

## Non-goals

- No orders placed, no broker connection. The user buys and sells.
- No change to strategy entry or exit rules or to backtest engines (protected).
- No Trendlyne or fundamentals filters yet (separate research project; results feed in later if they help).
- No intraday prices: the plan uses the last completed close.

## Anti-goals

- Wording that implies certainty ("sure", "guaranteed", "no loss").
- Buy amounts shown on stale prices (see Freshness).
- A strategy getting money the user did not give it (new strategies start at 0%).
- Hidden concentration: one stock taking a large part of the money through two strategies.

## Money rules *(Claude's calls; editable)*

| Rule | Default | Why |
|---|---|---|
| Strategy shares | Monthly 70%, Momentum 30%, IPO 0%, PEAD 0%, new strategies 0% | Monthly: best record (~21%/yr, worst fall -12%) but only 3 years; Momentum: 9 years but ~9%/yr (no better than Nifty) and -30% falls; IPO ~2%/yr; PEAD 4 trades |
| Shares must total | 100% | One pot; save is refused otherwise |
| Basket strategies (Monthly) | equal split of the strategy's money across its N picks (5 -> 14% each) | Matches how the strategy was tested |
| Signal strategies (Momentum, IPO, PEAD, created ones) | risk-based size: each trade risks at most **1% of total money** at the strategy's stop; size = 1% x total / stop % | Caps the damage of one bad trade; Momentum stop 15% -> 6.7% per trade |
| Room per signal strategy | as many trades as fit in its share at that size (30% / 6.7% -> 4) | Extra signals are listed as "skipped: no free room" |
| Max in one stock | 15% of total money, across all strategies | Concentration limit |
| Share rounding | whole shares, rounded down; skip a buy below 1 share | Real orders |

Defaults live in `portfolio/settings.json` under `plan` (merged like the existing settings):
`{"total_money": null, "shares": {"monthly_rotation": 70, "momentum_edge": 30}, "risk_per_trade_pct": 1.0,
"max_per_stock_pct": 15.0}`. With `total_money` unset the page asks for it and shows no amounts.

## Strategy kinds and feeds

Every strategy is one of two kinds, declared by a new optional field `plan_kind` in `strategies_index.json`
(`"basket"` or `"signal"`; missing means `"signal"`):

- **Basket** (Monthly): hold the top N on a schedule. Today's picks = Monthly top 5 (`ui_monthly.json` `top5`, else
  `live_rankings.csv` ranks 1-5). Rotation day = last trading day of the month (see decision 1); between rotation
  days the plan only says "hold until <next rotation day>". On a rotation day: sell holdings no longer in the top 5, buy
  new entrants, keep the rest.
- **Signal** (Momentum, IPO, PEAD, created strategies): buy on a fresh signal, sell on the strategy's exit rule.
  - Momentum: buy candidates = saved signals whose action is "Buy now" (`ui_momentum.json`); exits = the existing
    holdings check (`ui_portfolio.json` EXIT rows; REVIEW rows appear under Keep holding with the warning).
  - IPO: buy candidates from `ui_ipo.json` signals with a buy action; exits from its own rule (SMA10 trail / hard stop)
    are not monitored yet, so IPO holdings show "check on the IPO page" until a monitor exists. *(Claude's call: IPO is
    0% by default, so this gap does not block v1.)*
  - PEAD: candidates from `pead_data/live_signals.csv`; same monitoring gap as IPO.
  - A strategy with no saved daily picks shows "No daily picks from this strategy yet" in settings and contributes nothing.
- Each strategy's stop for sizing: Momentum 15%, IPO and PEAD from their backtest config if available, else 10%;
  created strategies 10% unless their spec sets one. *(Claude's call.)*

Holdings: positions from the existing ledger (`ui_portfolio.json`). A holding belongs to the strategy recorded on its
BUY; the 7 opening balances are Momentum, as the monitor already treats them. Holdings are never bought again.

## Freshness

The plan states "prices up to <date>". If the newest price is more than 1 trading day older than the last completed
session (Nifty calendar, as the holdings check uses), a banner says "Prices are old. Update data first." and buy amounts
are hidden; sells still show.

## Approaches considered

- **A. Python builds `ui_plan.json`; the page reads it (chosen).** One step reads every strategy's saved picks, the
  holdings and the settings, applies the money rules and saves the plan. Keeps "Python does the numbers", runs in every
  update path and in the 16:15 check, and the alerts reuse the same lines.
- B. Compute the plan in the web page from the saved files. Rejected: breaks the project rule that Python computes.
- C. Add a plan box to each strategy page. Rejected: not one pot or one list.

## Design

- `core/plan.py`: pure functions (feeds per kind, sizing, concentration cap, rotation day, freshness) on plain dicts.
- `precompute_ui_plan.py`: reads the files above and `portfolio/settings.json`, writes `ui_plan.json` (version 1,
  git-ignored, atomic). Added to every update list (`master_dashboard._PRECOMPUTE_FOR` and web `update-steps.ts`, after
  `portfolio_monitor.py`), to `refresh_data.bat`, and run by `holdings_check.py` after the monitor.
- Settings writes go through Python (project rule): `portfolio_monitor.py --plan-settings FILE` validates and saves the
  `plan` block (total money > 0, shares 0-100 summing to 100, known strategy ids), then rebuilds the plan.
- Web: page `/plan` (nav item "Today's plan" first under Find stocks), API route for saving settings (calls the Python
  writer, like the existing portfolio routes), a settings panel (total money, one share box per strategy with its past
  results line: yearly growth, worst fall, years or trades of data, or "too few trades to judge").
- Alerts: `core/notify.py` gains a plan message (key `plan:<date>`) with the sell and buy lines, sent once a day when
  the plan has any action.

`ui_plan.json` sketch:
```
{ "version": 1, "generated_at": "...", "prices_as_of": "2026-11-13", "stale": false,
  "money": {"total": 1000000, "invested": 704000, "cash": 296000},
  "strategies": [{"id": "monthly_rotation", "name": "Monthly rotation", "kind": "basket", "share_pct": 70,
                  "budget": 700000, "past": "about 21% a year, worst fall -12%, 3 years of data", "has_feed": true}],
  "sell": [{"symbol": "PFOCUS.NS", "shares": 358, "strategy": "momentum_edge", "why": "Fell 15% below your buy price"}],
  "buy":  [{"symbol": "INFY.NS", "shares": 92, "amount": 140000, "price": 1521.5, "strategy": "monthly_rotation",
            "hold": "Hold until Fri 26 Dec (month-end rotation)"}],
  "skipped": [{"symbol": "X.NS", "strategy": "momentum_edge", "why": "No free room in Momentum's 30%"}],
  "hold": [{"symbol": "APLAPOLLO.NS", "shares": 20, "pnl_pct": 4.2, "strategy": "momentum_edge",
            "rule": "Sell if it closes below ₹1,993 (220-day line) or falls to ₹1,872"}],
  "notes": ["..."] }
```

## Decisions from the builder check (Claude's calls; these override anything above that conflicts)

1. **Monthly rotation day = the last trading day of the month** (the backtest uses month-end resampling), not "last
   Friday". On that day, after the close, the plan lists sells (holdings no longer in that day's top 5) and buys (new
   entrants), to be placed the next morning. On other days the plan does not tell the user to buy from the mid-month
   ranking (untested); it shows "Next Monthly rotation: <date>" and "Current top 5 (may still change): …".
2. **Holdings belong to the strategy on their BUY transaction.** The ledger accepts the strategy ids in use
   (`monthly_rotation`, `momentum_edge`, `ipo_edge`, `pead`, created ids, `other`); the Add purchase form gets a
   strategy choice (default from where the user came, e.g. the Momentum "I bought this" link). Opening balances and
   BUYs without a strategy count as Momentum, as the holdings check already treats them. `other` holdings appear under
   Keep holding with their holdings-check signal and count toward invested money, not toward any strategy's share.
3. **No sell is forced by money rules.** Strategy budgets use current value. A strategy above its share gets no new
   buys and a note ("Momentum is above its 30% share; no new Momentum buys until it shrinks"). The 15% one-stock limit
   only limits new buys. Only strategy exit rules create sells.
4. **Buys are limited by cash** (total money minus current value of holdings). Order: Monthly rotation buys first, then
   signal buys by the signal's score, highest first. Sale proceeds from today's sells are not counted until settled; the
   plan notes "after today's sales settle you will have about ₹X more".
5. **Momentum buy candidates = saved signals whose action is "BUY NOW".** Sizing uses each signal's own stop
   (`stop_pct` / `stop_price`) when present, else the strategy default (Momentum 15%, others 10%).
6. **Past-results line comes from `strategies_index.json` `kpis_inline`** (one source for every strategy, including
   created ones): yearly growth, worst fall, years of data from the equity file. Fewer than 30 trades → "Too few trades
   to judge".
7. **`plan_kind` is not added to `strategies_index.json`** (a protected file). `core/plan.py` holds the mapping:
   `monthly_rotation` → basket; every other id → signal.
8. **Monthly holdings get no extra stop** (the tested rule has none): "Hold until <rotation day>", with gain/loss shown.
9. **Alerts:** the plan message key is `plan:<date>:<short hash of its lines>`, so a plan that changes later the same
   day is sent again; when the 16:15 check reports a problem (stale prices or a failed step) the plan message is not
   sent, only the problem message.

## Left to the builder

- Exact layout of the page at 1280x600 and phone width (v2 desk styles; fit audit).
- Wording of each "why" and "hold" line, within the plain-words rule.
- Which existing component shows the past-results line.

## Testing

- Sizing: basket equal split; signal risk sizing; room limit and "skipped"; 15% cap across two strategies; rounding
  and the sub-1-share skip; shares not totalling 100% rejected; total money unset.
- Rotation day: last trading day of the month from the Nifty calendar, including a month ending on a holiday (use the last trading
  day before it).
- Holdings: not re-bought; EXIT -> Sell; REVIEW -> Keep holding with warning; opening balances treated as Momentum.
- Freshness: stale prices hide buy amounts, keep sells.
- New strategy in the index with no feed -> listed at 0% with "No daily picks yet", contributes nothing.
- Web: page renders all sections and empty states; settings validation messages; no forbidden words.
