/**
 * Sell plan saved with a buy (Python core/sell_plan.py freezes and checks it).
 * Client-safe wording only: the buy form's plan choices with past odds, and a holding's plan rows.
 */
import { formatSigned, orDash, pyFixed } from "@/lib/desk/format";
import { money, type SellPlanStatus } from "@/lib/desk/portfolio-text";
import type { PlanStats, SellPlans } from "@/lib/desk/sell-plans-text";

export type PlanChoiceValue = "own" | "safe" | "risk" | "safe_play";
export interface PlanChoice { value: PlanChoiceValue; label: string; detail: string }

export const SELL_PLAN_FIELD_NOTE =
  "Saved with this purchase and checked every time prices update. The levels never change later. " +
  "Place the stop and target as orders with your broker if you want them filled during the day.";

const pct = (v: number | null | undefined) => orDash(v, (x) => `${pyFixed(x * 100, 0)}%`);
const ret = (v: number | null | undefined) => orDash(v, (x) => `${formatSigned(x, 1)}%`);
const odds = (s: PlanStats) =>
  `Past trades: ${pct(s.success_rate)} made money, average ${ret(s.mean_return)}, worst ${ret(s.worst_return)}`;

const CHOICE_NAMES: Record<PlanChoiceValue, string> = {
  own: "Strategy's own exit", safe: "Safe", risk: "Risk", safe_play: "Safe play",
};
/** Python core/edge_filters.py SAFE_PLAY_STOP_PCT / SAFE_PLAY_WITHIN_PCT. */
const SAFE_PLAY_CHOICE: PlanChoice = {
  value: "safe_play",
  label: "Safe play: 6% stop until the 52-week high, then the strategy's own exit",
  detail: "For a Safe play stock on the Momentum list (0–4% below its 52-week high). Sells if the close falls 6% " +
    "below your buy price before it passes that high; after that the strategy's 15% stop and 220-day line apply.",
};

/** Own exit always; safe and risk only when the research found them; Safe play on Momentum Edge only. */
export function planChoices(plans: SellPlans | null, strategy = ""): PlanChoice[] {
  const out: PlanChoice[] = [{ value: "own", label: CHOICE_NAMES.own, detail: plans ? odds(plans.current_rule) : "" }];
  for (const value of ["safe", "risk"] as const) {
    const p = plans?.[value === "safe" ? "safe_plan" : "risk_plan"];
    if (p) out.push({ value, label: `${CHOICE_NAMES[value]}: ${p.label}`, detail: odds(p) });
  }
  if (strategy === "momentum_edge") out.push(SAFE_PLAY_CHOICE);
  return out;
}

const REACHED: Record<string, string> = {
  stop: "Stop reached", target: "Target reached", time: "Time limit reached",
  trail: "Fell back from its high", ema: "Closed below the 220-day average",
  safe_stop: "Closed below the 6% stop",
};

const own = <T>(map: Record<string, T>, key: string): T | undefined => (Object.hasOwn(map, key) ? map[key] : undefined);
const NO_DATE = "Buy date unknown, so only the latest price is checked";

function statusText(p: SellPlanStatus): string {
  if (p.state === "broke_out") {
    return `Passed the 52-week high${p.date ? ` on ${p.date}` : ""}: the strategy's own exit applies now`;
  }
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
  if (p.breakout_level != null) {
    rows.push(["52-week high (after a close above it, the strategy's own exit)", money(p.breakout_level)]);
  }
  if (p.target_price != null) rows.push(["Plan target (sell if price rises to)", money(p.target_price)]);
  if (p.sell_by_day != null) {
    rows.push(["Plan time limit", p.days_held != null ? `Day ${p.days_held} of ${p.sell_by_day}` : `${p.sell_by_day} trading days`]);
  }
  rows.push(["Plan status", statusText(p)]);
  return rows;
}
