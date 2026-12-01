import { describe, expect, test } from "vitest";
import { mapEvaluation } from "@/lib/desk/portfolio-text";
import { planChoices, planStatusRows } from "@/lib/desk/sell-plan-choice";
import type { SellPlans } from "@/lib/desk/sell-plans-text";

const stats = (success: number, mean: number, worst: number) => ({
  success_rate: success, median_return: 0, mean_return: mean, worst_return: worst, n: 97,
});
const PLANS = {
  current_rule: stats(0.371, 11.43, -22.94),
  safe_plan: { ...stats(0.381, -1.56, -12.44), rule_key: "s8_t10", label: "Stop -8%, sell at +10%",
    low_confidence: false, times_chosen: { chosen: 8, periods: 8 } },
  risk_plan: null,
} as unknown as SellPlans;

describe("sell plan choices on the buy form", () => {
  test("own exit first, then the plans the research found, with past odds", () => {
    expect(planChoices(PLANS)).toEqual([
      { value: "own", label: "Strategy's own exit", detail: "Past trades: 37% made money, average +11.4%, worst -22.9%" },
      { value: "safe", label: "Safe: Stop -8%, sell at +10%", detail: "Past trades: 38% made money, average -1.6%, worst -12.4%" },
    ]);
  });

  test("without research only the own exit is offered", () => {
    expect(planChoices(null)).toEqual([{ value: "own", label: "Strategy's own exit", detail: "" }]);
  });
});

describe("sell plan status on a holding", () => {
  const ev = (plan: Record<string, unknown> | undefined) =>
    mapEvaluation({ symbol: "A.NS", action: "HOLD", levels: plan ? { sell_plan: plan } : {} });

  test("no plan saved gives no rows", () => {
    expect(ev(undefined).levels.sell_plan).toBeNull();
    expect(planStatusRows(null)).toEqual([]);
  });

  test("waiting plan lists its levels in plain words", () => {
    const plan = ev({ choice: "safe", label: "Stop -8%, sell at +10%", state: "waiting", stop_price: 92,
      target_price: 110, sell_by_day: 40, days_held: 12 }).levels.sell_plan;
    expect(planStatusRows(plan)).toEqual([
      ["Sell plan", "Safe: Stop -8%, sell at +10%"],
      ["Plan stop (sell if price falls to)", "₹92.00"],
      ["Plan target (sell if price rises to)", "₹110.00"],
      ["Plan time limit", "Day 12 of 40"],
      ["Plan status", "Waiting: no level reached yet"],
    ]);
  });

  test("reached plan says which level and when", () => {
    const plan = ev({ choice: "risk", label: "Stop -15%", state: "stop", date: "2026-11-03", level: 85,
      stop_price: 85 }).levels.sell_plan;
    expect(planStatusRows(plan).at(-1)).toEqual(["Plan status", "Stop reached on 2026-11-03 at ₹85.00"]);
    expect(planStatusRows(plan)[0]).toEqual(["Sell plan", "Risk: Stop -15%"]);
  });
});

describe("sell plan status edge cases", () => {
  const status = (over: Record<string, unknown>) => mapEvaluation({ symbol: "A.NS", action: "HOLD", levels: {
    sell_plan: { choice: "safe", label: "Stop -8%", state: "waiting", stop_price: 92, date_known: true, ...over } } }).levels.sell_plan;

  test("unknown state says no saved prices", () => {
    expect(planStatusRows(status({ state: "unknown" })).at(-1)).toEqual(["Plan status", "Not checked: no saved prices after the buy date"]);
  });

  test("buy date unknown is said plainly", () => {
    expect(planStatusRows(status({ date_known: false })).at(-1))
      .toEqual(["Plan status", "Waiting: no level reached yet. Buy date unknown, so only the latest price is checked"]);
  });

  test("odd names from the file fall back to plain text", () => {
    expect(planStatusRows(status({ choice: "constructor", state: "toString" }))).toEqual([
      ["Sell plan", "Plan: Stop -8%"], ["Plan stop (sell if price falls to)", "₹92.00"],
      ["Plan status", "Not checked: no saved prices after the buy date"]]);
  });
});
