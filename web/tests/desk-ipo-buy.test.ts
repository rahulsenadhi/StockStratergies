import { describe, expect, test } from "vitest";
import { filterSignals, ipoBuyItems, ipoEvidenceNote, viewCount, type IpoSignal } from "@/lib/desk/ipo-text";

const sig = (over: Partial<IpoSignal>): IpoSignal => ({
  symbol: "NEWCO", company: "New Company Ltd", signal: "Live Breakout", stage: "Stage 3", setup: null, close: 120,
  bk_level: 100, vs_bk: 20, vol_ratio: 4, ipo_day_val: 50, liquidity: null, promoter: null, listing_pe: null, age_days: 60,
  score: 8, hist_win: null, hist_avg: null, ...over,
});

describe("IPO page: filter and what to buy", () => {
  const rows = [sig({}), sig({ symbol: "B", signal: "Watch Zone" }), sig({ symbol: "C", signal: "Avoid" }),
    sig({ symbol: "D", company: "D", score: 9.5 })];

  test("tabs filter by the plain signal name", () => {
    expect(filterSignals(rows, "All")).toHaveLength(4);
    expect(filterSignals(rows, "Buy now").map((r) => r.symbol)).toEqual(["NEWCO", "D"]);
    expect(viewCount(rows, "Watch")).toBe(1);
    expect(viewCount(rows, "Forming")).toBe(0);
  });

  test("buy items are the breakouts, best score first, in plain words", () => {
    const items = ipoBuyItems(rows);
    expect(items.map((i) => i.id)).toEqual(["D", "NEWCO"]);
    expect(items[0].title).toBe("D");
    expect(items[1]).toEqual({
      id: "NEWCO", title: "New Company Ltd", sub: "NEWCO · listed 60 days ago · +20.0% above its early-weeks high",
      action: "Buy near ₹120.00", actionSub: "Score 8.0 of 10 · sell plan below",
    });
  });

  test("the card warns that the IPO rule is not proven", () => {
    const note = ipoEvidenceNote({ live_breakout: 1, watch_zone: 0, stage3: 0, stage2: 0, stage1: 0, in_trade: 0, trades: 99, win_rate: 41.4 },
      { cagr: 1.72, total_ret: 19.5, max_dd: -8.7, start: "2016", end: "2026" });
    expect(note).toEqual({ tone: "warn", text: "Past test: 99 trades, 41% made money, about +1.7% a year. Not proven: keep amounts small." });
  });
});
