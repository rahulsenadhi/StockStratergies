# Company history (fundamentals) — how it works and how to run it

Saves yearly and quarterly company figures from public Screener.in company pages, with the
dates they could have been known, so later factor research can ask "what did we know on
date X?". No scores, no strategy changes, no login.

## What runs on its own

Every data update (web app Update buttons, Streamlit hub, `refresh_data.bat`) runs
`precompute_fundamentals.py` just before the holdings check. It starts one hidden batch per
India date and returns at once; it always exits 0, so prices and holdings are never delayed.

A batch takes up to 300 companies whose saved pages are 30+ days old (never-downloaded
companies first, names from past trades and Monthly picks before the rest), for at most
20 minutes. Output goes to `data/fundamentals/worker.log`.

Nothing starts when: the pilot is not validated, the site blocked us (cooldown), today's
batch already started, a stop was requested, or another download is running.

## Commands

Run with the project Python (`.venv/Scripts/python.exe`); the system Python has no `lxml`.

| Task | Command |
|---|---|
| Status (no network) | `download_fundamentals.py --status` |
| Stop a running download | `download_fundamentals.py --stop` (finishes the current request) |
| Continue after a stop | `download_fundamentals.py --resume` |
| Download everything due now | `download_fundamentals.py --full` |
| Retry named companies (max 20) | `download_fundamentals.py --symbols ABC.NS 500009.BO --force` |
| Clear a site-block cooldown | `download_fundamentals.py --resume-blocked` (only if you are sure) |
| Re-read saved pages after a parser fix | `download_fundamentals.py --reparse` (no network) |
| New snapshot + quality report | `scripts/check_fundamentals_history.py --mode estimated` |
| Re-validate the pilot | `scripts/check_fundamentals_history.py --mode estimated --pilot` |

## Politeness rules (built in)

- robots.txt is checked at the start of every run; company pages only.
- At least 3 seconds between any two requests, retries and redirects included.
- HTTP 403 or 429 stops the run and saves a cooldown of at least 24 hours (longer if the site asks).
- Timeouts, connection errors and 5xx retry at most twice (after 6 s, then 12 s). Pages over 10 MB are refused.
- A login or challenge page is a failure, never saved as data.
- One download at a time: an operating-system lock on `data/fundamentals/worker.lock`.

## Storage (git-ignored)

`data/fundamentals/`

- `history.sqlite3` — observations, aliases, companies, snapshots, run state.
- `raw/<sha256>.html.gz` — every saved page exactly as downloaded, written before the database save.
- `quality-<snapshot>.json` — readiness, coverage and Yahoo comparison reports.
- `inputs/` — frozen copies of trade/selection files used for coverage counts.
- `worker.log`, `full-run.log` — download output.

## Versions, reparse and snapshots

- Each saved value belongs to an extraction generation `parser:policy` (now `4:1`).
- A parser fix bumps `PARSER_VERSION` in `core/screener_history.py`. Then run `--reparse`:
  saved pages are re-read into the new generation, collection times are kept, older
  generations and snapshots are untouched. Re-validate the pilot afterwards: automatic
  batches only run when the pilot marker matches the current parser version.
- Research reads a frozen snapshot (`as_of(symbol, date, mode=..., snapshot_id=...)` in
  `core/fundamentals_store.py`). Later downloads never change an existing snapshot.
- `mode="observed"`: a value counts only from the day after we actually saw it.
  `mode="estimated"`: first downloads use rule-of-thumb dates so old years are usable —
  quarter end + 60 days for June/September/December quarters, + 123 days for annual and
  March figures, + 30 days for shareholding (with the 2020 COVID deadline extensions).
  Later changes always use the observed date.

## Limits — read before using the data for research

- Estimated dates are not true filing dates. Screener shows today's (possibly restated)
  numbers; delisted companies are mostly absent (survivorship bias). Do not claim zero
  look-ahead bias.
- The public pages do not give current assets/liabilities, gross profit, long-term debt,
  share count or book value history. Four Piotroski checks, ROE and price-to-book are
  reported as "missing", never guessed.
- A table's first (oldest) column has no earlier column to confirm its length and stays
  "ambiguous". Columns 12 (or 3) months after the previous column count as confirmed;
  short years such as "Mar 2025 10m" are labelled by the source and handled as such.
- Banks and other financial companies use a different report layout and are flagged.
- The Yahoo comparison is a sanity check only; most pairs are "incomparable" because the
  saved Yahoo data does not state the accounting basis.

## Known open item

About 10% of pages in the first full run (several banks among them) fail with
`Missing accounting basis in quarters`. They are retried after a day; the parser rule needs
checking against one of those pages once the full download has finished.

## Factor research (did a check help?)

`research_factors.py` replays every signal Momentum Edge, Monthly rotation and IPO Edge
produced in the past (not only the trades there was cash for), tags each with the checks in
`core/factor_checks.py` using only reports known on that date, and judges each check with
fixed rules: a year votes when it has at least 10 passing and 10 failing finished signals;
**Helped** = helped in 70%+ of at least 4 voting years and in both halves of the history.

Run it by hand after a new company-history snapshot (it reads the newest one, or pass
`--snapshot-id`): `.venv/Scripts/python.exe research_factors.py`. It writes
`factor_research.json` (git-ignored) and prints one line per strategy and check. It is not
part of price updates. Parity tests that compare the replays with the real trades run with
`RUN_SLOW=1 .venv/Scripts/python.exe -m pytest -m slow`.
