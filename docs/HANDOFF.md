# Shared handoff: Codex and Claude Code

## Update 2026-12-03 night (Claude Code) - PEAD market check stays information only (no rule change)

- User chose "PEAD market check": test "buy only when Nifty is above its 200-day average" as a PEAD rule.
- research_pead_market.py -> pead_market_research.json. Long test (live-like, vs Nifty per trade):
  2008-2014 up +1.9% / down -1.6%; 2015-2020 up +1.2% / down +2.2% (opposite); 2021-2025 up +6.6% / down -4.4%.
  The overall +4.3% / -1.4% gap comes from 2008 and 2021-2025. Exact live rule 2021-2026: 30 picks with Nifty above
  (+14.4%, win 83%), 15 below (+13.1%, win 67%) - the filter would have dropped 15 winning-on-average trades.
  2021-2026 decile-10 results (research_edge_filters): above +4.4% vs below +3.1%, not reliable.
- Decision: not a buy rule (fails the "holds in every era" test used for the 1 Dec filters). Live rule unchanged.
- PEAD page text (web/lib/desk/pead-text.ts): the market note now says it is not a buy rule and why; the evidence
  takeaway no longer says "be careful when the market is weak". Tests added in web/tests/desk-pead.test.ts.
- Checks: vitest 490 passed, 5 skipped; tsc clean; eslint clean on the changed files.

## Update 2026-12-03 later (Claude Code) - "What to buy" on every strategy page; PEAD page rebuilt; IPO list fixed

- User: "ok do what all is needed and the pead , monthly rotation and IPO stratergy doesnot filter and tell what to buy
  and pead is UIUX dont understand use mobbin and 21st dev mcp if required ... and even stock check doesnt have update
  button". Mobbin needs a login (authenticate tool only) and no 21st MCP is connected, so no Mobbin/21st screens were
  inspected; the pages reuse the v2 Research Desk components instead.
- IPO: the live screener looped over a hard-coded list of 15 IPOs from 2024 (all older than a year), so it showed 0
  stocks. master_dashboard._compute_ipo_signals now scans every ipo_data/*.NS.csv (names from ipo_summary.csv);
  the online PE lookup runs only for Live Breakout / Watch Zone rows. Today: 111 IPOs, 10 Live Breakout. The live
  label matches the backtest entry (close above the level, volume 1.5x, above EMA10; no limit on how far above).
- New shared BuyCard (components/desk/buy-card.tsx): "What to buy" at the top of PEAD, IPO and Monthly.
  IPO: Live Breakout stocks best score first + "not proven" note; filter tabs All / Buy now / Watch / Forming / Avoid.
  Monthly: the 5 month-end picks with "keep until" the next rotation; held card column renamed "Rank so far this
  month" (the ranking is month-to-date).
- PEAD page (/screener) rebuilt: precompute_ui_pead.py -> ui_pead.json (picks with what the rule did: buy_now /
  skipped / holding / sold / no_prices; funnel of the buy rule's checks; recent results; Nifty vs 200-day average;
  recent + 2008-2025 evidence). Web: lib/desk/pead(-text).ts, components/desk/pead/pead-desk.tsx. The old screener
  is kept under "Advanced". Step added to master_dashboard _PRECOMPUTE_FOR["PEAD"], update-steps.ts, refresh_data.bat.
- research_pead_long.py now records market_up (Nifty above its 200-day average on the reaction day) and reports
  live_like_market_up/down (2,292 trades +4.3% vs Nifty; 631 trades -1.4%).
- Compare: Momentum and PEAD cards (and the Momentum page) carry the long-history result as a research warning.
- Stock check: "Update Stock check" button (new update job "Stock check" = precompute_stock_check.py; also runs last
  in "Update all data", as refresh_data.bat does). Not part of the Streamlit parity list.
- Checks: pytest 1064 passed, 3 skipped; vitest 488 passed, 5 skipped; tsc clean; eslint: only old errors in
  lib/data/strategies.ts and tests/fit (untouched). Browser (dev server on 3100): PEAD, IPO, Monthly, Stock check
  pages render, no console errors.

## Update 2026-12-03 (Claude Code) - long history (B + C): Momentum and PEAD on 2005-2026 NSE data incl. dead companies

- User: "ok , post that can you do this for pead and also suggest what to buy".
- Data (all research only, gitignored): data/nse_bhavcopy (every NSE day 2005-2026); data/nse_actions (NSE
  corporate-actions list, 1,218 bonuses/splits); data/nse_long (5,438 stocks 2005-01-03..2026-12-02, adjusted;
  TCS/INFY/RELIANCE split checks pass; 471 one-day falls of 40%+ left, listed in _actions.json); data/nse_results
  (NSE results filing times, 109k company-quarters 2008..Jan 2025 - NSE moved results to "Integrated Filing" from
  Feb 2025, the old list has only stragglers after that).
- Memory: builder (research_bhavcopy_panel.build) now goes one year, then one stock, at a time; the Momentum long
  test streams one stock at a time (--portfolio loads only ever-buyable stocks as float32; not run yet).
- PEAD long (research_pead_long.py -> pead_long_research.json, trades in data/pead_long_events.csv): surprise =
  reaction-day move minus Nifty (no EPS, quality, P/B or size checks); top 10% vs the 365 days before; buy next
  open, sell after 60 trading days or before the next result. 2,923 trades 2008-2025: +5.2% per trade after
  charges (likely 4.3..6.1), +3.1% over Nifty (2.3..3.9), win 56%. Bottom 10%: -1.5% over Nifty. 2008-2020 only
  +1.0% over Nifty (-0.1..2.2, unproven); 2021 on +5.1%. Companies gone today: -2.5% over Nifty (288 trades).
  Ad-hoc check (not in the script, chosen after seeing the years): Nifty above its 200-day average on the result
  day: +4.3% over Nifty (2,292 trades); below: -1.4% (631).
- Momentum long (research_momentum_long.py -> momentum_long_research_2005_2017.json / _2015_2026.json; per
  signal after charges, no cash limit; point-in-time Rs 50 / 100k volume checks): before 2017 (never tuned) 87
  signals, +3.5% avg (-2.3..9.7), win 34% - unproven. 2017 on 253 signals, +10.4% (4.9..16.8), win 42% - strong,
  but mostly 2021 and 2023; 2024-2026 negative. Gone companies 18 signals. Caveat: signals still open at a window
  end are left out (biases the last year of each window down; 2017 in the first window, 2025-26 in the second).
- Today (prices 1 Dec): no Momentum BUY NOW or Safe play (16 forming), no PEAD buy (0 qualified), Momentum
  market filter off; Monthly next on 31 Dec. Plan sells: ANDHRSUGAR, APLAPOLLO, PFOCUS (stop), BHARATGEAR,
  MAHLOG (220-day line).
- Checks: pytest 1052 passed, 3 skipped.
- Next ideas (user to choose; strategy files unchanged): PEAD market filter (Nifty > 200-day) as an option;
  show these long-history ranges on /compare; PEAD results 2025+ from NSE Integrated Filing; Momentum portfolio
  run with --portfolio when memory allows.

## Update 2026-12-02 night (Claude Code) - honest ranges (E) and Monthly without hindsight (A)

- User: "do what ever you think is best and its matter of money and sensitive". Chosen order: A + E, then B, then C.
- E (2869517): core/evidence.py (Wilson win-rate range, bootstrap average range with fixed seed, verdict rules fixed
  in advance: too_few <30, loses, unproven, some <100, strong). precompute_ui_compare adds evidence per strategy
  (closed trades; Monthly uses monthly account changes). Compare cards show verdict + ranges, note "before charges,
  rules tuned on these years". Today: Monthly some (35 months), IPO not proven (96), Momentum some (66, avg +19%,
  likely +7 to +33%), PEAD some (45, win 78% likely 64-87%, avg +13.9% likely +7.8 to +21.1%).
- A (bc44961): research_monthly_longer.py, Monthly rule 2017-2026 on data/nse_bse: today's Nifty 50 (hindsight)
  20.3%/yr, worst -27.5%; 50 most-traded known each month (no hindsight) 9.0%/yr, worst -65.9%, not proven;
  Nifty 11.9%/yr. Worst months checked (Mar 2020, Jan 2025 small-cap fall): real. Minor data issues: HEG/HEGAM
  duplicate, HFCL missing a price. A "Read before investing" warning (from monthly_longer_research.json) now shows
  on the Monthly page and its Compare card. The live Monthly rule is unchanged.
- Checks: pytest 1016 passed, 3 skipped; vitest 475 passed, 5 skipped; tsc/eslint clean; next build ok; browser:
  warning on /monthly and /compare, no page errors.
- Next (B): longer Momentum history incl. delisted stocks from NSE bhavcopy archives (multi-hour download; design a
  resumable downloader first), then C (PEAD by result-day price reaction; needs old result dates), then a
  point-in-time Nifty 50 list for Monthly. Gotcha: stopping a `next start` task leaves node on the port; stop the
  PID (only ones whose command line is in this repo's web folder).

## Update 2026-12-02 evening (Claude Code) - dead menu links fixed; IPO and Compare pages; data-depth research

- User: Browse strategies, Create a strategy, IPO, Stocks to review, Understand past trades, Compare past results
  "does not work"; also asked to research backtesting on more stocks (PEAD 45 trades is not enough proof).
- Cause: those 6 nav items had href null -> opened Streamlit at localhost:8500, which is not running.
  Fixed in 1ce2e6f: /leaderboard, /strategy/new, /suggestions, /insights (pages existed, never linked); new /ipo
  page (IPO plan Task 4) and new /compare page (precompute_ui_compare.py -> ui_compare.json: calendar-year return,
  worst fall, "No trades" years, full years that beat Nifty, growth chart; runs after Home in every update path).
  Browser check on a fresh build: all 6 links open their page, no console errors.
- Data census (for the research answer): PEAD 7,898 results from 457 stocks, 2021-2026 only (Yahoo quarterly EPS);
  decile 10 = 752 -> P/B <= sector median 284 -> quality high + not large 62 -> 45 bought. 43% of results have
  unknown quality, 45% unknown size. The Screener store (2,549 companies) has quarterly EPS only from 2023 (company
  pages show ~12 quarters), so it does not lengthen PEAD history. Price files (data/nse_bse, 2,659) start 2016.
  Monthly data/ starts 2023-12 (57 files). IPO_UNIVERSE is 15 hard-coded IPOs. Win-rate 95% ranges: PEAD 78% of 45
  -> about 64-87%; Momentum 45% of 66 -> about 34-57%.
- Open: user to pick which data-depth work to build (see the chat answer: longer price history incl. delisted
  stocks via bhavcopy, result-day-reaction PEAD, Monthly from 2010, all NSE IPOs, signal-level stats with ranges).

## Update 2026-12-02 later (Claude Code) - Safe play in Today's plan, commits, end-to-end check

- User: "ok complete building the who application end to end".
- Today's plan: Safe play signals (ui_momentum safe_play + high52) feed momentum_edge candidates after BUY NOW
  breakouts (core/plan Candidate.safe_play_level; sort key puts breakouts first). Buy row has safe_play +
  breakout_level; hold text gives the 6% stop and the 52-week high. Web shows "Momentum · Safe play".
- Momentum rail "I bought this" on a Safe play stock opens /portfolio?...&plan=safe_play with that plan picked.
- Commits (not pushed): 2f51c2e research scripts + results; 78bbb54 entry filters, Safe play, PEAD filters and
  next-open plan buys (code, tests, web); ff391b1 data re-run + daily price refresh; plus this handoff.
- Checks: .venv pytest 998 passed, 3 skipped; web vitest 468 passed, 5 skipped; tsc + eslint clean; next build ok.
  Browser (fresh build on port 3101): 15 pages 200 with no console or page errors; Momentum tabs show Safe play;
  the Safe play buy link selects the Safe play sell plan. Real append into a scratch portfolio folder (not the real
  portfolio): KAJARIACER safe_play frozen with 52-week high 1241.31 (matches the scanner), stop 1128, HOLD/waiting.
- Note: an older Next.js server from 25 Nov (PID 5280) still listens on port 3100 and serves the old build;
  restart it to see the new code.
- Open (user): push the branch; re-baseline protected checksums; hosting (confirm first). Old Streamlit page
  (momentum_edge_dashboard.py) not updated: the Next.js app is the target.

## Update 2026-12-02 (Claude Code) - Momentum Edge "Safe play" entry and exit type (NOT committed)

- User: "yes we can add this as safe play and exit type" (after research_prebreakout_variants.py). Added beside the
  live breakout rule, not replacing it.
- Entry: core/edge_filters.safe_play_ok / safe_play_stop (SAFE_PLAY_WITHIN_PCT 4, SAFE_PLAY_STOP_PCT 6): close 0-4%
  below the 52-week high, that high below the all-time high, 20-day volatility <= 55%, Nifty 3m >= 3%, bull market.
  master_dashboard scanners (parquet and CSV paths) add 'Safe Play' and 'Safe Stop (Rs)' columns via _safe_play_flag
  (never on 'Breakout Today'). precompute_ui_momentum: signal rows safe_play/safe_stop, tab 'SAFE PLAY', and a
  safe_play summary read from prebreakout_variants.json (past = null when the file is missing).
- Exit: core/sell_plan choice "safe_play": frozen with breakout_level = highest close of the 252 sessions before
  the buy day (portfolio_monitor --append computes it from load_bars; ISO date required; unreadable prices logged).
  check_plan: close under buy x 0.94 before a close above the level -> 'safe_stop' (EXIT via apply_plan); a close
  above -> 'broke_out' (own exits from then). Alerts show the 52-week high. Web: buy form offers it for Momentum
  Edge only; holding detail shows stop, 52-week high and status; Momentum page Safe play tab with note, "Safe stop
  (about)" column and rail stop text.
- Review (cavecrew-reviewer) fixes: rail shows the Safe play stop first; stop column says "about"; date check and
  error log in _safe_play_level. Found while testing: core.edge_filters imported core.factor_checks (needs lxml),
  which broke portfolio_monitor under the web app's plain Python -> import moved inside market_cap_cr (test added).
- Real run 2 Dec: market filter off (Nifty 50-day avg below 200-day), so 0 Safe play and 0 Buy now. Without it
  BANKINDIA and KAJARIACER would qualify.
- Checks: .venv pytest 996 passed, 3 skipped; web vitest 466 passed, 5 skipped; tsc clean; eslint clean on changed
  web files.
- Open: commit (with prebreakout_variants.json, now read by the page); checksum re-baseline (master_dashboard.py,
  portfolio_monitor.py, core/sell_plan.py, core/edge_filters.py, precompute_ui_momentum.py and earlier list);
  Today's plan does not list Safe play buys; old Streamlit page not updated.

## Update 2026-12-01 (Claude Code) - research: buy Momentum Edge before the 52-week-high breakout? (NOT committed)

- User asked whether buying before the 52-week high raises success and lowers risk, and at what distance
  (they observed "up to ~6% looks like no risk"). NEW research_prebreakout.py (run by hand, ~10 min) writes
  prebreakout_research.json + prebreakout_events.parquet (untracked). No rule changed; no tests (research only).
- Event = setup checks F1-F6 + pattern + market filter pass and the close moves within X% of the 52-week high
  without breaking it; buy next open; 60-day follow-up and the strategy's own exits. Baseline = current breakout
  buys (168: win 47%, avg +25%, avg loss -10.8%, 15%+ losses 15.6%).
- Findings: the 6% "no risk" idea does not hold. 4-6% below: 75% reach the high, but only 55% before a 5% fall;
  1 in 4 fall 10%+ first; own-exit win 38%, avg +15%. 6%+ below is clearly worse (win ~32%, 15%+ losses ~20%).
  Only the 0-4% zone with the same quality filters (high not the all-time high, 20-day volatility <= 55%) matched
  the breakout: 580 events, win 49%, avg +25%, avg loss -9.8%, 15%+ losses 9.1% (early 13.7% vs 20.6%, late 6.4%
  vs 12.1%). Per event and overlapping; needs a cash-limited portfolio test before any rule change.
- Portfolio test (user "ok"): NEW research_prebreakout_portfolio.py runs the real run_backtest with the entry
  check swapped in-process (strategy file unchanged); writes prebreakout_portfolio.json. Before charges:
  base 67 trades, CAGR 8.8%, worst fall -18.2%, win 45%, 15%+ losses 19%.
  early within 2%: CAGR 10.7%, worst fall -16.4%, win 43%, 15%+ losses 6% (but 2022-26 CAGR 11.1% vs base 13.3%).
  early within 4%: CAGR 12.3%, worst fall -21.8%, 15%+ losses 10%, worst trade -29% (gap down).
  early within 4% OR breakout: CAGR 12.6% (2017-21 11.1% vs 4.4%, 2022-26 14.0% vs 13.3%), worst fall -20.3%,
  win 46%, 15%+ losses 12%. Win rate does not rise; profit and big-loss share improve. 6% adds nothing over 4%.
- Variants (user: "brainstorm and research and decide which one works best for more profit and less or no
  loss"): NEW research_prebreakout_variants.py, own copy of the run_backtest day loop with half positions,
  stop until breakout and time limit; charges included. Engine check without charges: 66 trades, 8.7%/yr,
  -18.2% (run_backtest: 67, 8.75%, -18.24%). Results in prebreakout_variants.json. With charges: live 8.6%/yr,
  worst fall -18.8%, 15%+ losses 16.7%. Early 4% + 6% stop until breakout: 12.2%, -18.9%, 10.4%, avg loss -8.5%
  (2022-26 equal to live 13.8%). Early 4% + sell if no breakout in 20 days (pre-set rule winner): 12.3%, -19.3%,
  12.9%. Half positions were worse (win 35-41%). All gains come mostly from 2017-21; 2022-26 is about equal.
- Open: user to choose the live rule (recommended: early 4% + 6% stop until breakout).

## Update 2026-12-01 latest (Claude Code) - PEAD buys in Today's plan (NOT committed)

- Found: Today's plan never listed PEAD buys; `_pead` looked for a price column live_signals.csv does not have.
- User chose "Next-day only": precompute_ui_plan._pead lists a PEAD buy only when its result date is on or after
  the last market day (later of the last price day and the last weekday up to now), i.e. bought at the next open
  like pead_backtest._buy_results. Older live signals go to Skipped as "Buy day passed" (only when PEAD has a
  share, not held, not on the buy list). Buy row carries `min_open` = price_at_result; sizing uses the close on
  the last price day, else price_at_result.
- core/plan: Candidate.min_open (optional); PEAD hold text "Sell after 60 trading days, or the day before its
  next result" (no stop shown; stops hurt PEAD). Web buyLine and Telegram plan_message add
  "only if it opens at Rs X or more".
- Review (cavecrew-reviewer) fixes: lagging prices no longer treat a passed open as next; old close not used for
  sizing; a stock with both an old and a new result is not also marked passed.
- Real plan: no PEAD rows, because PEAD share is 0% in the user's plan settings.
- Checks: .venv pytest 962 passed, 3 skipped (after the review fixes);
  web vitest 458 passed, 5 skipped; tsc clean; eslint clean on changed web files.
- Still open from below: commit, checksum re-baseline (user runs it), momentum_edge_dashboard.py old rules.

## Update 2026-12-01 late (Claude Code) - entry-filter research for PEAD and Momentum Edge (not committed)

- User asked for more analysis (financials, momentum, valuation, volume, large/mid/small caps) to raise the
  success rate and cut losses for PEAD and Momentum Edge.
- NEW research_edge_filters.py (run by hand, ~10 min) writes edge_filter_research.json. It tags every past signal
  with values known on its signal day, splits each value into five groups, marks a group reliable only when it
  beat the average in both halves of the years, and runs a greedy rule search on early years tested on later ones.
  Both files are untracked; no strategy rule was changed. No tests written for it (research only).
- Findings (returns after charges, per signal):
  - Momentum Edge (593 signals, 38% win, avg loss -12%, 25% of trades lose 15%+): breakouts above the 52-week
    high that are NOT new all-time highs, Nifty up 3%+ over 3 months, 20-day volatility <= 55% -> 146 signals,
    49% win, avg +28%, avg loss -10.2%, big losses 13%; held in 2017-21 (44%) and 2022-26 (52%).
    Financial checks, P/E, size: no reliable help (large caps worse). Greedy search did not hold on later years.
  - PEAD (decile-10 results, 703): current rule 69 signals 67% win avg +9.0% avg loss -8.9%. Adding "buy price
    not below the pre-result close" and "not a large cap" -> 45 signals, 76% win, avg +13.1%, avg loss -7.6%;
    2024-26 alone 66% -> 73%. Fixed stops (8-15%) lowered win rate and average: do not add them to PEAD.
    P/E > ~66 and P/B > 2.2x sector median were reliably worse. Small samples; luck possible.
- Open: user to decide whether to add these filters to the live rules (protected files; checksums to re-baseline).

## Update 2026-12-01 later (Claude Code) - new filters applied to live rules (NOT committed)

- User: "continue" (taken as yes to adding the filters). Shared helper core/edge_filters.py (tests/test_edge_filters.py).
- Momentum Edge (momentum_edge_backtest.py CFG): skip_new_ath, max_volatility_20d 0.55 (new indicator
  volatility_20d; cfg hash includes volatility_period so the cache rebuilt), regime C4 Nifty 63-day return >= 3%.
  Row check and vector check both updated (tests/test_momentum_edge_filters.py). Live scanner
  (master_dashboard._momentum_rule_check): a breakout failing a check becomes 'Watch Zone' with a 'Rule Check'
  reason; recent breakouts get 'Rule Check' on the breakout day -> ui_momentum.json rule_check -> web pill
  "No buy: check failed". The shared Bull/Bear banner (core/regime.py) is unchanged.
- PEAD: pead_quality.size_groups (market cap = price_at_result x report shares, cut-offs scaled by Nifty);
  mark_qualifies skips size 'large'; pead_downloader adds size to new rows; `pead_downloader.py --add-sizes`
  ran once (7,898 rows: 763 large, 3,533 unknown; events.parquet.bak kept; buys 76 -> 62). pead_backtest buys only
  when the open >= last close before the result. Screener JSON adds size + buyAtOrAbove; web shows Size column
  and "Yes, if it opens at Rs X or more".
- Results (portfolio backtests): Momentum 127 -> 67 trades, win 38% -> 45%, avg loss -13.0% -> -10.1%, worst
  fall -31.5% -> -18.2%, CAGR 8.8% both. PEAD 69 -> 45 trades, win 68% -> 78%, avg loss -8.7% -> -7.3%, worst
  trade -27% -> -14%, worst fall -9.0% -> -7.6%, CAGR 11.5% -> 10.6%.
- Re-ran: backtests, live lists, research_sell_rules, all precompute_ui_* , suggestions, stock check.
- Checks: .venv pytest 956 passed, 3 skipped; web vitest 457 passed, 5 skipped; tsc clean; eslint clean on
  changed web files (2 older errors remain in web/lib/data/strategies.ts lines 58, 139).
- Open: commit (many unrelated data files also modified by the daily refresh); re-baseline protected checksums
  (momentum_edge_backtest.py, pead_backtest.py, pead_cohort.py, pead_downloader.py, pead_quality.py,
  master_dashboard.py, and the trades/kpis/equity/screener outputs); Today's plan PEAD buy text does not yet say
  "only if it opens at or above"; momentum_edge_dashboard.py (old Streamlit page) not updated.

## Update 2026-12-01 night (Claude Code) - daily record of our scores and P/B

- User: "continue" (next approved item: record Trendlyne DVM/P-B going forward). Scraping Trendlyne is a
  non-goal, so the user chose "Our scores + P/B": save our own Stock check scores and P/B every day.
- core/factor_checks.py `price_to_book(values, close)`: book = equity capital + reserves (latest yearly report);
  shares = equity capital / face value, where the face value (Rs 1/2/5/10) is the one profit / EPS points to
  within 15%. No P/B when EPS < Rs 1, book <= 0, signs differ, or no face value matches (drops junk like HGS 0.03).
  Real run: P/B for 1007 of 1308 stocks; HDFCBANK 2.30, TCS 8.78, RELIANCE ~2.4, NESTLEIND 49.5.
- Stock check rows (ui_stock_check.json) now carry pe, pb, book_value_per_share.
- core/score_history.py: `record(doc)` appends one row per stock to `data/score_history/scores_YYYY.parquet`
  (git-ignored; cannot be rebuilt - back it up). Only when the run is on the price day in India time (weekend,
  holiday and catch-up runs are skipped, so no later reports or research leak into a past day); stale-price stocks
  skipped; first value per (date, symbol) kept. A row = what was known that evening; use it for next-session trades.
  `load()` reads all years. Called by precompute_stock_check.py main (refresh_data.bat step) after the JSON write;
  a failed record prints "!!" and returns 1, the page data is still saved.
- Review (cavecrew-reviewer) fixes: same-day rule (look-ahead), fixed text column types, temp file cleanup, catch
  all record errors. Not done: file lock for two overlapping runs (refresh runs are serial).
- No record exists yet: tonight's test run was for 30 Nov prices on 1 Dec, so it was deleted under the same-day
  rule. The first row comes from the next weekday 16:00 refresh.
- Checks: pytest 911 passed, 3 skipped.
- Next: hosting later (Oracle free tier first) - confirm with the user before starting.

## Update 2026-12-01 later (Claude Code) - sell plan saved with each buy

- User: "continue" (next approved item: sell plan saved with each buy + alerts on its levels).
- Buy form (/portfolio) has a "Sell plan" choice: the strategy's own exit (default), or the safe or risk plan from
  sell_rules_research.json, each with its past odds. The web sends only "own"/"safe"/"risk"; portfolio_monitor
  --append freezes the plan's levels into the BUY (`sell_plan`: rule_key, label, stop/target/trail %, max_days,
  ema_exit, past odds, research_at). Later research runs never change a saved plan.
- core/sell_plan.py: check_plan replays completed bars from the buy day (same order as core.sell_rules.simulate);
  apply_plan turns HOLD/REVIEW into EXIT with rule "sell plan: stop|target|time|trail|ema", so alerts.json and
  Telegram/Gmail messages fire through the existing path. A stronger EXIT, STALE or DATA UNAVAILABLE is kept.
  The plan of a symbol = the one on its latest active BUY; levels use the open average price.
- Holding detail shows the plan, its stop/target prices, time limit and status. Alert messages add a "Sell plan:"
  line. core/sell_rules.parse_key added (inverse of Rule.key()).
- Buy form checked in the browser; no purchase was saved.
- Review (cavecrew-reviewer) fixes: plan saves its own buy price and date (a later buy never moves its levels);
  Monthly (close fill) starts the day after the buy like the research, other strategies include the buy day;
  rows without a close are skipped; stored plan keys whitelisted, label capped, rule_key must parse; parse_key
  takes plain numbers only; a fired plan keeps the strategy's own text; no plan choice for opening balances;
  plain wording for unknown/no-date states. Kept as is: trail/EMA fire on the close and say "sell at the next
  session" (research fills at the next open, same thing).
- Final checks: .venv pytest 894 passed, 3 skipped; web vitest 455 passed; tsc and eslint clean; real holdings
  check 8 open, 1 closed, 0 errors.
- Existing holdings have no plan; to add one the user voids and re-enters the buy (no edit path yet).

## Update 2026-12-01 (Claude Code) - success rate and safe exit for every strategy

- User: "for every stratergy want success rate and safe profit exit written".
- research_sell_rules.py now covers PEAD too (pead_trades.csv, buys at the entry-day open, prices data/nse_bse).
  refresh_data.bat runs it as step [6d] after the PEAD backtest (was [4b], before it). In the Monthly and PEAD
  update lists (master_dashboard._PRECOMPUTE_FOR and web/lib/desk/update-steps.ts) it now runs before
  precompute_ui_home.py; a test checks this for every list.
- precompute_ui_home.py adds `sell` to each Home strategy row (copied from sell_rules_research.json). Web Home has a
  new card "Success rate and safe exit" (SellExitCard) under the growth chart.
- Real run: Monthly 59% made money, safe exit stop -8% / +10% / 40 days (52%, avg +0.7%); IPO 38%, safe stop -8% /
  +10% (38%, avg -1.6%, rough); Momentum 36%, safe stop -8% / +10% (38%, avg -1.6%); PEAD 68%, safe stop -8% / +10%
  (51%, avg +0.7%). The safe exit makes less than the strategy's own exit everywhere except IPO, and it lost money
  on average for IPO and Momentum. The card says so.
- Checks: .venv pytest 827 passed, 3 skipped; web vitest 446 passed; tsc and eslint clean. Commit c208545.
- Then (user: "ok continue"): PEAD page (/screener) shows the full "Sell plans from past trades" table above
  the screener (SellPlanStrategy now includes "pead"). PEAD: own exit 69% made money / avg +8.1%; safe 51% / +0.7%;
  risk (stop -15%, hold up to 250 days) 54% / +8.7% but 23 of 35 still held at the end. IPO has no web page; its
  success rate and safe exit show only in the Home card. web vitest 447 passed.

## Update 2026-11-30 night (Claude Code) - Home strategy figures were stale

- User: "continue". Found: Home's strategy rows read kpis_inline from strategies_index.json, which only the manual
  Recompute button (core.leaderboard) updates; last run 7 Nov. PEAD showed 4 trades / 26.1% / -3.1% instead of
  69 / 11.5% / -9.0%; the other rows were stale too.
- Fix (commit below): precompute_ui_home.main() runs core.leaderboard.refresh_all() before building the snapshot
  (a failure only warns). Every update path (daily refresh, web/Streamlit updates) already runs it. PEAD rule text
  in strategies_index.json now describes the quality 6+ of 8 rule and the ~900-stock list.
- Real run: Monthly 35 rebalances 18.0% / -13.5%; IPO 103 trades 1.7% / -9.2%; Momentum 127 trades 11.0% / -27.5%;
  PEAD 69 trades 11.5% / -9.0% (rank 1). Trade counts moved since the 22 Nov commit (IPO 108->103, Momentum
  139->127) because the 26 Nov price fixes changed which signals fill the slots; not a new bug.
- The daily refresh was running (started 21:52 PC time); refresh_data.bat was not edited.
- Checks: .venv pytest 820 passed, 3 skipped. Not pushed. Protected-checksum re-baseline still the user's.

## Update 2026-11-30 (Claude Code) - PEAD on ~900 stocks, PEAD database, quality rule

- User: "the pead stratergy has only 4 stocks tested", then asked for a database and better accuracy, then chose
  "Test variants" and picked "Quality 6+ of 8" from the results.
- Commits (not pushed): 73de7ac wider stock list (pead_candidates.py, pead_warm_cache.py, downloader backfill);
  1d7a551 backtest buys weekend results and sizes 1/10 of equity per position; dade6c9 data (457 stocks, 7,898
  results); e3d305f core/pead_store.py (pead_data/pead.sqlite3, Yahoo data kept as first seen, git-ignored) and
  research_pead_rules.py; ec7fda8 buy rule = SUE decile 10 + P/B <= sector median + company-report quality 6+ of 8
  (pead_quality.py), replacing Piotroski >= 7.
- Rule test (pead_rule_research.json, avg 60-day return per signal / backtest CAGR / worst fall): Piotroski 7+
  +3.1% / 3.4% / -11.2%; Piotroski else quality +7.1% / 10.5% / -11.4%; quality only +10.3% / 15.9% / -6.0%; no
  quality check +8.0% / 27.5% / -14.8% (mostly 2023). 2024-26 only: quality ~+7.5% per signal vs ~+3.5% others.
  Limits: four rules tried on the same data; company-report dates are estimated; no costs; banks are 'unknown'
  quality so never bought.
- Fix (later commit): pead_backtest marked equity only on days with a new buy (68 rows in 4 years), so Sharpe
  (6.4), worst fall and CAGR start date were wrong. Now marked every trading day (last known close if a day has
  none). Corrected: quality rule 69 trades, win 68%, CAGR 11.5%, worst fall -9.0%, Sharpe 1.3. Rule table
  re-run (CAGR / worst fall): Piotroski 1.2% / -12.2%; mixed 7.5% / -12.5%; quality 11.5% / -9.0%; no check
  19.2% / -17.7%. Same order as before. live_signals.csv: CCL, PVRINOX, VRLLOG, GALAXYSURF.
- Checks: .venv pytest 818 passed, 3 skipped; web vitest 443 passed after 61c3bb6 (glossary.test.ts expected 28
  terms; T1-T3 were added 7 Nov, count updated); tsc and eslint clean on changed web files.
- User to do: re-baseline checksums (core/fundamentals.py, core/yf_cache.py, pead_downloader.py, pead_backtest.py,
  run_all.py, pead_cohort.py, pead_dashboard.py, precompute_pead_screener.py, PEAD output files); push the branch.

## Update 2026-11-29 later (Claude Code) - PEAD quiet-week ranking (user chose option B)

- f1eb0d8: live SUE deciles - when fewer than 10 SUE values fall in the 7-day cohort, the cohort widens to the
  90 days up to the result day (never later). pead_cohort.compute_cohort_deciles(min_cohort, fallback_days),
  off by default, so pead_build_history/backtest deciles are unchanged.
- Saved events re-ranked once with the new rule (real run): 15 events in the last 90 days changed decile;
  GRASIM 13 Nov 5 -> 10 but Piotroski 6 < 7, so live_signals.csv still empty (correct). pead_screener.json rebuilt.
  Backup of the old PEAD files in session scratchpad only.
- Review (cavecrew-reviewer): daily re-ranking of saved rows would let a late Yahoo result change past
  decisions, so daily runs rank new rows only (test added). Fallback counts valid SUE values (kept: a decile
  needs real values).
- Checks: .venv pytest 767 passed, 3 skipped. Protected files changed: pead_cohort.py, pead_downloader.py
  (user must re-baseline). Not pushed.

## Update 2026-11-29 (Claude Code) - PEAD run date uses India time

- User: "continue". 7e00599: pead_downloader default run date now comes from `india_today()` (IST), not
  date.today() on the Pacific-time PC. Tests: tests/pead/test_downloader_today.py.
- Not changed: pead_universe.py date.today() (only the 5-year listing check; one day does not matter).
- Company-report batch: 872 left after the 29 Nov run (stops at its time limit; resumes on the next refresh).
- Checks: .venv pytest 761 passed, 3 skipped (system Python lacks lxml and other packages; use .venv).
- Protected file changed again: pead_downloader.py (user must re-baseline checksums). Not pushed (51 commits).

## Update 2026-11-28 (Claude Code) - daily refresh task broken since 15 Nov

- User: "continue". All earlier handoff work is done; open items are the user's (push, checksum re-baseline, `.env`).
- Found: Windows task "NSE Strategy Hub Daily Refresh" fails every run (last 27 Nov, result 0x80070002 = file not
  found). Its action is split at the space in the folder name: Command `C:\Users\User\Documents\Stocks\Nifty`,
  Arguments `Momentum Rotation Stratergy\refresh_data.bat`. Likely from the 15 Nov settings edit. refresh_log.txt
  last written 15 Nov, so no daily prices, PEAD refresh, fundamentals batches (sqlite unchanged since 26 Nov) or
  holdings check have run automatically since then.
- Fix: scripts/fix_refresh_task_path.ps1 sets the action to the quoted .bat path with the project folder as the
  working folder; settings and triggers unchanged. Changing the task was blocked by the auto-mode permission check,
  so the user must run it.
- 29 Nov: user ran the script; task fixed. Catch-up run (started 00:37, finished 01:35 PC time) exit 0. Prices to
  27 Nov (2,169 OK, 766 failed = usual Yahoo-missing set; NSE fill 16 stocks), Momentum backtest, Monthly/IPO/Home,
  holdings (8 open: 5 to sell, 3 hold), Today's plan, Stock check all ok; company-report batch resumed (1,045 left).
- PEAD step failed: "yfinance unreachable for all 54 tickers". Cause: Yahoo refused only the earnings_dates call
  (throttling after the 2,935-stock price download) while statements loaded; core/yf_cache cached those half
  snapshots for 7 days (55 of 56), so a re-run silently filtered to 0 stocks and reported success.
- 4318a6f: yf_cache keeps a partial snapshot (earnings_dates/statement None or empty info) only 6 hours;
  pead_downloader raises and writes a status error when the filter leaves 0 stocks; refresh_data.bat step [6b] now
  rebuilds pead_screener.json (it was never in the daily refresh). Bad cache files deleted; PEAD re-run: 54 stocks,
  105 results, 0 new (latest saved 13 Nov). Review (cavecrew-reviewer) risks on refetch storms and other partial
  parts fixed with tests; skipped: screener rebuilding after a failed PEAD step (harmless, same events).
- Checks: pytest 758 passed, 3 skipped. Protected files changed (user must re-baseline checksums): core/yf_cache.py,
  pead_downloader.py (plus the earlier list). Not pushed.
- Noted, not changed: pead_downloader uses date.today() (PC is Pacific time); with a 150-day window it only shifts
  the window by one day.

## Update 2026-11-26 latest+2 (Claude Code) - PEAD visible and refreshing again; filler rows removed

- User: "ok continue also not able to see pead".
- 1737216: sidebar "After earnings (PEAD)" linked to Streamlit (:8500, not running). Now opens /screener.
- c366a7a: daily PEAD refresh wrote nothing since May 2026 (NSE results feed stale since Integrated Filing;
  yfinance quarterly_earnings returns None; e2e test stubbed both). pead_downloader.py now reads result dates +
  Reported EPS from cached yfinance earnings_dates (daily refresh), catches up from 14 days before newest saved
  result, skips saved events, ranks SUE deciles and P/B sector medians with saved events using only events
  reported on/before each result day (365-day median window). live_signals.csv = qualifying events, last 90 days.
  yf_cache no longer caches failed fetches; atomic writes. Review (cavecrew) findings fixed with tests.
  Real run: 109 new events (Jun-13 Nov), events.parquet 630, pead_screener.json regenerated (latest 13 Nov).
  Only 1 qualified (ONGC 4 Aug, outside 90 days) so live_signals.csv is empty. Backup of old events.parquet in
  session scratchpad only.
- Known, not changed: live deciles use a backward-only 7-day cohort; with few results in that week the top
  event gets decile k<10 (assign_deciles labels 1..k), e.g. GRASIM 13 Nov top of its week but decile 5.
- 9b7e5da: leading zero-volume filler blocks (>=20 identical rows at file start, repeated) removed: 17 stocks
  (AHLUCONT, POCL, KRITI, KOVAI, GOODYEAR, ...; EXPLEOSOL had two blocks). Cleanup now one pass per file, NSE
  days parsed once, routine updates check last 45 days only (--history for all). Fill step ~2 min total.
- Checks: pytest 753 passed, 3 skipped; vitest 441 + known glossary failure; tsc/eslint clean on nav change.
- Push still the user's: `! git push origin redesign/nextjs-desk`.

## Update 2026-11-26 latest+1 (Claude Code) - SILVERTUC fixed; spike rule checks NSE

- User: "continue". da8e15f: nse_bhavcopy_fill.py now (after every NSE fill) drops one-day 40%+ rows that spring
  back when NSE's own file shows no such move (no NSE row: weekends only; under Rs 1 skipped), and new
  fix_unit_errors rescales power-of-ten stretches NSE contradicts (checked on 2 earlier NSE days, newest first,
  written only if no power-of-ten jump is left).
- Real run: rows dropped CYBERTECH 2025-01-10, GICHSGFIN 2019-10-16, NBIFIN 2017-12-06, TIL 2024-03-13. Units fixed
  SILVERTUC (3 jumps) and SIGMA (split shown from 2025-01-01). Both now match NSE (x0.1 before the real split, x1
  after). Parquet synced; second run changes nothing; backups in session scratchpad only.
- Review (cavecrew-reviewer): 1 bug (partial chain left older rows wrong) + 3 risks + doc nit, all fixed with tests.
- Found, not fixed: 209 stocks have flat zero-volume runs >=20 days (Yahoo filler during suspension/no data, e.g.
  AHLUCONT 2016-06..2017-09 at 103.99 while NSE ~280; GOODYEAR, POCL, KRITI). No Momentum trade had such a run in
  the 200 days before entry (checked all 135). AHLUCONT jump left as is.
- Checks: pytest 741 passed, 3 skipped. Push still the user's: `! git push origin redesign/nextjs-desk` (42 commits).

## Update 2026-11-26 latest (Claude Code) - weekend spike rows removed

- nse_bhavcopy_fill.py now also drops Yahoo's bogus weekend rows (one-day spikes >=40% that revert within 15%
  next trading day) after each fill. Real run: 9 rows in 6 stocks (27 Oct 2019, 14 Nov 2020, 1 Feb 2025); parquet
  synced. Still left as reported, not fixed: SILVERTUC segment jumps (2023-01-02, 2024-01-01, 2026-01-01), AHLUCONT,
  VENUSREM, NBIFIN. Momentum backtest not re-run (user's next Momentum update will). Push still needs the user.

## Update 2026-11-26 late night (Claude Code) - split repair attempt rolled back; push blocked

- User: "do what you think is best". Tried `git push origin redesign/nextjs-desk` (37 commits; checked: no private
  files tracked) - denied by the auto-mode permission check. User must push: `! git push origin redesign/nextjs-desk`.
- Split repair: added a second-NSE-day check (8 of 37 candidates survived), applied them, and found new jumps: the
  "splits" are Yahoo's bogus Diwali special-session rows (27 Oct 2019, 14 Nov 2020, Sunday rows that revert the next
  day). All 8 files restored exactly (inverse rescale; parquet resynced). `--apply` removed (4414d00); `--repair`
  only reports. Next fix to build: drop one-day weekend/muhurat spikes instead of rescaling. SILVERTUC keeps its
  segment jumps (2023-01-02, 2024-01-01, 2026-01-01) until then.

## Update 2026-11-26 night (Claude Code) - NSE daily price files fill Yahoo gaps

- User: broker is Zerodha; will set up Kite Connect for holdings sync themselves. Asked me to do NSE files.
- Spec/plan 2026-11-26-nse-bhavcopy*. Commits 50ff458..7b1c666: core/bhavcopy.py (both NSE file formats, cache in
  git-ignored data/nse_bhavcopy/), nse_bhavcopy_fill.py (fills data/nse_bse/*.NS.csv behind the last trading day,
  <=30 days), wired after nse_bse_downloader in the Momentum update (web + Streamlit) and refresh_data.bat, and into
  portfolio_monitor's holdings refresh (also when Yahoo fails).
- Real run: 2,154 stocks filled (3,725 days); every holding now current to 26 Nov. Holdings check: EXIT for
  ANDHRSUGAR, APLAPOLLO, BHARATGEAR, MAHLOG, PFOCUS; HOLD JAYBARMARU, TMCV, UNIONBANK.
- Rules learned from real data: rescale history only for split/bonus-sized ratios (<0.8 or >1.25); 3 files rescaled
  by 0.95-1.12 were restored. --repair found 37 "confirmed" old split errors but most ratios >1 (GOODYEAR x39) or on
  Diwali sessions, so repair is now report-only (--apply to write); files restored from parquet; list saved in
  data/nse_bhavcopy/repair-candidates-2026-11-26.txt for per-stock review (SILVERTUC x10 is the known one).
- Checks: pytest 733 passed; desk-update parity 10/10; parquet synced (2,155 converted). Nothing pushed.

## Update 2026-11-26 evening (Claude Code) - projects 2 and 3 built

- Factor research (project 2), plan docs/superpowers/plans/2026-11-26-factor-research.md, ledger
  .superpowers/sdd/2026-11-26-factor-research/progress.md. Commits 0b87f78..2311895: as_of_many, factor checks,
  Momentum/Monthly/IPO signal replays (parity: Momentum 99/135 trades identical, other 36 all held from an untaken
  signal; Monthly 35/35 months; IPO 108/108), fixed-rule verdicts, research_factors.py -> factor_research.json.
  Real result (snapshot 735c6be5, 1,526 companies): NO company-report check "Helped" any strategy; Momentum has 5
  "Did not help". Monthly mostly Mixed. IPO too few years.
- Stock check page (project 3): spec/plan 2026-11-26-stock-check*, commits be1aba9..164164c. core/stock_check.py,
  precompute_stock_check.py (-> ui_stock_check.json, ~6 min, runs last in refresh_data.bat with .venv Python, not on
  update buttons), web /stock-check (EVALUATE nav). Scores weight checks by research evidence (Helped 2, Did not help 0).
- Fundamentals download: Screener returned 429 at 14:55 IST after 1,526 companies; cooldown until 27 Nov 14:55 IST;
  1,148 left, resumed by daily automatic batches. Fund units (ISIN INF) excluded (7fb0ad3); parser v5.
- Also: portfolio "Update prices" (250d6cf); strategy win-record page (artifact, scratch script only).
- Final review: 0 Critical, 3 Important fixed (164164c), 6 Minor deferred (ledger).
- Checks: pytest 710 passed (+3 review tests); vitest 440 + known glossary failure; tsc + eslint clean; page loaded on
  the running dev server (port 3100). verify_protected: known drift only. Nothing pushed.
- User asked about paid data: recommended NSE bhavcopy / broker API for prices first; hold off paid fundamentals
  (research shows no gain for these strategies). Waiting for the user's broker name.

## Update 2026-11-26 13:30 IST (Claude Code) - basis fix; full download restarted

- First full run (PID 33160) stopped at 13:07 IST via --stop after failures rose to 164 of 472: ~140
  "Missing accounting basis in quarters" (single-basis companies: Screener prints no basis word) and 30
  absent pages (BSE codes with no company page; some redirect to index funds, e.g. 543388 -> EQUAL50ADD).
- Inspected live CUB consolidated/standalone pages (3 manual requests, 4 s apart, worker stopped).
  ea06126: caption without basis word takes the page view's basis (`is_consolidated=1` only on the
  consolidated view); the "(S): Standalone figures ..." note is not a caption; "(S)" rows from the
  consolidated page are skipped when a standalone page is saved with it; absent pages and redirects to
  another company/fund retry after 30 days. Parser v5; offline reparse (328 reparsed, 0 failed); pilot
  re-validated (13,816 cells, 0 errors).
- State edit: cleared retry delay for the 139 basis failures; 30-day delay for the 30 absent pages.
- Restarted: `download_fundamentals.py --full --resume`, PID 44188, logs data/fundamentals/full-run2.log.
  ~2,550 left; expect several hours. New small failure group: "Missing financial reports or contradictory
  accounting basis" (TECH.NS, some BSE codes) - inspect after the run.
- Checks: fundamentals + update-path tests 81 passed. User has not re-baselined protected checksums yet.

## Update 2026-11-26 afternoon (Claude Code) - final review fixed; full download still running

- User: "continue". Fresh whole-change review (python-reviewer subagent): 0 Critical, 4 Important, 6 Minor.
  b3a8f62 fixes all Important + 3 Minor: 10-in-a-row failure pause with 24 h cooldown; Retry-After clamped
  1-7 days; estimated dates use each row's real duration evidence (parser v4); pilot gate checks period
  labels + net profit and a failed re-run clears the marker; no false revisions when the oldest column rolls
  off; launcher cannot exit non-zero; no Nifty refresh with an injected loader. Not fixed (noted): launcher
  lock-probe race, 503 Retry-After, trusted local pickle.
- docs/fundamentals-history.md written (commands, politeness, storage, versions, limits).
- Checks: .venv pytest 657 passed; full vitest 434 + known glossary failure; verify_protected shows only the
  known drift (core/store.py, step1/step3, precompute_exit_recommendations.py, KPIs) - user must re-baseline.
- Full download (PID 33160) actually started about 12:25 IST (not 11:55). It runs parser v3 code; ~13.6
  companies/min, ends ~16:05 IST. 26 of 218 failed, all "Missing accounting basis in quarters" (banks,
  insurers, BSE-only names): parser rule to check against one such page after the run.
- Pilot marker now mismatches parser v4, so automatic batches defer until: `--reparse` (offline) then
  `scripts/check_fundamentals_history.py --mode estimated --pilot`. Then the full-data snapshot report.

## Update 2026-11-26 later (Claude Code) - fundamentals Task 4 done; full download running

- User: "ok" to the pilot findings. Applied the recommendation: fc27cad parser v3 marks a column whose gap
  to the previous column matches the cadence as `consecutive_columns`; readiness accepts it (a table's
  first column stays ambiguous). Missing Piotroski/ROE/P-B inputs stay "missing"; no second source added.
  Offline reparse to v3; pilot re-validated (20 companies, 13,956 values, 0 errors). Growth/ROA/cash/asset
  turnover now ready wherever data exists.
- 3d348bf Task 4: precompute_fundamentals.py starts download_fundamentals.py --automatic hidden/detached
  (log data/fundamentals/worker.log) and returns at once, always exit 0. Skips when pilot not validated,
  site block cooldown, today's batch already started, stop requested, or worker running. Uses .venv Python
  (system 3.13 has no lxml). Placed just before portfolio_monitor.py in master_dashboard._PRECOMPUTE_FOR,
  web update-steps.ts and refresh_data.bat (unnumbered step).
- Full download started 2026-11-26 about 11:55 IST: `.venv python download_fundamentals.py --full`, hidden,
  PID 33160, logs data/fundamentals/full-run.log / full-run.err.log. About 2,935 companies; expect 3+ hours.
  Early failure: 590108.BO "Missing accounting basis in quarters" (retried after a day). Check progress with
  `.venv/Scripts/python.exe download_fundamentals.py --status`; stop with `--stop`.
- Checks: .venv pytest 649 passed; web desk-update vitest 10 passed; tsc clean. Nothing pushed.
- Remaining (plan Task 5): when the download ends, run check_fundamentals_history.py for a new snapshot and
  report downloaded vs research-ready counts; write docs/fundamentals-history.md; one fresh whole-change
  review; final checks (full vitest, verify_protected).

## Update 2026-11-26 (Claude Code) - portfolio Update prices button; fundamentals pilot passed

- User: "continue also , portfolio doesnt have update button".
- 250d6cf (Claude): /portfolio "Check holdings now" became a primary "Update prices" button.
  `portfolio_monitor.py --refresh-prices` first fetches Nifty's latest completed bar (only when holdings
  are open), so the existing behind-Nifty holdings refresh catches up; network problems are printed, never
  raised. /api/portfolio/check passes the flag. Live run OK. 5 small-cap holdings (ANDHRSUGAR, BHARATGEAR,
  JAYBARMARU, MAHLOG, PFOCUS) stay STALE at 23 Nov: Yahoo has no 25 Nov bar for them (24 Nov holiday).
  This is a Yahoo gap, not an app bug.
- 00921da (Codex's work, committed unchanged by Claude Code): fundamentals Task 3 downloader + Task 5
  pilot-quality modules that were uncommitted at handoff. 7980f0d (Claude): `download_fundamentals.py
  --reparse` (offline, new extraction generation), event-dated shareholding header fix ("Nov 2026" dated
  2026-11-05), `--symbols --force` skips the 1-day failure delay, stale test generation fixed.
- Pilot: Codex's 22 Nov run saved 16/20; reparsed those offline into parser v2; re-fetched 4 (MANAKCOAT,
  OMFREIGHT, OMNI, TMCV; about 10 polite requests). `scripts/check_fundamentals_history.py --mode estimated
  --pilot` PASSED: 20 companies, 13,956 values match raw pages, snapshot 9d4e7a93...; pilot_validated marker
  written (this unlocks bulk/automatic runs). Backup of pre-reparse DB in the session scratchpad only.
- Pilot findings (decisions for the user before Task 4 / full download):
  1. Screener public pages lack current assets/liabilities, gross profit, long-term debt, shares outstanding,
     book value history: Piotroski liquidity/leverage/gross margin/no-issuance, ROE and P/B are "missing".
  2. Growth/ROA/cash checks are "ambiguous": annual durations are inferred from 12-month cadence, not stated
     by the source. Accepting cadence as evidence would make most of them ready (policy change, not done).
  3. Yahoo comparison: all 20 "incomparable" (12 basis unknown, 8 no saved Yahoo snapshot).
- Task 4 risk: refresh_data.bat uses system Python 3.13 without lxml; the launcher must use .venv Python.
- Checks: pytest 635 passed (.venv); vitest 434 + known glossary failure; tsc clean; eslint clean on
  changed web files. verify_protected not run. Nothing pushed.
- Next: user decides on findings 1-2, then Task 4 launcher, then full download (hours), docs, final review.

## Update 2026-11-22 (Codex) - user requested a stronger fundamentals plan

- User asked to explain the plan, then "ok seee if we can make more better". This turn refined
  design/plan only; no product implementation, live bulk collection, portfolio writes or commits.
- Revised spec and `docs/superpowers/plans/2026-11-22-fundamentals-history.md`: representative
  20-company pilot before bulk/automatic collection; input readiness rather than promises of
  complete Piotroski/P-B support; observed versus estimated history; frozen research snapshots;
  verified issuer identity; compatible basis across tables/years; period-duration evidence;
  versioned reparsing; historical trade/selection membership; once-daily automatic batch/status/stop.
- Fresh builder check (brainstorming skill) raised basis, identity, period-duration and reparse
  contracts; resolved in docs. Follow-up found pilot-validation circularity, unknown-unit conflict,
  and insufficient availability function inputs; resolved those too. No unresolved review finding.
- Read current public Reliance/HDFC Bank Screener pages and robots. Visible summary rows do not
  establish every input in core/piotroski.py; unknown inputs stay unavailable, never guessed.
- Read-only CSV checks: 139 Momentum trades/111 tickers, 108 IPO trades/35 tickers, 4 PEAD trades/
  3 tickers. Three IPO names are absent from current combined universe, but all are covered by
  the original planned union including saved IPO summary. Historical-trade inclusion is a
  future-proofing/coverage contract, not a claim of currently omitted trades.
- `git diff --check` passed. No pytest/Vitest/typecheck run for these documentation changes.
  Spec/handoff modified, plan remains untracked, private memory/ledger ignored. Nothing pushed.
- Next: review refined plan then implement in its delivery order (pilot quality portion before
  automatic integration). Existing branch, inline execution and final-review preference retained.

## Update 2026-11-22 (Codex) - fundamentals implementation plan ready

- User said "continue". Read the current memory/handoff, completed Today's plan ledger,
  fundamentals design, and actual Git history. Interpreted continuation as permission to
  move the already-selected Screener design into implementation planning.
- Branch remains `redesign/nextjs-desk`, HEAD `f0931cf` (Claude's market-data refresh).
  No tracked source edits were present at start; unrelated untracked files were preserved.
- New plan: `docs/superpowers/plans/2026-11-22-fundamentals-history.md`.
  Active ledger: `.superpowers/sdd/2026-11-22-fundamentals-history/progress.md`.
  Five tasks: parser/dates, revision store, downloader, background refresh integration,
  then live sample/comparison/checks/review. Python stdlib SQLite; no new dependencies.
- Builder choices: optional background launcher avoids blocking holdings; worker lock,
  bounded batches and persistent HTTP-block cooldown; whole-table/period basis selection;
  later discoveries/revisions are not backdated. Bootstrap history remains estimated and
  potentially restated; the plan explicitly avoids claiming zero look-ahead bias.
- Read live Screener robots/representative page and verified SEBI 2020/38 and 2020/140.
  Raw HTML fixtures and access to both shareholding views still need validation.
- Checks this turn: Git status/branch/history and read-only source inspection; plan
  self-review. No product code changed, tests run, data downloads started, commits or pushes.
  Mobbin MCP is unavailable in this session; no authenticated screens inspected.
- Next: user reviews this concrete plan, then execute inline with one final fresh review,
  preserving the recorded execution preference. The writing-plans skill explicitly says
  to wait for plan review before implementation. Prior checksum/KPI and alert setup items
  below remain unresolved; do not silently re-baseline or send alerts.

Updated 2026-11-10. The user switches between Codex and Claude Code when usage
limits are reached. Both tools should resume the same work from these files.

## Update 2026-11-16 (Claude Code, morning IST) - price downloads used the PC clock (uncommitted)

- User report: portfolio shows the same price after refresh. Not a bug at 11:10 IST Monday: only completed
  closes are used (Fri 13 Nov). Found a real bug on the way: the PC clock is Pacific time; downloaders used
  date.today(), so runs between about 13:30 and 15:45 IST saved unfinished bars as closes (never corrected,
  merge_save keeps the old row); nse_bse_downloader also skipped files written < 24 h ago.
- Fix (user approved, TDD): `incremental.last_complete_day()` (IST, 15:45 cutoff) used by core/refresh.py,
  nse_bse/momentum_edge/ipo_edge downloaders, step1_download_data.py (`download_window`), step3_dashboard.py,
  ipo_edge_dashboard.py; nse_bse `plan_symbols()` decides by last saved date only. Tests:
  tests/test_complete_day.py (15). pytest 569 passed. Code review: 2 red + 5 yellow; reds and test fixes done;
  holiday re-fetch and +~70 s plan read accepted (data stays correct).
- Protected: checksums re-baselined for the 5 downloader/core files (.superpowers/baseline/REBASELINE-2026-11-16.md).
  step1_download_data.py and step3_dashboard.py still show drift: the tool blocked the checksum edit; needs the user.
- Saved data damage: 68 of 80 sampled stocks had half-day closes since Aug (8.1% of days, up to 2.4% off); files
  also held pre-dividend prices and junk bars on NSE holidays (1 May, 28 May 2026).
- Repair done (user: "continue"): every file in data/nse_bse, ipo_data, momentum_edge_data re-downloaded with the
  same date span (scratch script, not in repo). Rebuilt 2,249 / 347 / 157 files; kept old 395 / 46 / 0 (Yahoo had no
  data or a shorter history). Half-day closes fixed since Aug: 13,314 (nse_bse), 936 (ipo). Old folders and
  data/indicator_cache moved to `C:\Users\User\Documents\Stocks\price-backup-20261116\` (outside the repo).
  Then `convert_to_parquet.py --sync-all` and `refresh_data.bat`: all 12 steps OK. Holdings now match Yahoo on
  every day; sell signals unchanged (ANDHRSUGAR, BHARATGEAR EMA220 break; PFOCUS stop).
- KPIs vs 2026-11-09 baseline: Monthly CAGR 21%->20%, Sharpe 1.36->1.32; Momentum Edge Sharpe 0.68->0.73,
  trades 144->139; IPO Edge Sharpe 0.23->0.37, trades 127->108. Not re-baselined.
- `momentum_edge_data` stopped updating on 9 Jun 2026. Its only real reader was precompute_exit_recommendations (Momentum Edge + PEAD exit advice used 29 of 139 trades). Fixed in 91115dd (user: "ok , lets complete next"): prices now come from data/nse_bse for traded tickers; Momentum Edge ALL sample 138, hold 83 days, stop -23.4%. Checksum for precompute_exit_recommendations.py not updated (user must run).
- Fixed in 3f69ed7 (user: "fix store"): core/store.py returned `M&M.NS` for partition `ticker=M%26M.NS` (DuckDB hive partitioning URL-decodes). Store now keys by folder name as written, reads only requested partitions (glob-escaped), ignores names with path separators. Real data: keys equal CSV stems in all 3 datasets, no zero mtimes; Momentum Edge exit advice 139/139 trades (hold 83 d, stop -23.2%). 578 tests pass. Checksums NOT updated for step1_download_data.py, step3_dashboard.py, precompute_exit_recommendations.py, core/store.py (user must run). Rebuild logs moved to price-backup-20261116/.
- Commit aef8c9e (code). Fundamentals design (100347a) still waiting for approval.

## Update 2026-11-15 (Claude Code, night) - "why it moved" fix; factor research brainstorm in progress

- User asked why UNIONBANK left the Momentum list and why Monthly buys keep changing. Both were by design, not bugs:
  UNIONBANK broke its high on 12 Nov on 1.41x volume (rule 1.5x), so no buy, and the 1-2-3 state machine
  (master_dashboard.py ~4143) drops it from setups after a breakout; Monthly's "top 5" was the daily month-to-date preview.
- Commit c6f5322: Monthly shows "Hold now: month-end pick" (held + next_rotation from precompute_ui_monthly.py) above
  "Leading so far this month (preview)"; Momentum Recent tab shows breakout-day volume (bk_vol_ratio, bk_volume_ok from
  precompute_ui_momentum.py) with a "No buy: weak volume" pill and note. Review: 3 minor fixes applied, 2 declined.
- Checks: pytest 551 passed (+1 after); vitest 432 + known glossary failure; tsc clean; lint baseline; fit OK at 390/1024/1280.
- Commit 7a41cb2 (user: "do whats best"): precompute_ui_momentum drops Recent-breakout rows whose price file ends before
  the latest ^NSEI bar and saves recent_left_out {count, oldest}; the Recent tab says "N stocks left out: their saved
  prices stopped updating". Real data: 40 left out, 132 kept. Cause: 153 of 2,266 price files stopped because those
  stocks left NSE's EQ series (build_universe.py keeps SERIES == 'EQ'), so the downloader no longer fetches them.
  Not a download bug; the setups scanner already ignores them.
- Project 1 design written: docs/superpowers/specs/2026-11-15-fundamentals-history-design.md (builder check running,
  then user approval, then writing-plans).
- Factor research (brainstorm, not yet written up): user chose Screener.in company pages (12 years of yearly reports) as
  the history source; order = (1) download + store fundamentals, (2) year-by-year factor research, (3) a separate
  "Stock check" page in Trendlyne style (list of today's candidates from all strategies ranked by our own
  Company strength / Price value / Price trend scores + 23 checks, with search). Next: write the project 1 design doc
  (docs/superpowers/specs/), builder check, user approval, then writing-plans.

## Update 2026-11-15 (Claude Code, evening) - Today's plan built and reviewed

- Spec `docs/superpowers/specs/2026-11-15-todays-plan-design.md`, plan `docs/superpowers/plans/2026-11-15-todays-plan.md`,
  ledger `.superpowers/sdd/2026-11-15-todays-plan/progress.md`. Commits 5f9db82 money rules (core/plan.py), 2c7ef76 strategy
  ids on purchases + `portfolio_monitor.py --plan-settings`, aa08ee6 precompute_ui_plan.py (ui_plan.json; wired after the
  holdings check in every update path, refresh_data.bat and holdings_check alerts), 4d3e7c4 /plan page + /api/plan/settings,
  8416fe8 step-order tests, d651c04 final-review fixes (3 Critical, 5 Important).
- Defaults: Monthly 70% / Momentum 30% / others 0%; 1% risk per signal trade; 15% per stock; Monthly rotates on the last
  weekday (late after a holiday); month-end picks frozen in git-ignored ui_plan_state.json until bought.
- Checks: pytest 538 passed; vitest 425 + known glossary failure; tsc clean; verify_protected KPI drift only.
- Real plan now: sell ANDHRSUGAR, BHARATGEAR (closed below 220-day line), PFOCUS (stop); no buys until total money is set.
- Not pushed since d3ebbad. Next: user enters total money; Trendlyne/P-B/Piotroski factor research (separate project).

## Update 2026-11-15 (Claude Code, later) - sell-rule research reviewed and fixed; plain-words pass

- Fix pass 56aa57f after the final review (1 Critical, 5 Important; see ledger): Monthly entries now on the same price basis,
  buy-day stops, splits cut the path, honest worst loss, still-held counts, "makes less than current rule" warnings.
- Corrected results: Momentum current rule 32% wins / avg +6.4%; safe (stop 8%, +10%) 37% / -1.9%; risk (stop 15%, hold) 30% / +0.4%.
  Monthly current 58% / +1.7%; safe (stop 8%, +10%, or 40 days) 51% / +0.7%; risk (stop 15%, +15%) 54% / +3.7% but 36 of 89
  still held at the end and picked in 0 of 2 tests (rough). IPO: safe 47% / -0.5%; risk -4.8%. No plan beat the current rule on
  both counts anywhere.
- User wants plain words everywhere (memory: plain-words-in-ui): card now leads with a decision line; T1/T2/T3 -> 1st/2nd/3rd sale;
  p25/p75 -> "1 in 4 did worse/better"; Streamlit _exit_badge reworded to match (parity test).
- Checks: pytest 499 passed; vitest 416 passed + known glossary failure; tsc clean; verify_protected KPI drift only.
- Not pushed since d3ebbad. Open questions to the user: which next - (a) typical days row (now done in the card), (b) "Better past
  odds" tag on today's signals, (c) position-size calculator; plus the alerts .env.

## Update 2026-11-15 (Claude Code) - sell-rule research built; final review running

- Spec `docs/superpowers/specs/2026-11-15-sell-rule-research-design.md`, plan `docs/superpowers/plans/2026-11-15-sell-rule-research.md`,
  ledger `.superpowers/sdd/2026-11-15-sell-rule-research/progress.md` (rulings + real results).
- Commits b79b263 simulator, fe2f8ff grid/walk-forward, e34c7b8 runner (`research_sell_rules.py` -> `sell_rules_research.json`,
  git-ignored; step added to refresh_data.bat, master_dashboard._PRECOMPUTE_FOR and web update-steps for Monthly/IPO/Momentum),
  1ef9883 web (Hold and exit card "Sell plans from past trades" on /monthly and /momentum).
- Results (out-of-sample, after charges): Momentum as traded 31% wins, current rule avg +6.7%; safe plan (stop 8%, sell at +10%)
  40% wins but avg -1.3%; risk plan (stop 15%, hold up to 250 days) avg +3.7%. Monthly: safe (stop 8%, +10%, or 120 days) 61% wins,
  avg +2.5% vs current 58% / +1.7%. IPO (1 year only): safe 45% wins, avg -0.6%; risk avg -5.0%.
- Data finding: unadjusted splits/bonus in price files (SILVERTUC 1:10, PGIL 1:1, BUILDPRO 1:5) - skipped by the research; the
  protected Momentum backtest records SILVERTUC as -88% for the same reason (reported, not fixed).
- Checks: pytest 491 passed; vitest 413 passed + known glossary failure; tsc clean; verify_protected KPI drift only.
- Alerts (2026-11-14) still wait on the user's `.env`. Old 16:00 refresh task settings fixed 2026-11-15.
- Next: final review fixes; then sell plan saved with each buy + alerts on its levels; record Trendlyne DVM/P-B going forward.

## Update 2026-11-14 (Claude Code) - holdings alerts built; waiting on user setup

- Pushed `redesign/nextjs-desk` to GitHub (origin, new branch) on 2026-11-14; later commits are local until the next push.
- `4cf5138` portfolio refresh of holdings behind Nifty + STALE rule text; `3c67b34` indicator chart per-pane axis
  formats (rupee only on the price pane, K/L/Cr on volume), Dismiss clears update errors, honesty note wording.
- Holdings alerts (spec `docs/superpowers/specs/2026-11-14-holdings-alerts-design.md`, plan
  `docs/superpowers/plans/2026-11-14-holdings-alerts.md`, ledger `.superpowers/sdd/2026-11-14-holdings-alerts/`):
  `core/notify.py` (texts, .env config, send-once log `portfolio/notifications.jsonl`, Telegram + Gmail senders,
  secret redaction), `holdings_check.py` (Nifty refresh -> portfolio_monitor -> messages; `--test-message`),
  `scripts/register_holdings_task.ps1` (task "NSE Strategy Hub Holdings Check", weekdays 16:15, catch-up, on battery),
  user guide `docs/holdings-alerts-setup.md`. `.env` and `holdings_check.log` are git-ignored.
- Final review (opus): 4 Important fixed in `d3ebbad` (rule levels + true bar date in alerts, weekday with no new
  bar reported, crash guard). 6 minors deferred (ledger). Checks: pytest 454 passed (--ignore=tests/test_store.py);
  verify_protected: functions and files unchanged, KPI drift only (uncommitted data refresh; not re-baselined).
- Note: all current EXIT/REVIEW alerts in portfolio/alerts.json are already acknowledged, so the first run sends
  only the summary for them; new alerts are sent as they occur.
- Found: the old task "NSE Strategy Hub Daily Refresh" (16:00, refresh_data.bat) has never completed (no
  refresh_log.txt, last result 0x800710E0; skipped on battery, no catch-up). Fixed 2026-11-15 with the user's OK:
  StartWhenAvailable on, runs and keeps running on battery, time limit 3 h (was 72 h). Branch pushed again at d3ebbad.
- Waiting on user: create bot + Gmail app password, fill `.env`, run `--test-message`, approve running the register script.
- Next (user-approved order): sell-rule research (success rate per strategy, safe vs risk sell plans, walk-forward,
  Indian costs, Momentum on all 144 trades via data/nse_bse), then a sell plan saved with each buy. Hosting later
  (Oracle free tier first, Hetzner fallback; Cloudflare Access for login). Historical Trendlyne DVM/P-B unavailable:
  can only be recorded from now on.

## Active work

Branch: `redesign/nextjs-desk` (keep unmerged).

Desk feedback round 1 is complete (2026-11-10). Commits: `bc892b2` page update
button, `987da4f` and `6d4c1fa` hold and exit card with Monthly top 5, `77e1c5b`
chart precompute, `77f124d` and `4302244` Momentum indicator chart, plus the
Task 5 marker commit "test(web): fit audit after desk feedback round 1". Checks:
pytest 425 passed; vitest 399 passed and 1 failed (the known
`tests/glossary.test.ts`, which expects 28 terms while GLOSSARY has 31); tsc
clean; lint at baseline (2 errors, 3 warnings); `verify_protected` OK; fit audit
ALL PASS for `/`, `/monthly`, `/momentum` and `/portfolio` at 5 viewports.
Screenshots are in `C:/Users/User/Documents/Stocks/.superpowers/audit/`
(`next-feedback1-*`); the user has not approved them yet.

Next: the IPO plan `docs/superpowers/plans/2026-11-08-nextjs-desk-ipo.md`,
Task 4 (the IPO page). Use `PageUpdateButton` (update button in the page
header) and `HoldExitCard` (instead of the ExitResearch tab). Then do the
deferred final-wave minors listed in the portfolio progress ledger.

Earlier work, portfolio and sell monitoring (complete):

Plan: `docs/superpowers/plans/2026-11-08-portfolio-and-sell-monitoring.md`.
Detailed progress and amendments:
`.superpowers/sdd/2026-11-08-portfolio-and-sell-monitoring/progress.md`.
Local `MEMORY.md` contains the user's original holdings and prior decisions.

Tasks 1–3 (stale-cache fix, ledger, exit monitoring) are built. Task 4 portfolio
APIs were committed as `0a6111b`; its original targeted checks passed (20 Python,
13 API tests). Latest tracked market data and results are committed as `66de819`.
GitHub pushes failed because this sandbox could not connect to github.com:443.
Do not describe these commits as pushed without verifying the remote.

Codex built most of Task 5, the My portfolio page, on 2026-11-09, and committed
the acknowledgement/monitor fixes (`639e441`, `dd34d86`, `0f1bb22`). Codex also
entered the 7 opening balances into `portfolio/ledger.json` (08:26, 2026-11-09).
Claude Code checked all 7 against the user's message: quantities and prices
match; charges null; date_known false.

Claude Code finished Task 5 on 2026-11-09 as `02f0bbb`. It added
`web/tests/desk-portfolio.test.ts` and fixed full-width buttons in portfolio
rows, rail column gaps, the `₹-` sign order, bare Momentum symbols in "I bought
this" (now `.NS`), a lint error in `runMonitor`, and the stale fit-audit row
selector. Checks run: pytest 418 passed; vitest 374 passed; tsc clean (after
regenerating a corrupt `.next/dev/types`); lint at baseline (2 errors and
3 warnings, all pre-existing); fit audit ALL PASS for `/`, `/monthly`,
`/momentum` and `/portfolio` at 5 viewports. The browser BUY → VOID → Check
now test ran on a scratch copy (`PORTFOLIO_DIR`), not on the real ledger.

Task 6 DONE on 2026-11-09 as `b7b770d`. The user approved the
`verify_protected` re-baseline (see `.superpowers/baseline/REBASELINE-2026-11-09.md`;
it now reports OK). The user confirmed TMCV = Tata Motors CV and JAYBARMARU =
Jay Bharat Maruti, so the "please confirm" UI flags are removed. The original
ledger notes on those two opening balances still contain "Please confirm…".
The ledger is append-only, so they stay as historical text.

The portfolio plan is complete. Still open: the deferred final-wave minors in
the progress ledger. Paused plans: feedback-1 (next is Task 4) and IPO (next is
Task 4).

Port 3000 on this machine may be used by another project (Requestar). Run this
app's dev server on a different port, for example 3100. The fit audit has
`localhost:3000` hard-coded, so run a copy that uses the other port.

## Design and tools

The user explicitly reminded Codex that Mobbin MCP was part of the workflow.
Preferred saved references:

- Perplexity Finance watchlist: https://mobbin.com/screens/0dc467a6-069f-434d-8500-14d1946c12d5
- Mercury transactions: https://mobbin.com/screens/38664478-d88e-4575-a0b0-78ec6c218ce9

Follow existing v2 desk styling: compact tables, list/detail layout, plain labels;
primary viewport 1280×600 CSS pixels, phone second. Mobbin tools were not exposed
in this Codex session and plugin discovery returned no matches. Check again in
each session. Existing local styles and saved references allow work to continue;
authenticated Mobbin screens have not been inspected in this session.

## Environment

Windows PowerShell. Use `npm.cmd` (npm.ps1 is blocked by execution policy).
Git may require a per-command `-c safe.directory=` for this repository under the
sandbox account. Python tests need a unique writable workspace `--basetemp`
and `-p no:cacheprovider`; the existing user temp/cache folders may deny access.
Run web tests with `PYTHONUTF8=1` and the project's Python interpreter.
Never commit root `portfolio/`, credentials, node_modules, or local logs.
