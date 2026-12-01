/**
 * Sell plan saved with a buy (Python core/sell_plan.py freezes and checks it).
 * Client-safe wording only: the buy form's plan choices with past odds, and a holding's plan rows.
 */
import { formatSigned, orDash, pyFixed } from "@/lib/desk/format";
import { money, type SellPlanStatus } from "@/lib/desk/portfolio-text";
import type { PlanStats, SellPlans } from "@/lib/desk/sell-plans-text";

export type PlanChoiceValue = "own" | "safe" | "risk";
export interface PlanChoice { value: PlanChoiceValue; label: string; detail: string }

export const SELL_PLAN_FIELD_NOTE =
  "Saved with this purchase and checked every time prices update. The levels never change later. " +
  "Place the stop and target as orders with your broker if you want them filled during the day.";

const pct = (v: number | null | undefined) => orDash(v, (x) => `${pyFixed(x * 100, 0)}%`);
const ret = (v: number | null | undefined) => orDash(v, (x) => `${formatSigned(x, 1)}%`);
const odds = (s: PlanStats) =>
  `Past trades: ${pct(s.success_rate)} made money, average ${ret(s.mean_return)}, worst ${ret(s.worst_return)}`;

const CHOICE_NAMES: Record<PlanChoiceValue, string> = { own: "Strategy's own exit", safe: "Safe", risk: "Risk" };

/** Own exit always; safe and risk only when the research found them for this strategy. */
export function planChoices(plans: SellPlans | null): PlanChoice[] {
  const out: PlanChoice[] = [{ value: "own", label: CHOICE_NAMES.own, detail: plans ? odds(plans.current_rule) : "" }];
  for (const value of ["safe", "risk"] as const) {
    const p = plans?.[value === "safe" ? "safe_plan" : "risk_plan"];
    if (p) out.push({ value, label: `${CHOICE_NAMES[value]}: ${p.label}`, detail: odds(p) });
  }
  return out;
}

const REACHED: Record<string, string> = {
  stop: "Stop reached", target: "Target reached", time: "Time limit reached",
  trail: "Fell back from its high", ema: "Closed below the 220-day average",
};

const own = <T>(map: Record<string, T>, key: string): T | undefined => (Object.hasOwn(map, key) ? map[key] : undefined);
const NO_DATE = "Buy date unknown, so only the latest price is checked";

function statusText(p: SellPlanStatus): string {
  if (p.state === "waiting") return p.date_known ? "Waiting: no level reached yet" : `Waiting: no level reached yet. ${NO_DATE}`;
  if (own(REACHED, p.state)) {
    return `${REACHED[p.state]}${p.date ? ` on ${p.date}` : ""}${p.level != null ? ` at ${money(p.level)}` : ""}`;
  }
  return "Not checked: no saved prices after the buy date";
}

/** Label/value rows for the holding detail; empty when the buy kept the strategy's own exit. */
export function planStatusRows(p: SellPlanStatus | null): [string, string][] {
  if (!p) return [];
  const name = own(CHOICE_NAMES, p.choice) ?? "Plan";
  const rows: [string, string][] = [["Sell plan", p.label ? `${name}: ${p.label}` : name]];
  if (p.stop_price != null) rows.push(["Plan stop (sell if price falls to)", money(p.stop_price)]);
  if (p.target_price != null) rows.push(["Plan target (sell if price rises to)", money(p.target_price)]);
  if (p.sell_by_day != null) {
    rows.push(["Plan time limit", p.days_held != null ? `Day ${p.days_held} of ${p.sell_by_day}` : `${p.sell_by_day} trading days`]);
  }
  rows.push(["Plan status", statusText(p)]);
  return rows;
}
