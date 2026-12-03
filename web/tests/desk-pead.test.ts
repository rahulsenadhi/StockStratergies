import { describe, expect, test } from "vitest";
import {
  buyRule, dayText, EVIDENCE_TAKEAWAY, filterResults, funnelSteps, longEvidenceLines, marketNote, pickCells, profitLine, statusPill,
  surpriseLabel, valueLabel, type PeadPick, type PeadResultRow,
} from "@/lib/desk/pead-text";

const pick = (over: Partial<PeadPick> = {}): PeadPick => ({
  symbol: "ABC", sector: "Industrials", result_date: "2026-11-04", min_open: 100, eps_actual: 9.75, eps_expected: 8.1,
  quality: "high", pb: 3, pb_sector_median: 5, size: "small", status: "buy_now", ...over,
});

describe("PEAD page text", () => {
  test("dates read as day month year", () => {
    expect(dayText("2026-11-04")).toBe("4 Nov 2026");
    expect(dayText(null)).toBe("—");
  });

  test("a pick says what the profit was and when to buy", () => {
    expect(profitLine(pick())).toBe("Profit per share ₹9.75 vs about ₹8.10 usual");
    expect(profitLine(pick({ eps_expected: null }))).toBe("Profit far above its usual level");
    expect(buyRule(pick())).toBe("Buy at the next open only if it opens at ₹100.00 or more");
  });

  test("each status has a plain label and colour", () => {
    expect(statusPill(pick())).toEqual({ label: "Buy at next open", tone: "gain" });
    expect(statusPill(pick({ status: "holding", sell_by: "2027-01-29" })).label).toBe("Held · sell by about 29 Jan 2027");
    expect(statusPill(pick({ status: "skipped" })).tone).toBe("warn");
  });

  test("a held pick shows buy, now and change; a skipped pick shows no change", () => {
    const held = pickCells(pick({ status: "holding", buy_date: "2026-11-05", buy_price: 102, last_close: 110, change_pct: 7.84 }));
    expect(held).toEqual({ result: "4 Nov 2026", bought: "5 Nov 2026 at ₹102.00", now: "₹110.00", change: "+7.8%", changeTone: "gain" });
    const skipped = pickCells(pick({ status: "skipped", buy_date: "2026-11-05", buy_price: 98 }));
    expect(skipped.change).toBe("—");
  });

  test("the funnel lists each check in order", () => {
    const steps = funnelSteps({ since: "2026-09-01", results: 400, big_surprise: 40, cheaper_than_sector: 15, quality_not_large: 6, picked: 5 });
    expect(steps.map((s) => s.count)).toEqual([400, 40, 15, 6, 5]);
  });

  test("market check warns below the 200-day average and quotes the long test", () => {
    const long = { first: "2008", last: "2025", market_down: { n: 631, win_pct: 50, net: 0.8, over_nifty: -1.4, over_nifty_lo: -2.9, over_nifty_hi: 0.2 } };
    const note = marketNote({ date: "2026-12-01", nifty: 23000, avg200: 24000, up: false }, long);
    expect(note?.tone).toBe("warn");
    expect(note?.text).toContain("-1.4%");
    expect(note?.text).toContain("not a buy rule");
    expect(note?.text).toContain("2015–2020");
    expect(marketNote(null, long)).toBeNull();
  });

  test("market check above the average also says it is not a buy rule", () => {
    const long = { first: "2008", last: "2025", market_up: { n: 2292, win_pct: 58, net: 6.4, over_nifty: 4.3, over_nifty_lo: 3.4, over_nifty_hi: 5.3 } };
    const note = marketNote({ date: "2026-12-01", nifty: 25000, avg200: 24000, up: true }, long);
    expect(note?.tone).toBe("gain");
    expect(note?.text).toContain("4.3%");
    expect(note?.text).toContain("not a buy rule");
  });

  test("evidence takeaway no longer tells the reader to avoid weak markets", () => {
    expect(EVIDENCE_TAKEAWAY).not.toContain("careful when the market is weak");
  });

  test("long evidence lines need the test to have run", () => {
    expect(longEvidenceLines(null)).toEqual(["The 17-year test has not been run on this computer."]);
    const all = { n: 2923, win_pct: 56.1, net: 5.2, over_nifty: 3.1, over_nifty_lo: 2.3, over_nifty_hi: 3.9 };
    expect(longEvidenceLines({ first: null, last: null, all })[1]).toBe("Beat Nifty by +3.1% per trade on average (likely +2.3% to +3.9%); 56% made money.");
  });

  test("result labels and views", () => {
    expect(surpriseLabel(10)).toBe("Top 10%");
    expect(surpriseLabel(4)).toBe("4 of 10");
    expect(valueLabel(3, 5)).toBe("Cheaper than sector");
    expect(valueLabel(null, 5)).toBe("Not known");
    const rows = [
      { surprise_rank: 10, picked: true }, { surprise_rank: 10, picked: false }, { surprise_rank: 3, picked: false },
    ] as PeadResultRow[];
    expect(filterResults(rows, "Picked")).toHaveLength(1);
    expect(filterResults(rows, "Big surprise")).toHaveLength(2);
    expect(filterResults(rows, "All")).toHaveLength(3);
  });
});
