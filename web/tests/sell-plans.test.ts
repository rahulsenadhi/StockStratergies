import fs from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { createElement as h } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import { loadSellPlans, type SellPlans } from "@/lib/desk/sell-plans";
import { SELL_PLANS_EMPTY, SELL_PLANS_TITLE, sellPlanText } from "@/lib/desk/sell-plans-text";

vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh: () => {} }) }));
const { HoldExitCard } = await import("@/components/desk/hold-exit-card");

const plan = (over: Partial<NonNullable<SellPlans["safe_plan"]>> = {}) => ({
  rule_key: "s8_t10", label: "Stop -8%, sell at +10%", success_rate: 0.4, median_return: -8.4, mean_return: -1.27,
  worst_return: -12.44, median_days_held: 7, n: 110, open_at_horizon: 0, low_confidence: false,
  times_chosen: { chosen: 7, periods: 8 }, ...over,
});

const MOMENTUM: SellPlans = {
  strategy: "momentum_edge", trades: 144, scored: 142, skipped: { price_jump: 2 }, data_cut: 1,
  history: "2017-2026", short_history: false,
  validation: "Each plan was picked using earlier years and checked on a later year it had not seen (2019-2026).",
  as_traded: { success_rate: 0.31, median_return: -11.08, mean_return: 5.08, worst_return: -22.94, n: 142 },
  current_rule: { success_rate: 0.318, median_return: -11.77, mean_return: 6.65, worst_return: -22.94, median_days_held: 77, n: 110, open_at_horizon: 0 },
  safe_plan: plan(),
  risk_plan: plan({ rule_key: "s15", label: "Stop -15%, otherwise hold up to 250 days", success_rate: 0.3,
    median_return: -15.37, mean_return: 3.72, worst_return: -21.2, median_days_held: 44, open_at_horizon: 26,
    times_chosen: { chosen: 6, periods: 8 } }),
  safe_beats_current: true,
  wait_time: { dipped: 138, recovered: 80, never_recovered: 40, still_below: 18, median_days_to_recover: 33,
    never_recovered_pct: 0.333, median_dip_pct: -21.02 },
  segments: [
    { feature: "volatility_20d", bucket: "middle", n: 37, safe_success: 0.568, safe_median: 9.52, current_success: 0.378, small_sample: false },
    { feature: "entry_type", bucket: "ATH", n: 70, safe_success: 0.457, safe_median: -8.4, current_success: 0.314, small_sample: false },
    { feature: "entry_type", bucket: "52W_HIGH_FALLBACK", n: 9, safe_success: 0.3, safe_median: -8.4, current_success: 0.3, small_sample: true },
  ],
};

async function writeDoc(doc: unknown): Promise<string> {
  const dir = await fs.mkdtemp(path.join(os.tmpdir(), "sellplans-"));
  await fs.writeFile(path.join(dir, "sell_rules_research.json"), typeof doc === "string" ? doc : JSON.stringify(doc));
  return dir;
}

describe("loadSellPlans", () => {
  it("loads a strategy and returns null for missing, broken, newer-version or errored files", async () => {
    const good = await writeDoc({ version: 1, strategies: { momentum_edge: MOMENTUM, ipo_edge: { error: "boom" } } });
    expect((await loadSellPlans("momentum_edge", good))?.safe_plan?.rule_key).toBe("s8_t10");
    expect(await loadSellPlans("ipo_edge", good)).toBeNull();
    expect(await loadSellPlans("monthly_rotation", good)).toBeNull();
    expect(await loadSellPlans("momentum_edge", await fs.mkdtemp(path.join(os.tmpdir(), "none-")))).toBeNull();
    expect(await loadSellPlans("momentum_edge", await writeDoc("{broken"))).toBeNull();
    expect(await loadSellPlans("momentum_edge", await writeDoc({ version: 2, strategies: {} }))).toBeNull();
  });

  it("loads PEAD sell plans", async () => {
    const dir = await writeDoc({ version: 1, strategies: { pead: { ...MOMENTUM, strategy: "pead" } } });
    expect((await loadSellPlans("pead", dir))?.strategy).toBe("pead");
  });
});

describe("sellPlanText", () => {
  it("leads with a plain decision line", () => {
    expect(sellPlanText(MOMENTUM).verdict).toBe(
      "Most profit on past trades: the current rule. Most trades that made money: the safe plan.");
    const both = sellPlanText({ ...MOMENTUM, safe_plan: plan({ mean_return: 9.0 }) });
    expect(both.verdict).toBe("Best on both counts in past trades: the safe plan.");
  });

  it("formats the table in plain words", () => {
    const t = sellPlanText(MOMENTUM);
    expect(t.asTraded).toBe("Made money as traded: 31% of 142 past trades (after charges)");
    expect(t.coverage).toBe("Tested on 142 of 144 past trades; 2 left out because of price-data problems.");
    expect(t.columns).toEqual(["", "Current rule", "Safe plan (stop at most 8%)", "Risk plan"]);
    const row = (k: string) => t.rows.find((r) => r.key === k)!;
    expect(row("rule")).toMatchObject({ label: "Rule", current: "As traded (strategy's own exits)", safe: "Stop -8%, sell at +10%" });
    expect(row("success")).toMatchObject({ label: "Trades that made money", current: "32%", safe: "40%", risk: "30%" });
    expect(row("mean")).toMatchObject({ label: "Average result", current: "+6.7%", safe: "-1.3%", risk: "+3.7%" });
    expect(row("typical")).toMatchObject({ label: "Typical trade", safe: "-8.4%" });
    expect(row("worst")).toMatchObject({ label: "Worst loss", safe: "-12.4%", risk: "-21.2%" });
    expect(row("days")).toMatchObject({ label: "Typical days held", current: "77", safe: "7", risk: "44" });
    expect(row("n")).toMatchObject({ label: "Trades tested", current: "110", safe: "110", risk: "110 (26 still held at the end)" });
  });

  it("explains wait time, plan notes and warnings in plain words", () => {
    const t = sellPlanText(MOMENTUM);
    expect(t.waitTime).toBe("If you hold through a dip: 80 of 138 trades that fell below the buy price came back to it, " +
      "usually within 33 trading days. 33% of those with a full year of prices never came back. " +
      "18 were still below at the latest price. Typical dip: -21.0%.");
    expect(t.safeNotes).toEqual(["Picked as best in 7 of 8 tests"]);
    expect(t.warnings).toEqual(["The safe plan made less on average than the current rule on the same trades.",
      "The risk plan made less on average than the current rule on the same trades."]);
    expect(t.notes).toContain("A stock can open below the stop, so the worst loss can be bigger than the stop.");
    expect(t.notes.some((n) => n.includes("broker"))).toBe(true);            // Momentum stop note
    expect(sellPlanText({ ...MOMENTUM, strategy: "monthly_rotation" }).notes.some((n) => n.includes("broker"))).toBe(false);
    expect(t.validation).toBe(MOMENTUM.validation);
    expect(t.shortHistory).toBeNull();
  });

  it("hides small groups and uses plain group names", () => {
    const t = sellPlanText(MOMENTUM);
    expect(t.segmentsHeading).toBe("Which stocks did better (safe plan, past trades)");
    expect(t.segmentRows).toEqual([
      { id: "volatility_20d:middle", feature: "How much it swings (last 20 days)", group: "Middle", trades: "37", safe: "57%", current: "38%" },
      { id: "entry_type:ATH", feature: "Breakout type", group: "All-time high", trades: "70", safe: "46%", current: "31%" },
    ]);
    const none = sellPlanText({ ...MOMENTUM, segments: MOMENTUM.segments.map((s) => ({ ...s, small_sample: true })) });
    expect(none.segmentRows).toEqual([]);
    expect(none.segmentsEmpty).toBe("No group has 15 or more trades yet.");
  });

  it("shows rough, not-better, losing and missing-plan lines", () => {
    const shaky = sellPlanText({
      ...MOMENTUM, short_history: true, safe_beats_current: false,
      safe_plan: plan({ n: 12, low_confidence: true, times_chosen: { chosen: 0, periods: 1 } }),
      risk_plan: plan({ mean_return: -4.96 }),
    });
    expect(shaky.safeNotes).toEqual(["Picked as best in 0 of 1 tests", "Only 12 trades tested, so treat as rough",
      "The best rule changed from test to test, so treat this plan as rough"]);
    expect(shaky.warnings).toContain("No sell rule with an 8% stop beat the current rule on past trades.");
    expect(shaky.warnings).toContain("The risk plan lost money on average on the later trades.");
    expect(shaky.shortHistory).toBe("Short history: about 1 year of trades");
    const empty = sellPlanText({ ...MOMENTUM, safe_plan: null });
    expect(empty.warnings).toContain("Not enough past trades to choose a safe plan.");
    expect(empty.rows.find((r) => r.key === "success")?.safe).toBe("—");
  });

  it("never uses forbidden words or jargon", () => {
    const t = sellPlanText(MOMENTUM);
    const all = JSON.stringify(t) + SELL_PLANS_TITLE + SELL_PLANS_EMPTY;
    expect(all).not.toMatch(/guarantee|no loss|100%|risk-free|out-of-sample|walk-forward|median|p25|p75|tercile/i);
  });
});

describe("HoldExitCard with plans", () => {
  it("renders the section inside the card, also when rec is null", () => {
    const html = renderToStaticMarkup(h(HoldExitCard, { rec: null, title: "Hold and exit plan", plans: MOMENTUM }));
    expect(html).toContain(SELL_PLANS_TITLE);
    expect(html).toContain("Stop -8%, sell at +10%");
    expect(html).toContain("Most profit on past trades");
  });

  it("shows the empty line when the research file is missing", () => {
    const html = renderToStaticMarkup(h(HoldExitCard, { rec: null, title: "Hold and exit plan", plans: null }));
    expect(html).toContain(SELL_PLANS_EMPTY);
  });
});
