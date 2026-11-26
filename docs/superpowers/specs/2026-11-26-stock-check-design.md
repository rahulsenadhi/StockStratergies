# Stock check page (project 3) — design

Date: 2026-11-26. Follows `2026-11-15-fundamentals-history-design.md` (history) and
`2026-11-26-factor-research-design.md` (which checks helped). User delegated every choice
("go ahead with the best you think").

## Intent

A Trendlyne-style "check before you buy" for the user's own candidates: one row per stock with
three scores (Company strength, Price value, Price trend), a pass percentage, and the yes/no
checks behind them, with a search box. The point is a fast, honest second opinion on today's
strategy signals, using only our saved data and saying plainly which checks have evidence.

## Goals

1. `ui_stock_check.json` (Python) with one row per company that has saved reports and prices;
   today's candidates (Momentum buy-now, Monthly next picks, IPO signals, PEAD signals) and
   holdings are tagged.
2. Checks in groups, each 'pass' / 'fail' / 'unknown' with the number behind it:
   - **Company strength:** the 9 research checks + quality count (from `core/factor_checks.py`),
     sales and profit grew (last 4 quarters vs the 4 before), return on equity at least 15%,
     low debt (borrowings at most half of equity; banks unknown), net cash flow positive,
     sales growth and profit growth above the industry median (industry = the most specific
     Screener sector tag shared by at least 5 companies; otherwise unknown).
   - **Ownership:** foreign plus domestic funds raised their stake last quarter; promoter stake
     steady or up (no more than 0.5 point lower). Shown; counted in the overall pass % only.
   - **Price value:** P/E below its own 5-year median; P/E in the cheapest third of its industry;
     makes a profit.
   - **Price trend:** above the 20- and 50-day averages; above the 100- and 200-day averages;
     within 10% of the 52-week high; 6-month return above Nifty's.
3. Scores 0-100 per group = weighted share of passed checks among known ones. Weight 2 for checks
   whose research verdict is **Helped** for any strategy, 0 for **Did not help** in every strategy
   that judged it, 1 otherwise. Overall pass % over all known checks. Bands like Trendlyne:
   below 45 low, 45-55 middle, above 55 high. No known checks in a group → score unknown.
4. Web page `/stock-check` (nav: EVALUATE → "Stock check"): candidates first; search by symbol or
   name; filter Today's candidates / My holdings / All; a row opens the grouped checklist with each
   check's value and an evidence tag ("Helped in research", "Not proven", "Did not help").

## Non-goals and limits

- Trendlyne's own Durability/Valuation/Momentum scores, P/BV buy zone, pledge, insider selling and
  candlestick patterns: shown under "Not available" (no saved data, or no clear rule).
- No buy/sell decision, no change to strategies. Industry and company names are today's.

## Approach

Python builds everything (calculations stay in Python); the web page only reads, filters and
shows. Search and filters are URL parameters handled on the server, so the browser never loads
the whole file. Alternatives rejected: computing checks in the web app (splits the logic from
the research code) and on-demand Python per search (slow, needs a process per request).

## Builder's calls

- `precompute_stock_check.py` runs in every update list after `precompute_ui_home.py`, so
  candidates and prices stay current; if it takes over a minute it moves to the Momentum list only.
- Company history is read from the newest estimated snapshot for the current parser (as the
  research does). The page shows the snapshot's date; if none exists it says company data is not
  ready. Snapshots are made by `scripts/check_fundamentals_history.py`.
