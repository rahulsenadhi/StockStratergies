import { describe, expect, test } from "vitest";
import { railStopText, safePlayNote, safePlayRowNote, tabLabels, tabRows, type SignalRow, type UiMomentum } from "@/lib/desk/momentum";

const sig = (symbol: string, extra: Partial<SignalRow> = {}): SignalRow => ({
  symbol, company: symbol, signal: "Watch Zone", action: "FORMING", close: 100, ath: 130, dist_ath: -23,
  entry_type: "52W High", chart_qual: "Clean ✅", choppiness: 30, recovery: "Fast 🟢", ema220: 90, high52: 102,
  vs_high: -2, vol_ratio: 1.5, score: 50, hist_win: 30, hist_avg: 2, hist_n: 10, stop_price: 85, stop_pct: -15, ...extra,
});

const health = { n_trades: 1, win_rate: 1, avg_pnl: 1, median_pnl: 1, median_hold: 1, safe_20d_pct: 1, universe: "u",
  verdict_text: "v", top_lift: "t", best_combo: "b", verdict_tone: "loss" as const };
const counts = { breakout: 0, near: 0, watch: 2, ath: 0, clean: 2, fast: 2 };

function data(tabs: Record<string, string[]>, extra: Partial<UiMomentum> = {}): UiMomentum {
  return {
    version: 1, generated_at: "x", colour: "#fff", summary: null, chart: null,
    views: { all: { health, counts, signal_ids: ["AAA", "BBB"], trade_ids: [] },
      ath: { health, counts, signal_ids: [], trade_ids: [] } },
    signals: [sig("AAA", { safe_play: true, safe_stop: 94 }), sig("BBB", { safe_play: false, safe_stop: null })],
    tabs: tabs as UiMomentum["tabs"], recent: [], funnel: null, details: {}, trades: [],
    trade_filters: { periods: {}, years: [], strict: [] }, exit_rec: null, ...extra,
  };
}

describe("Safe play tab", () => {
  test("shown after Buy now when the saved file has it", () => {
    const d = data({ All: ["AAA", "BBB"], "BUY NOW": [], WATCH: [], FORMING: ["AAA", "BBB"], "SAFE PLAY": ["AAA"] });
    expect(tabLabels(d, "all").map((t) => t.label)).toEqual(
      ["All 2", "Buy now 0", "Safe play 1", "Watch 0", "Forming 2", "Broke out last 7 days 0"]);
    expect(tabRows(d, "all", "SAFE PLAY").map((r) => r.symbol)).toEqual(["AAA"]);
  });

  test("hidden for files saved before Safe play existed", () => {
    const d = data({ All: ["AAA", "BBB"], "BUY NOW": [], WATCH: [], FORMING: ["AAA", "BBB"] });
    expect(tabLabels(d, "all").some((t) => t.id === "SAFE PLAY")).toBe(false);
  });
});

describe("Safe play words", () => {
  const summary = { within_pct: 4, stop_pct: 6,
    past: { cagr: 12.2, max_dd: -18.9, win_pct: 38.5, avg_loss: -8.5, big_loss_pct: 10.4, trades: 96 },
    breakout_past: { cagr: 8.6, max_dd: -18.8, win_pct: 45.5, avg_loss: -9.9, big_loss_pct: 16.7, trades: 66 } };

  test("tab note gives the rule and the past test against breakouts only", () => {
    expect(safePlayNote(summary)).toBe(
      "Safe play: buy early, 0–4% below the 52-week high, and sell if it closes 6% below your buy price " +
      "before it passes that high. After the breakout the normal exits apply. Past test 2017–2026 after charges: " +
      "12.2% a year vs 8.6% buying only breakouts, worst fall -18.9% vs -18.8%, losses of 15% or more in 10% of " +
      "trades vs 17%. Only 38% of trades made money (more small stops), and 2022–2026 alone was no better.");
    expect(safePlayNote({ ...summary, past: null, breakout_past: null })).toBe(
      "Safe play: buy early, 0–4% below the 52-week high, and sell if it closes 6% below your buy price " +
      "before it passes that high. After the breakout the normal exits apply.");
    expect(safePlayNote(undefined)).toBe("");
  });

  test("row note names the stop and the high to watch", () => {
    expect(safePlayRowNote(sig("AAA", { safe_play: true, safe_stop: 94, close: 100, high52: 102 }))).toBe(
      "Safe play: buy at the next open. Sell if it closes below about ₹94.00 (6% under your buy price) " +
      "before it closes above ₹102.00, its 52-week high.");
    expect(safePlayRowNote(sig("BBB"))).toBeNull();
  });
});

describe("Safe play stop in the side panel", () => {
  test("Safe play rows show the 6% stop first, the strategy stop after", () => {
    expect(railStopText(sig("AAA", { safe_play: true, safe_stop: 94 }))).toBe(
      "about ₹94.00 (Safe play 6%, from your buy price) · strategy stop ₹85.00 (-15.0%)");
    expect(railStopText(sig("BBB"))).toBe("₹85.00 (-15.0%)");
  });
});
