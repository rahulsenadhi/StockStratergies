import { createElement as h } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { CompareDesk } from "@/components/desk/compare/compare-desk";
import { beatText, evidenceLines, strategyWarning, yearCell, type Evidence, type UiCompare } from "@/lib/desk/compare-text";

const DOC: UiCompare = {
  version: 1, generated_at: "2026-12-02T00:00:00+05:30", years: [2023, 2024],
  strategies: [
    { id: "pead", name: "PEAD", start: "2021-01-01", end: "2026-12-01", cagr: 10.57, max_dd: -7.62, error: null,
      years: { "2023": { ret: 26.76, worst_fall: -4.1, partial: false, flat: false }, "2024": { ret: 12.96, worst_fall: -3, partial: true, flat: false } },
      beat_nifty: { years: 1, of: 1 },
      evidence: { n: 45, unit: "trades", win_pct: 77.78, win_lo: 63.73, win_hi: 87.46, mean: 13.93, mean_lo: 7.79, mean_hi: 21.05,
        verdict: "some", text: "Some evidence: the average is above zero, but only 45 trades" },
      warning: "Uses today's list. Not proven." },
    { id: "ipo_edge", name: "IPO", start: null, end: null, cagr: null, max_dd: null, error: "missing CSV: x", years: {},
      beat_nifty: { years: 0, of: 0 }, evidence: null },
  ],
  nifty: { years: { "2023": { ret: 20.03, worst_fall: -5, partial: false, flat: false } }, error: null },
  chart: [],
};

describe("compare text", () => {
  it("words a year's result plainly", () => {
    expect(yearCell(DOC.strategies[0].years["2023"])).toEqual({ text: "+26.8%", sub: "worst fall -4.1%", tone: "gain" });
    expect(yearCell(DOC.strategies[0].years["2024"])).toEqual({ text: "+13.0%*", sub: "worst fall -3.0%", tone: "gain" });
    expect(yearCell({ ret: 0, worst_fall: 0, partial: false, flat: true })).toEqual({ text: "No trades", sub: "", tone: "muted" });
    expect(yearCell(undefined)).toEqual({ text: "—", sub: "", tone: "muted" });
    expect(yearCell({ ret: -3.94, worst_fall: -12.5, partial: false, flat: false }).tone).toBe("loss");
  });

  it("says how often a strategy beat Nifty", () => {
    expect(beatText({ years: 3, of: 3 })).toBe("Beat Nifty in 3 of 3 full years");
    expect(beatText({ years: 0, of: 0 })).toBe("No full year to compare yet");
  });
});

describe("research warning", () => {
  it("is found by strategy id, else null", () => {
    expect(strategyWarning(DOC, "pead")).toBe("Uses today's list. Not proven.");
    expect(strategyWarning(DOC, "ipo_edge")).toBeNull();
    expect(strategyWarning(null, "pead")).toBeNull();
  });
});

describe("evidence lines", () => {
  it("give the win rate and average with their likely ranges", () => {
    const e = DOC.strategies[0].evidence as Evidence;
    expect(evidenceLines(e)).toEqual({
      verdict: "Some evidence: the average is above zero, but only 45 trades", tone: "info",
      win: "Won 78% of 45 trades · likely 64%–87%",
      avg: "Average +13.9% per trade · likely +7.8% to +21.1%",
    });
    const m: Evidence = { ...e, unit: "months", n: 35, verdict: "unproven", text: "Not proven: x" };
    expect(evidenceLines(m)).toMatchObject({ tone: "warn", win: "Up in 78% of 35 months · likely 64%–87%",
      avg: "Average +13.9% a month · likely +7.8% to +21.1%" });
  });
});

describe("CompareDesk", () => {
  it("shows every year, every strategy, Nifty, and a read error plainly", () => {
    const html = renderToStaticMarkup(h(CompareDesk, { data: DOC }));
    const text = html.replace(/<[^>]*>/g, " ").replace(/&#x27;/g, "'").replace(/&quot;/g, '"').replace(/&amp;/g, "&");
    for (const s of ["PEAD", "IPO", "Nifty 50", "2023", "2024", "+26.8%", "+20.0%", "Beat Nifty in 1 of 1 full years",
      "Won 78% of 45 trades", "tuned on these same years", "Read before investing", "Uses today's list. Not proven."]) {
      expect(text).toContain(s);
    }
    expect(text).toContain("could not be read");
    expect(text).not.toMatch(/NaN|null|undefined/);
  });
});
