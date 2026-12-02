import { createElement as h } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { IpoDesk } from "@/components/desk/ipo/ipo-desk";
import { EMPTY_NO_SIGNALS, type UiIpo } from "@/lib/desk/ipo-text";

const counts = { live_breakout: 0, watch_zone: 0, stage3: 0, stage2: 0, stage1: 0, in_trade: 0, trades: 0, win_rate: null };
const EMPTY: UiIpo = {
  version: 1, generated_at: "2026-12-02T00:00:00", colour: "#f9a825", summary: null, chart: null, counts,
  signals: [], trades: [], extra_columns: [], exit_rec: null,
};

describe("IpoDesk", () => {
  it("with nothing saved shows the empty states and no NaN/null/undefined", () => {
    const html = renderToStaticMarkup(h(IpoDesk, { data: EMPTY, ticker: undefined }));
    expect(html).toContain(EMPTY_NO_SIGNALS.title);
    expect(html).toContain("No IPO simulation is saved");
    expect(html.replace(/<[^>]*>/g, " ")).not.toMatch(/NaN|null|undefined/);
  });

  it("shows saved trades with their result and the stage counts", () => {
    const data: UiIpo = {
      ...EMPTY,
      summary: { cagr: 1.72, total_ret: 19.5, max_dd: -8.7, start: "2016-06-17", end: "2026-12-01" },
      counts: { ...counts, trades: 2, win_rate: 50 },
      trades: [
        { id: 0, symbol: "PARKHOSPS", entry_date: "2026-11-16", entry_price: 252, exit_date: "2026-12-01", exit_price: 244.84,
          pnl: -2.84, hold_days: 10, exit_reason: "Open", result: "Open", extras: { "Entry Stage": "Breakout" } },
        { id: 1, symbol: "WAAREEENER", entry_date: "2025-01-02", entry_price: 2500, exit_date: "2025-02-01", exit_price: 2900,
          pnl: 16, hold_days: 30, exit_reason: "10-day average", result: "Win", extras: { "Entry Stage": "Breakout" } },
      ],
      extra_columns: ["Entry Stage"],
    };
    const html = renderToStaticMarkup(h(IpoDesk, { data, ticker: undefined }));
    expect(html).toContain("PARKHOSPS");
    expect(html).toContain("+16.00%");
    expect(html).toContain("Past trades (2)");
    expect(html.replace(/<[^>]*>/g, "")).toContain("+1.7%");
    expect(html.replace(/<[^>]*>/g, " ")).not.toMatch(/NaN|null|undefined/);
  });
});
