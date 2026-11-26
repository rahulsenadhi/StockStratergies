# NSE daily price files (bhavcopy) — design

Date: 2026-11-26. User approved "use NSE's free daily price files" and delegated the method.
Kite Connect (Zerodha) for holdings sync is out of scope; the user will set that up.

## Why

Yahoo misses recent days for many small companies (5 of 8 holdings stuck at 23 Nov while NSE
has 25 Nov), and leaves some splits and bonuses unadjusted (SILVERTUC shows a false -88% trade;
PGIL and BUILDPRO the same). Every strategy, backtest and holdings check reads these files.

## Source (verified 2026-11-26)

`https://nsearchives.nseindia.com/content/cm/BhavCopy_NSE_CM_0_0_0_YYYYMMDD_F_0000.csv.zip`,
one zip per trading day, no login; 404 on holidays. Columns used: `TradDt`, `TckrSymb`,
`SctySrs`, `OpnPric`, `HghPric`, `LwPric`, `ClsPric`, `PrvsClsgPric` (previous close already
adjusted for that day's corporate actions), `TtlTradgVol`. Equity series kept: EQ, BE, BZ, SM, ST.

## Goals

1. **Fill gaps:** for every `data/nse_bse/<SYMBOL>.NS.csv` whose last saved day is before the last
   completed NSE trading day (`core.incremental.last_complete_day`), append the missing days from
   the bhavcopies (at most the last 30 calendar days; older gaps mean the stock stopped trading
   or left the list and are left alone and reported).
2. **Adjust splits/bonuses as they happen:** when a day's `PrvsClsgPric` differs from our saved
   previous close by more than 3%, rescale all earlier rows by `PrvsClsgPric / saved close`
   (prices ×, volume ÷) before appending. Smaller differences (dividends) are ignored.
3. **Repair old split errors:** `--repair` scans saved files for one-day moves of 40% or more,
   downloads that day's bhavcopy, and applies the same rescale only when `PrvsClsgPric` confirms a
   corporate action (ratio off by more than 3%); unconfirmed jumps are reported, never changed.
4. Raw files cached in `data/nse_bhavcopy/` (git-ignored); holidays remembered; at least 1 second
   between requests; a failed download never stops the price update (reported, Yahoo data kept).
5. Run after the Yahoo download in the Momentum update list and `refresh_data.bat` (before the
   parquet sync), and inside the portfolio's Update prices check for holdings still behind.

## Non-goals

BSE-only stocks (`.BO`), the Nifty index (Yahoo keeps it), dividend adjustment, Kite Connect.

## Approach and alternatives

Chosen: a separate gap-filler that only appends missing days and confirmed adjustments, so the
existing Yahoo pipeline and protected downloaders stay unchanged. Rejected: replacing Yahoo with
bhavcopy for full history (thousands of downloads, and it would mix in unadjusted history), and
adjusting by price jumps alone (a real 40% crash would be wrongly "adjusted").
