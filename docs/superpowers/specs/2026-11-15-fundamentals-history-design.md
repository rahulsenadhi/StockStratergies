# Company fundamentals history (Screener.in) — design

Date: 2026-11-15. Project 1 of 3 in the factor-research work. Status: draft for the user's approval.

## Why

The user wants to know whether company-quality and value factors (P/B, Piotroski, return on equity, debt,
sales and profit growth, and later our own Trendlyne-style scores) would have made the existing strategies
better, and to see that **year by year**, so one lucky year cannot fool us. Today the app only has about
4 years of yearly company reports (yfinance), which is too short. Trendlyne's own scores have no history
anywhere.

This project stores a long, honest history of company reports. Two later projects use it:

- **Project 2 — factor research:** tag every past trade with what was knowable on its buy date, then compare
  "all trades" vs "trades that pass the factor" per year and report "helped in X of Y years".
- **Project 3 — Stock check page:** a separate desk page in the Trendlyne style: today's candidates from all
  strategies, ranked by our own three scores (Company strength, Price value, Price trend) with the 23 checks
  from the user's Trendlyne screenshots (`Excel manual method/`), plus a search box.

Projects 2 and 3 get their own designs. This document covers only collecting and storing the history.

## Goals

1. Store, for every stock in the app's universe, Screener.in's yearly profit and loss, balance sheet, cash
   flow and ratios (Mar 2015 to now, about 12 years), the quarterly results table (about 13 quarters),
   shareholding (quarterly about 12 quarters and yearly about 10 years), and the sector/industry tags.
2. Store every number with the date it could first have been known (`available_from`), so research can ask
   "what did we know on 14 Mar 2019?" without looking ahead.
3. Keep growing the quarterly history from now on: each refresh adds new quarters and keeps the first value
   seen for each quarter.
4. Give Python code one small, read-only way to get these numbers as of any date.
5. Run politely and resumably: the first full download in the background (about 2.5 hours), then small
   rolling refreshes.

## Non-goals

- No factor research, scores, checks or pages here (projects 2 and 3).
- No change to any strategy, backtest engine, protected file, or existing data file.
- No scraping of Trendlyne. No login to Screener. No paid data.
- No new Python libraries (requests, lxml, pandas and pyarrow are already installed).

## Anti-goals (would make this a failure even if it "works")

- **Looking ahead:** any number usable in research before the public could have known it.
- **Silent wrong numbers:** a parse that shifts columns, mixes units, or mixes group and single-company figures
  without saying so.
- **Hammering Screener:** bursts of requests, ignoring errors, or getting the user's IP blocked.
- **Breaking the daily update:** a slow or failing fundamentals step must never stop prices or strategies from
  updating.

## Constraints

- The project's rules: Python owns all numbers; the web app only shows saved results; strategies and backtest
  engines are read-only; work stays on branch `redesign/nextjs-desk`; Windows, project `.venv`.
- Screener's robots.txt allows `/company/...` pages (it blocks `/user/`, search parameters and
  `/company/source/quarter/`). Use only company pages.
- Data lives under `data/fundamentals/`, git-ignored (like the price folders).
- Plain words in anything the user sees (see the plain-words rule).

## Approaches considered

| Approach | Gives | Trade-off |
|---|---|---|
| **Screener.in company pages (chosen)** | 12 years yearly reports + ratios, 13 quarters, 10 years shareholding, sector tags, no login | Not an official API; page layout can change; restated (not first-published) yearly numbers; current-ratio inputs missing |
| NSE official filings (XBRL) | Exact numbers with real filing dates | Cash flow only from about 2019, heavy files, slow to build: fewer years than Screener |
| Keep yfinance | Already wired (`core/fundamentals.py`) | Only about 4 years; Indian quarterly EPS known to be wrong |

The user picked Screener on 2026-11-15.

## What was decided

### Universe

All symbols in `data/universe/combined_universe.csv` (NSE EQ series plus BSE-only stocks, about 2,930 today),
plus the Nifty 50 list used by Monthly and any IPO-strategy stock not already included. BSE-only stocks use
Screener's BSE-code URL. Stocks that later leave the universe keep their stored history.

### Group vs single company

Fetch the company's group ("consolidated") page first. When the company has no group figures, or its group
history covers fewer than 10 yearly periods, also fetch its own-company ("standalone") page; this keeps the
extra requests to the companies that need them. Both are stored, each row tagged with its `basis`. For each
period, research uses the group figure when one exists, otherwise the company's own; `as_of` reports the basis
it used per period so a result can say how many periods were mixed. The rolling refresh re-fetches the same
page set the company had, plus the own-company page if the group history has since become short. *(Builder
check answer; our call.)*

### What is stored

For each company, from its page:

- Yearly: Profit & Loss, Balance Sheet, Cash Flows, Ratios (all rows, all years shown).
- Quarterly Results (all quarters shown).
- Shareholding: quarterly and yearly views.
- Facts: sector and industry tags (Screener's breadcrumb), basis, face value if shown, fetch time.
- The raw page itself, compressed, so tables can be parsed again later without downloading.

Numbers are stored in a long table: one row per (symbol, table, line item, period end), with value, unit
(Rs crore, %, days, Rs per share), basis, `available_from`, and `first_seen` (fetch date).

### No looking ahead (`available_from`)

- Yearly reports: period end + 123 days (31 Mar results usable from 1 Aug). SEBI's deadline for audited yearly
  results is 60 days; the margin also covers 2020, when the deadline moved to 31 Jul.
- March-quarter results: same as yearly (they are published with the audited yearly results).
- Other quarterly results: period end + 60 days (deadline 45 days + margin).
- Shareholding: period end + 30 days (deadline 21 days + margin).
- A small dated table of known deadline extensions overrides these where they were later (2020 COVID
  extensions for the Mar 2020 and Jun 2020 quarters and Mar 2020 shareholding). The builder confirms the dates
  from SEBI circulars and covers each with a test. *(Builder check answer; our call.)*
- Sector tags: today's tags only; research must treat them as current, not historical.

### Keeping first-seen values

On each refresh, a (symbol, table, item, period) row that already exists keeps its stored value; a different
new value is recorded separately as a revision with its own `first_seen`. Research uses the first-seen value
when it is known. Yearly numbers before the first download are as Screener shows them today (possibly
restated); this is a known small bias, written on every research result.

### Download behaviour

- New script `download_fundamentals.py` in the project root, same style as `nse_bse_downloader.py`.
- One page request about every 3 seconds, generic browser User-Agent, no personal details sent.
- On HTTP 429 or 403: stop the run, record why, and resume later (no hammering). Other errors: retry a few
  times with growing waits, then mark the company as failed and move on.
- Resumable: a status file records each company's last fetch time and result; a stopped run continues where
  it left off.
- First run: all companies, in the background (about 2.5 hours).
- After that: a **rolling refresh** of the companies whose page is oldest (more than 30 days), a limited batch
  per run (about 300, roughly 15 minutes), added as a step in `refresh_data.bat` and the web "update" paths
  that already run other steps. Any failure in this step is logged and never stops the other steps.
- A plain run summary: fetched, unchanged, failed (with reasons), still to do.

### Checks on what is saved

- Each parsed table must have the expected columns and year order; a company whose page cannot be parsed is
  marked "could not read" rather than half-saved.
- Balance sheet sanity: total liabilities equal total assets for each year (within rounding).
- Spot check after the first run: for about 20 large companies, yearly sales and net profit within 5% of the
  yfinance figures for the years both have; report differences, do not auto-correct.

### How later projects read it

A small read-only Python module (for example `core/fundamentals_store.py`) with functions like:

- `load(symbol, table)` — all stored rows for one company and table.
- `as_of(symbol, on_date)` — every period of every item whose `available_from <= on_date` (full history up to
  that date, not only the latest period, because growth and Piotroski need earlier years). For each period it
  returns the newest value that was known by `on_date`: rows from the first download count as known from their
  `available_from`; a later revision counts only from its own `first_seen`. It also returns the basis per period.
  This is the only function research may use. *(Builder check answer; our call.)*
- `coverage()` — which companies have which years, for honest "data covers X of Y trades" notes.

`core/fundamentals.py` and `core/piotroski.py` (yfinance) stay as they are; PEAD keeps using them until a later
decision.

## Known limits (to be shown with every result that uses this data)

- Quarterly history starts about Sep 2023; quarter-based checks ("profit grew 8 quarters") can only be tested
  from about 2024. Older years use yearly versions.
- Yearly numbers may be restated values, not first published ones.
- Companies that shut down or left the market before the first download are missing (same gap as the price
  data).
- Piotroski's current-ratio check must be estimated (Screener does not split short-term assets and liabilities);
  the other 8 checks come from stored numbers.
- Sector tags are today's, not historical.
- Companies that file after the deadline can still be "known" a little early in research; the safety margins
  reduce, but do not remove, this.

## Left to the builder

File formats and folder layout inside `data/fundamentals/`, HTML parsing details, exact retry counts and waits,
batch size of the rolling refresh, status file format, test fixtures (use saved sample pages, never live
requests in tests), and how the step is wired into each update path (follow the existing precompute steps).
Builder notes: `run_all.py`, `core/refresh.py` and `nse_bse_downloader.py` are checksum-protected, so wire the
step through `master_dashboard._PRECOMPUTE_FOR` and `refresh_data.bat` as earlier steps were; the web update
runner stops at the first failing step, so the fundamentals step must always exit successfully and report
problems in its summary instead.
