/**
 * Update steps per strategy — the same list Streamlit's _run_refresh_steps runs:
 * master_dashboard._PIPELINES[k] followed by _PRECOMPUTE_FOR[k] as single steps.
 * tests/desk-update.test.ts checks this copy against Python (parity test).
 * Script names come only from here, never from a request.
 */
export const UPDATE_STRATEGIES = ["Monthly", "IPO", "Momentum", "PEAD"] as const;
export type UpdateStrategy = (typeof UPDATE_STRATEGIES)[number];

/**
 * Page jobs that are not strategies (not in Streamlit's list, so outside the parity test).
 * Each runs from its own page and after the strategies in "Update all data", as refresh_data.bat does.
 */
export const EXTRA_JOBS = ["Stock check"] as const;
export type ExtraJob = (typeof EXTRA_JOBS)[number];
export type UpdateJob = UpdateStrategy | ExtraJob;

/** Stock check needs the project Python (lxml); the update route already uses PYTHON_BIN. */
export const EXTRA_STEPS: Record<ExtraJob, string[][]> = {
  "Stock check": [["precompute_stock_check.py"]],
};

export const UPDATE_STEPS: Record<UpdateStrategy, string[][]> = {
  Monthly: [
    ["step1_download_data.py"],
    ["step2_backtest_momentum.py"],
    ["step3_dashboard.py"],
    ["precompute_suggestions.py"],
    ["precompute_insights.py"],
    ["research_sell_rules.py"],
    ["precompute_ui_home.py"],
    ["precompute_ui_compare.py"],
    ["precompute_ui_monthly.py"],
    ["precompute_fundamentals.py"],
    ["portfolio_monitor.py"],
    ["precompute_ui_plan.py"],
  ],
  IPO: [
    ["ipo_edge_downloader.py"],
    ["convert_to_parquet.py", "--sync", "ipo_data"],
    ["ipo_edge_backtest.py"],
    ["precompute_exit_recommendations.py"],
    ["research_sell_rules.py"],
    ["precompute_suggestions.py"],
    ["precompute_insights.py"],
    ["precompute_ui_home.py"],
    ["precompute_ui_compare.py"],
    ["precompute_ui_monthly.py"],
    ["precompute_ui_momentum.py"],
    ["precompute_ui_ipo.py"],
    ["precompute_fundamentals.py"],
    ["portfolio_monitor.py"],
    ["precompute_ui_plan.py"],
  ],
  Momentum: [
    ["build_universe.py"],
    ["nse_bse_downloader.py"],
    ["nse_bhavcopy_fill.py"],
    ["convert_to_parquet.py", "--sync", "nse_bse"],
    ["momentum_edge_backtest.py"],
    ["precompute_momentum_signals.py"],
    ["precompute_exit_recommendations.py"],
    ["research_sell_rules.py"],
    ["precompute_suggestions.py"],
    ["precompute_insights.py"],
    ["precompute_ui_home.py"],
    ["precompute_ui_compare.py"],
    ["precompute_ui_monthly.py"],
    ["precompute_ui_momentum.py"],
    ["precompute_ui_ipo.py"],
    ["precompute_ui_momentum_charts.py"],
    ["precompute_fundamentals.py"],
    ["portfolio_monitor.py"],
    ["precompute_ui_plan.py"],
  ],
  PEAD: [
    ["pead_downloader.py"],
    ["precompute_pead_screener.py"],
    ["precompute_insights.py"],
    ["research_sell_rules.py"],
    ["precompute_ui_home.py"],
    ["precompute_ui_compare.py"],
    ["precompute_ui_pead.py"],
    ["precompute_fundamentals.py"],
    ["portfolio_monitor.py"],
    ["precompute_ui_plan.py"],
  ],
};

/** Steps for any job: a strategy's list or a page job's. */
export const JOB_STEPS: Record<UpdateJob, string[][]> = { ...UPDATE_STEPS, ...EXTRA_STEPS };
