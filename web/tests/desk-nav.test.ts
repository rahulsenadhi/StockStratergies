import { describe, expect, test } from "vitest";
import { NAV, navHref, STREAMLIT_URL, strategyPageHref } from "@/lib/desk/nav";
import { formatPlain } from "@/lib/desk/format";

describe("desk nav", () => {
  test("labels, groups and order are verbatim from Streamlit", () => {
    expect(NAV.map((g) => [g.group, g.items.map((i) => i.label)])).toEqual([
      ["", ["Home"]],
      ["STRATEGIES", ["Browse strategies", "Create a strategy"]],
      ["FIND STOCKS", ["Today's plan", "My portfolio", "Monthly stock rotation", "Newly listed stocks (IPO)", "Price strength (Momentum)",
        "After earnings (PEAD)", "Stocks to review"]],
      ["EVALUATE", ["Understand past trades", "Compare past results", "Stock check"]],
    ]);
  });

  test("every menu item opens a page of this app, none the old Streamlit app", () => {
    expect(STREAMLIT_URL).toBe("http://localhost:8500");
    const hrefs = Object.fromEntries(NAV.flatMap((g) => g.items).map((i) => [i.label, navHref(i)]));
    expect(hrefs["Home"]).toEqual({ href: "/", external: false });
    expect(hrefs["Browse strategies"]).toEqual({ href: "/leaderboard", external: false });
    expect(hrefs["Create a strategy"]).toEqual({ href: "/strategy/new", external: false });
    expect(hrefs["Newly listed stocks (IPO)"]).toEqual({ href: "/ipo", external: false });
    expect(hrefs["Stocks to review"]).toEqual({ href: "/suggestions", external: false });
    expect(hrefs["Understand past trades"]).toEqual({ href: "/insights", external: false });
    expect(hrefs["Compare past results"]).toEqual({ href: "/compare", external: false });
    expect(Object.values(hrefs).every((h) => !h.external)).toBe(true);
  });

  test("IPO rows open /ipo; a custom strategy opens its own strategy page", () => {
    for (const key of ["IPO", "ipo_edge"]) {
      expect(strategyPageHref(key, "BAJFINANCE")).toEqual({ href: "/ipo?ticker=BAJFINANCE", external: false });
    }
    expect(strategyPageHref("my custom")).toEqual({ href: "/strategy/my%20custom", external: false });
  });

  test("PEAD opens the built PEAD screener, not the Streamlit app", () => {
    const pead = NAV[2].items.find((i) => i.label === "After earnings (PEAD)")!;
    expect(navHref(pead)).toEqual({ href: "/screener", external: false });
    for (const key of ["PEAD", "pead"]) {
      expect(strategyPageHref(key, "BAJFINANCE")).toEqual({ href: "/screener?ticker=BAJFINANCE", external: false });
    }
  });

  test("Monthly is built: candidate rows open /monthly with the ticker selected", () => {
    expect(strategyPageHref("Monthly", "HAL")).toEqual({ href: "/monthly?ticker=HAL", external: false });
    expect(strategyPageHref("monthly_rotation")).toEqual({ href: "/monthly", external: false });
    expect(strategyPageHref("Monthly", "M&M")).toEqual({ href: "/monthly?ticker=M%26M", external: false });
  });
});

describe("desk nav: Momentum", () => {
  test("Momentum is built: rows open /momentum with the ticker selected", () => {
    expect(strategyPageHref("Momentum", "TITAN")).toEqual({ href: "/momentum?ticker=TITAN", external: false });
    expect(strategyPageHref("momentum_edge")).toEqual({ href: "/momentum", external: false });
  });
});

describe("formatPlain", () => {
  test("matches Python '{:,}' for 2-decimal floats", () => {
    expect(formatPlain(25030.35)).toBe("25,030.35");
    expect(formatPlain(23264.1)).toBe("23,264.1");
    expect(formatPlain(24000)).toBe("24,000");
  });
});
