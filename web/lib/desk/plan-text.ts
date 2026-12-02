/**
 * Pure (client-safe) types and plain-words text for Today's plan (ui_plan.json, written by
 * precompute_ui_plan.py). Python computes every number; this file only words them.
 */

export interface PlanStrategy {
  id: string; name: string; kind: "basket" | "signal"; share_pct: number; budget: number | null;
  value: number; past: string | null; has_feed: boolean;
}
export interface PlanSell { symbol: string; strategy: string; shares: number; why: string }
export interface PlanBuy { symbol: string; strategy: string; price: number; shares?: number; amount?: number; hold: string;
  /** PEAD: buy only if the next open is at or above this price. */
  min_open?: number;
  /** Momentum Safe play: an early buy below the 52-week high (breakout_level). */
  safe_play?: boolean; breakout_level?: number }
export interface PlanSkip { symbol: string; strategy: string; why: string }
export interface PlanHold { symbol: string; strategy: string; shares: number; pnl_pct: number | null; rule: string }
export interface PlanMoney { total: number | null; invested: number; cash: number }

export interface PlanDoc {
  version: number; generated_at: string; prices_as_of: string | null; stale: boolean;
  money: PlanMoney; strategies: PlanStrategy[]; sell: PlanSell[]; buy: PlanBuy[]; skipped: PlanSkip[];
  hold: PlanHold[]; notes: string[]; next_rotation: string | null; monthly_preview: string[];
}

export const PLAN_TEXT = {
  title: "Today's plan",
  sub: "What to sell, buy and keep today, from all your strategies. You place the orders yourself.",
  notReady: "Today's plan has not been built yet. Run Update all data.",
  staleBanner: "Prices are old. Update data first. Buy amounts are hidden until prices are fresh.",
  sell: "Sell today",
  buy: "Buy today",
  skipped: "Not bought today",
  hold: "Keep holding",
  nothingToSell: "Nothing to sell today.",
  nothingToBuy: "Nothing to buy today.",
  nothingHeld: "You hold nothing yet.",
  rotationTitle: "Monthly rotation",
  previewNote: "Current top 5 (may still change before the rotation day):",
  settingsTitle: "Your money and strategy shares",
  totalLabel: "Total money (including what is already invested)",
  save: "Save and rebuild the plan",
  saving: "Saving…",
  sharesHelp: "Shares must add up to 100%. New strategies start at 0% until you give them a share.",
  noFeed: "No daily picks from this strategy yet",
  honesty: "Based on past results, which can differ from what happens next. Nothing is bought or sold automatically.",
} as const;

const inr = (v: number): string => `₹${Math.round(v).toLocaleString("en-IN")}`;

export function moneyLine(m: PlanMoney): string {
  return m.total == null
    ? `Your money: not set yet · invested ${inr(m.invested)}`
    : `Your money ${inr(m.total)} · invested ${inr(m.invested)} · cash ${inr(m.cash)}`;
}

const rupees = (v: number): string =>
  `₹${v.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;

export function buyLine(b: PlanBuy): string {
  const size = b.shares == null || b.amount == null ? "Amount after prices update" : `${b.shares} shares for about ${inr(b.amount)}`;
  return b.min_open == null ? size : `${size} · only if it opens at ${rupees(b.min_open)} or more`;
}

export function pnlText(p: number | null): string {
  return p == null ? "" : `${p >= 0 ? "+" : ""}${p.toFixed(1)}%`;
}

export function dayText(iso: string | null): string {
  if (!iso) return "month-end";
  const d = new Date(`${iso}T00:00:00Z`);
  const wd = d.toLocaleDateString("en-GB", { weekday: "short", timeZone: "UTC" });
  const mon = d.toLocaleDateString("en-GB", { month: "short", timeZone: "UTC" });
  return `${wd} ${d.getUTCDate()} ${mon}`;
}

export function pricesLine(doc: PlanDoc): string {
  return doc.prices_as_of ? `Prices up to ${dayText(doc.prices_as_of)}` : "No price date yet";
}

export function strategyName(doc: PlanDoc, id: string): string {
  return doc.strategies.find((s) => s.id === id)?.name ?? id;
}

/** Strategy shown under a buy; a Safe play says so. */
export function buyStrategy(doc: PlanDoc, b: PlanBuy): string {
  const name = strategyName(doc, b.strategy);
  return b.safe_play ? `${name} · Safe play` : name;
}

/** Client-side check before saving; Python validates again and has the final word. */
export function sharesProblem(shares: Record<string, number>): string | null {
  const total = Object.values(shares).reduce((a, v) => a + (Number.isFinite(v) ? v : 0), 0);
  return Math.abs(total - 100) > 0.01 ? `Shares must add up to 100% (now ${Number(total.toFixed(2))}%).` : null;
}
