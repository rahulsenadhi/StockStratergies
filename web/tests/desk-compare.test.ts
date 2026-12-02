import { createElement as h } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { CompareDesk } from "@/components/desk/compare/compare-desk";
import { beatText, yearCell, type UiCompare } from "@/lib/desk/compare-text";

const DOC: UiCompare = {
  version: 1, generated_at: "2026-12-02T00:00:00+05:30", years: [2023, 2024],
  strategies: [
    { id: "pead", name: "PEAD", start: "2021-01-01", end: "2026-12-01", cagr: 10.57, max_dd: -7.62, error: null,
      years: { "2023": { ret: 26.76, worst_fall: -4.1, partial: false, flat: false }, "2024": { ret: 12.96, worst_fall: -3, partial: true, flat: false } },
      beat_nifty: { years: 1, of: 1 } },
    { id: "ipo_edge", name: "IPO", start: null, end: null, cagr: null, max_dd: null, error: "missing CSV: x", years: {},
      beat_nifty: { years: 0, of: 0 } },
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

describe("CompareDesk", () => {
  it("shows every year, every strategy, Nifty, and a read error plainly", () => {
    const html = renderToStaticMarkup(h(CompareDesk, { data: DOC }));
    const text = html.replace(/<[^>]*>/g, " ");
    for (const s of ["PEAD", "IPO", "Nifty 50", "2023", "2024", "+26.8%", "+20.0%", "Beat Nifty in 1 of 1 full years"]) {
      expect(text).toContain(s);
    }
    expect(text).toContain("could not be read");
    expect(text).not.toMatch(/NaN|null|undefined/);
  });
});
