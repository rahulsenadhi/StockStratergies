import fs from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { createElement as h } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import { loadPlan } from "@/lib/desk/plan";
import { PLAN_TEXT, buyLine, buyStrategy, moneyLine, sharesProblem, strategyName, type PlanDoc } from "@/lib/desk/plan-text";
import { NAV } from "@/lib/desk/nav";

vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh: () => {} }) }));
const { PlanDesk } = await import("@/components/desk/plan/plan-desk");

const DOC: PlanDoc = {
  version: 1, generated_at: "2026-11-16T18:00:00+05:30", prices_as_of: "2026-11-16", stale: false,
  money: { total: 1000000, invested: 651799.03, cash: 348200.97 },
  strategies: [
    { id: "monthly_rotation", name: "Monthly rotation", kind: "basket", share_pct: 70, budget: 700000, value: 0,
      past: "about 21% a year, worst fall -12%, 3 years of data", has_feed: true },
    { id: "momentum_edge", name: "Momentum", kind: "signal", share_pct: 30, budget: 300000, value: 651799.03,
      past: "about 9% a year, worst fall -31%, 9 years of data", has_feed: true },
  ],
  sell: [{ symbol: "PFOCUS.NS", strategy: "momentum_edge", shares: 358, why: "Fell to its stop level (15% below your buy price)" }],
  buy: [{ symbol: "BRK.NS", strategy: "momentum_edge", price: 200, shares: 333, amount: 66600,
    hold: "Sell if it closes below its 220-day line or falls to ₹170.00 (-15%)" }],
  skipped: [{ symbol: "WAT.NS", strategy: "momentum_edge", why: "No free room in Momentum's 30% share" }],
  hold: [{ symbol: "APLAPOLLO.NS", strategy: "momentum_edge", shares: 20, pnl_pct: 4.2,
    rule: "Sell if it closes below ₹1,992.78 (220-day line) or falls to ₹1,872.02" }],
  notes: ["Momentum is above its 30% share; no new Momentum buys until it shrinks."],
  next_rotation: "2026-11-30", monthly_preview: ["BAJFINANCE.NS", "M&M.NS"],
};

async function dirWith(text: string | null): Promise<string> {
  const dir = await fs.mkdtemp(path.join(os.tmpdir(), "plan-"));
  if (text !== null) await fs.writeFile(path.join(dir, "ui_plan.json"), text);
  return dir;
}

describe("loadPlan", () => {
  it("returns the plan or null for missing, broken and newer-version files", async () => {
    expect((await loadPlan(await dirWith(JSON.stringify(DOC))))?.sell[0].symbol).toBe("PFOCUS.NS");
    expect(await loadPlan(await dirWith(null))).toBeNull();
    expect(await loadPlan(await dirWith("{broken"))).toBeNull();
    expect(await loadPlan(await dirWith(JSON.stringify({ ...DOC, version: 2 })))).toBeNull();
  });
});

describe("plan text", () => {
  it("words money and buys plainly", () => {
    expect(moneyLine(DOC.money)).toBe("Your money ₹10,00,000 · invested ₹6,51,799 · cash ₹3,48,201");
    expect(moneyLine({ total: null, invested: 651799, cash: 0 })).toBe("Your money: not set yet · invested ₹6,51,799");
    expect(buyLine(DOC.buy[0])).toBe("333 shares for about ₹66,600");
    expect(buyLine({ ...DOC.buy[0], shares: undefined, amount: undefined })).toBe("Amount after prices update");
  });

  it("names a Safe play buy next to its strategy", () => {
    expect(buyStrategy(DOC, DOC.buy[0])).toBe(strategyName(DOC, DOC.buy[0].strategy));
    expect(buyStrategy(DOC, { ...DOC.buy[0], safe_play: true })).toBe(`${strategyName(DOC, DOC.buy[0].strategy)} · Safe play`);
  });

  it("tells a PEAD buy to wait for the open check", () => {
    expect(buyLine({ ...DOC.buy[0], min_open: 1100.6 })).toBe(
      "333 shares for about ₹66,600 · only if it opens at ₹1,100.60 or more");
    expect(buyLine({ ...DOC.buy[0], shares: undefined, amount: undefined, min_open: 80 })).toBe(
      "Amount after prices update · only if it opens at ₹80.00 or more");
  });

  it("checks that shares add up to 100", () => {
    expect(sharesProblem({ monthly_rotation: 70, momentum_edge: 30 })).toBeNull();
    expect(sharesProblem({ monthly_rotation: 70, momentum_edge: 20 })).toBe("Shares must add up to 100% (now 90%).");
  });
});

describe("PlanDesk", () => {
  it("shows sell, buy, skipped, hold, rotation and settings in order", () => {
    const html = renderToStaticMarkup(h(PlanDesk, { doc: DOC }));
    const order = [PLAN_TEXT.sell, PLAN_TEXT.buy, PLAN_TEXT.hold, PLAN_TEXT.rotationTitle, PLAN_TEXT.settingsTitle]
      .map((t) => html.indexOf(t));
    expect(order.every((i) => i >= 0)).toBe(true);
    expect([...order].sort((a, b) => a - b)).toEqual(order);
    for (const t of ["PFOCUS.NS", "BRK.NS", "333 shares for about ₹66,600", "WAT.NS", "APLAPOLLO.NS", "Mon 30 Nov",
      "BAJFINANCE.NS", "about 21% a year", "Momentum is above its 30% share"]) expect(html).toContain(t);
  });

  it("shows empty lines and the old-prices banner", () => {
    const html = renderToStaticMarkup(h(PlanDesk, { doc: { ...DOC, sell: [], buy: [], skipped: [], stale: true } }));
    expect(html).toContain(PLAN_TEXT.nothingToSell);
    expect(html).toContain(PLAN_TEXT.nothingToBuy);
    expect(html).toContain(PLAN_TEXT.staleBanner);
  });

  it("never uses forbidden words or jargon", () => {
    const html = renderToStaticMarkup(h(PlanDesk, { doc: DOC })) + JSON.stringify(PLAN_TEXT);
    expect(html).not.toMatch(/guarantee|no loss|risk-free|must buy|\bsure\b|cagr|median|p25|p75/i);
  });
});

describe("navigation", () => {
  it("lists Today's plan first under Find stocks", () => {
    const find = NAV.find((g) => g.group === "FIND STOCKS")!;
    expect(find.items[0]).toMatchObject({ label: "Today's plan", href: "/plan" });
  });
});
