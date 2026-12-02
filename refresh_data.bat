@echo off
REM ─────────────────────────────────────────────────────────────────────
REM  NSE Strategy Hub — daily data refresh
REM  Runs both downloaders, logs output, marked timestamps.
REM  Invoked by Windows Task Scheduler. Safe to run manually too.
REM ─────────────────────────────────────────────────────────────────────

set "PROJ=C:\Users\User\Documents\Stocks\Nifty Momentum Rotation Stratergy"
set "PY=C:\Users\User\AppData\Local\Programs\Python\Python313\python.exe"
set "LOG=%PROJ%\refresh_log.txt"

cd /d "%PROJ%"

echo. >> "%LOG%"
echo ====================================================== >> "%LOG%"
echo  Refresh started: %DATE% %TIME% >> "%LOG%"
echo ====================================================== >> "%LOG%"

echo [1/12] Downloading Nifty 50 ... >> "%LOG%"
"%PY%" step1_download_data.py >> "%LOG%" 2>&1
if errorlevel 1 (
    echo  !! step1_download_data.py FAILED with exit code %ERRORLEVEL% >> "%LOG%"
) else (
    echo  ok Nifty 50 done >> "%LOG%"
)

echo [2/12] Downloading wider NSE/BSE ... >> "%LOG%"
"%PY%" nse_bse_downloader.py >> "%LOG%" 2>&1
if errorlevel 1 (
    echo  !! nse_bse_downloader.py FAILED with exit code %ERRORLEVEL% >> "%LOG%"
) else (
    echo  ok NSE/BSE done >> "%LOG%"
)

echo Filling missing days from NSE's official daily price files ... >> "%LOG%"
REM Always exits 0: if NSE cannot be reached, the Yahoo prices stay as they are.
"%PY%" nse_bhavcopy_fill.py >> "%LOG%" 2>&1

echo [2b] Syncing Parquet store ... >> "%LOG%"
"%PY%" convert_to_parquet.py --sync nse_bse >> "%LOG%" 2>&1
if errorlevel 1 (
    echo  !! convert_to_parquet.py FAILED >> "%LOG%"
) else (
    echo  ok parquet sync done >> "%LOG%"
)

echo [3/12] Rebuilding Momentum Edge parquet cache + backtest ... >> "%LOG%"
"%PY%" momentum_edge_backtest.py >> "%LOG%" 2>&1
if errorlevel 1 (
    echo  !! momentum_edge_backtest.py FAILED with exit code %ERRORLEVEL% >> "%LOG%"
) else (
    echo  ok parquet cache + backtest done >> "%LOG%"
)

echo [4/12] Pre-computing exit recommendations ... >> "%LOG%"
"%PY%" precompute_exit_recommendations.py >> "%LOG%" 2>&1
if errorlevel 1 (
    echo  !! precompute_exit_recommendations.py FAILED with exit code %ERRORLEVEL% >> "%LOG%"
) else (
    echo  ok exit recommendations done >> "%LOG%"
)

echo [5/12] Pre-warming PEAD Yahoo data (adds up to 150 new stocks a day) ... >> "%LOG%"
"%PY%" pead_warm_cache.py >> "%LOG%" 2>&1
if errorlevel 1 (
    echo  !! yfinance cache warm FAILED >> "%LOG%"
) else (
    echo  ok cache warm done >> "%LOG%"
)

echo [6/12] PEAD daily incremental refresh ... >> "%LOG%"
"%PY%" pead_downloader.py >> "%LOG%" 2>&1
if errorlevel 1 (
    echo  !! pead_downloader.py FAILED with exit code %ERRORLEVEL% >> "%LOG%"
) else (
    echo  ok PEAD downloader done >> "%LOG%"
)

echo [6b] Saving PEAD screener data for the Next.js app ... >> "%LOG%"
"%PY%" precompute_pead_screener.py >> "%LOG%" 2>&1
if errorlevel 1 (
    echo  !! precompute_pead_screener.py FAILED with exit code %ERRORLEVEL% >> "%LOG%"
) else (
    echo  ok pead_screener.json done >> "%LOG%"
)

echo [6c] PEAD backtest on all saved results ... >> "%LOG%"
"%PY%" pead_backtest.py >> "%LOG%" 2>&1
if errorlevel 1 (
    echo  !! pead_backtest.py FAILED with exit code %ERRORLEVEL% >> "%LOG%"
) else (
    echo  ok PEAD backtest done >> "%LOG%"
)

echo [6d] Researching sell rules (all four strategies, after the PEAD backtest) ... >> "%LOG%"
"%PY%" research_sell_rules.py >> "%LOG%" 2>&1
if errorlevel 1 (
    echo  !! research_sell_rules.py FAILED with exit code %ERRORLEVEL% >> "%LOG%"
) else (
    echo  ok sell-rule research done >> "%LOG%"
)

echo [7/12] Saving Monthly data for the Next.js app ... >> "%LOG%"
"%PY%" precompute_ui_monthly.py >> "%LOG%" 2>&1
if errorlevel 1 (
    echo  !! precompute_ui_monthly.py FAILED with exit code %ERRORLEVEL% >> "%LOG%"
) else (
    echo  ok ui_monthly.json done >> "%LOG%"
)

echo [8/12] Saving Momentum data for the Next.js app ... >> "%LOG%"
"%PY%" precompute_ui_momentum.py >> "%LOG%" 2>&1
if errorlevel 1 (
    echo  !! precompute_ui_momentum.py FAILED with exit code %ERRORLEVEL% >> "%LOG%"
) else (
    echo  ok ui_momentum.json done >> "%LOG%"
)

echo [9/12] Saving IPO data for the Next.js app ... >> "%LOG%"
"%PY%" precompute_ui_ipo.py >> "%LOG%" 2>&1
if errorlevel 1 (
    echo  !! precompute_ui_ipo.py FAILED with exit code %ERRORLEVEL% >> "%LOG%"
) else (
    echo  ok ui_ipo.json done >> "%LOG%"
)

echo [10/12] Saving Momentum charts for the Next.js app ... >> "%LOG%"
"%PY%" precompute_ui_momentum_charts.py >> "%LOG%" 2>&1
if errorlevel 1 (
    echo  !! precompute_ui_momentum_charts.py FAILED with exit code %ERRORLEVEL% >> "%LOG%"
) else (
    echo  ok ui_momentum_charts done >> "%LOG%"
)

echo [11/12] Saving Home data for the Next.js app ... >> "%LOG%"
"%PY%" precompute_ui_home.py >> "%LOG%" 2>&1
if errorlevel 1 (
    echo  !! precompute_ui_home.py FAILED with exit code %ERRORLEVEL% >> "%LOG%"
) else (
    echo  ok ui_snapshot.json done >> "%LOG%"
)

echo Saving Compare past results for the Next.js app ... >> "%LOG%"
"%PY%" precompute_ui_compare.py >> "%LOG%" 2>&1
if errorlevel 1 (
    echo  !! precompute_ui_compare.py FAILED with exit code %ERRORLEVEL% >> "%LOG%"
) else (
    echo  ok ui_compare.json done >> "%LOG%"
)

echo Saving the PEAD page for the Next.js app ... >> "%LOG%"
"%PY%" precompute_ui_pead.py >> "%LOG%" 2>&1
if errorlevel 1 (
    echo  !! precompute_ui_pead.py FAILED with exit code %ERRORLEVEL% >> "%LOG%"
) else (
    echo  ok ui_pead.json done >> "%LOG%"
)

echo Starting the optional company-history download in the background ... >> "%LOG%"
REM Returns at once and always exits 0; the download never delays or fails this refresh.
"%PY%" precompute_fundamentals.py >> "%LOG%" 2>&1

echo [12/12] Checking open holdings against the exit rules ... >> "%LOG%"
"%PY%" portfolio_monitor.py >> "%LOG%" 2>&1
if errorlevel 1 (
    echo  !! portfolio_monitor.py FAILED with exit code %ERRORLEVEL% >> "%LOG%"
) else (
    echo  ok ui_portfolio.json done >> "%LOG%"
)

echo [13] Building Today's plan ... >> "%LOG%"
"%PY%" precompute_ui_plan.py >> "%LOG%" 2>&1
if errorlevel 1 (
    echo  !! precompute_ui_plan.py FAILED with exit code %ERRORLEVEL% >> "%LOG%"
) else (
    echo  ok ui_plan.json done >> "%LOG%"
)

echo Building the Stock check page data (several minutes) ... >> "%LOG%"
REM Uses the project Python: the company checks need lxml, which %PY% lacks.
"%PROJ%\.venv\Scripts\python.exe" precompute_stock_check.py >> "%LOG%" 2>&1
if errorlevel 1 (
    echo  !! precompute_stock_check.py FAILED with exit code %ERRORLEVEL% >> "%LOG%"
) else (
    echo  ok ui_stock_check.json done >> "%LOG%"
)

echo Refresh finished: %DATE% %TIME% >> "%LOG%"
echo ====================================================== >> "%LOG%"

exit /b 0
