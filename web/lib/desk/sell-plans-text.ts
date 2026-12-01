/**
 * Pure (client-safe) types and display text for the sell-plan research saved by
 * research_sell_rules.py (sell_rules_research.json). Python computes every number;
 * this file only words them, in plain language, decision first. No node:fs here.
 */
import { formatSigned, orDash, pyFixed } from "@/lib/desk/format";

export interface PlanStats {
  success_rate: number | null;
  median_return: number | null;
  mean_return: number | null;
  worst_return: number | null;
  median_days_held?: number | null;
  n: number;
  open_at_horizon?: number;
}

export interface SellPlan extends PlanStats {
  rule_key: string;
  label: string;
  low_confidence: boolean;
  times_chosen: { chosen: number; periods: number };
}

export interface Segment {
  feature: string;
  bucket: string;
  n: number;
  safe_success: number;
  safe_median: number;
  current_success: number | null;
  small_sample: boolean;
}

export interface WaitTime {
  dipped: number;
  recovered: number;
  never_recovered?: number;
  still_below?: number;
  median_days_to_recover: number | null;
  never_recovered_pct: number | null;
  median_dip_pct: number | null;
}

export type SellPlanStrategy = "momentum_edge" | "monthly_rotation" | "ipo_edge" | "pead";

export interface SellPlans {
  strategy?: SellPlanStrategy;
  trades: number;
  scored: number;
  skipped: Record<string, number>;
  data_cut?: number;
  history: string | null;
  short_history: boolean;
  validation: string;
  as_traded: Omit<PlanStats, "median_days_held" | "open_at_horizon">;
  current_rule: PlanStats;
  safe_plan: SellPlan | null;
  risk_plan: SellPlan | null;
  safe_beats_current: boolean;
  wait_time: WaitTime;
  segments: Segment[];
}

export const SELL_PLANS_TITLE = "Sell plans from past trades";
export const SELL_PLANS_EMPTY = "Sell-plan research not run yet. It runs with Update data.";
const COLUMNS = ["", "Current rule", "Safe plan (stop at most 8%)", "Risk plan"] as const;
const SEGMENTS_HEADING = "Which stocks did better (safe plan, past trades)";
const SEGMENT_COLUMNS = ["What we looked at", "Group", "Trades", "Safe plan: made money", "Current rule: made money"] as const;
const CURRENT_RULE_TEXT = "As traded (strategy's own exits)";
const NOTES = [
  "How these were tested: the method that picks each plan was checked on later trades it had not seen. " +
    "The plan shown is its pick using all past trades.",
  "Results include charges and 0.1% slippage per side, for a ₹1,00,000 trade.",
  "A stock can open below the stop, so the worst loss can be bigger than the stop.",
];
const MOMENTUM_STOP_NOTE = "Here a stop works like a stop-loss order placed with your broker. " +
  "The strategy's own stop waits for the day's close and sells the next morning.";
const ROUGH_COUNT = (n: number) => `Only ${n} trades tested, so treat as rough`;
const UNSTABLE = "The best rule changed from test to test, so treat this plan as rough";
const SAFE_NOT_BETTER = "No sell rule with an 8% stop beat the current rule on past trades.";
const SAFE_NONE = "Not enough past trades to choose a safe plan.";
const LESS_THAN_CURRENT = (name: string) => `The ${name} made less on average than the current rule on the same trades.`;
const RISK_LOSES = "The risk plan lost money on average on the later trades.";
const NO_SEGMENTS = "No group has 15 or more trades yet.";
const FEATURE_NAMES: Record<string, string> = {
  volatility_20d: "How much it swings (last 20 days)", volume_surge: "Volume vs usual",
  ema_distance_pct: "How far above its 220-day average", price: "Share price", entry_type: "Breakout type",
  setup_type: "IPO setup",
};
const GROUP_NAMES: Record<string, string> = {
  low: "Low", middle: "Middle", high: "High", ATH: "All-time high", "52W_HIGH_FALLBACK": "52-week high",
  STANDARD: "Standard", "EARLY BOOM": "Early boom", "U-TURN": "U-turn", FLAG: "Flag",
};
const SKIP_REASONS: Record<string, string> = {
  price_jump: "price-data problems", price_mismatch: "price-data problems", too_few_bars: "too recent to judge",
  no_prices: "no price file",
};

const pct = (v: number | null | undefined): string => orDash(v, (x) => `${pyFixed(x * 100, 0)}%`);
const ret = (v: number | null | undefined): string => orDash(v, (x) => `${formatSigned(x, 1)}%`);

export interface PlanRow { key: string; label: string; current: string; safe: string; risk: string }
export interface SegmentRow { id: string; feature: string; group: string; trades: string; safe: string; current: string }

function planNotes(p: SellPlan | null): string[] {
  if (!p) return [];
  const { chosen, periods } = p.times_chosen;
  const notes = periods > 0 ? [`Picked as best in ${chosen} of ${periods} tests`] : [];
  if (p.low_confidence) notes.push(ROUGH_COUNT(p.n));
  if (periods > 0 && chosen / periods < 0.5) notes.push(UNSTABLE);
  return notes;
}

function waitText(w: WaitTime): string | null {
  if (!w.dipped) return null;
  const parts = [`If you hold through a dip: ${w.recovered} of ${w.dipped} trades that fell below the buy price came back to it` +
    (w.median_days_to_recover != null ? `, usually within ${w.median_days_to_recover} trading days.` : ".")];
  if (w.never_recovered_pct != null) {
    parts.push(`${pyFixed(w.never_recovered_pct * 100, 0)}% of those with a full year of prices never came back.`);
  }
  if (w.still_below) parts.push(`${w.still_below} were still below at the latest price.`);
  if (w.median_dip_pct != null) parts.push(`Typical dip: ${pyFixed(w.median_dip_pct, 1)}%.`);
  return parts.join(" ");
}

function coverageText(p: SellPlans): string {
  const left: Record<string, number> = {};
  for (const [reason, n] of Object.entries(p.skipped)) {
    const why = SKIP_REASONS[reason] ?? reason;
    left[why] = (left[why] ?? 0) + n;
  }
  const extra = Object.entries(left).map(([why, n]) => `${n} left out because of ${why}`);
  return `Tested on ${p.scored} of ${p.trades} past trades` + (extra.length ? `; ${extra.join("; ")}.` : ".");
}

type Named = { name: string; stats: PlanStats };

function verdictText(options: Named[]): string {
  const best = (f: (s: PlanStats) => number | null) => options
    .filter((o) => f(o.stats) != null)
    .reduce<Named | null>((a, o) => (a === null || (f(o.stats) as number) > (f(a.stats) as number) ? o : a), null);
  const profit = best((s) => s.mean_return), wins = best((s) => s.success_rate);
  if (!profit || !wins) return "";
  if (profit === wins) return `Best on both counts in past trades: the ${profit.name}.`;
  return `Most profit on past trades: the ${profit.name}. Most trades that made money: the ${wins.name}.`;
}

/** Every display string for the sell-plans section of the Hold and exit card. */
export function sellPlanText(p: SellPlans) {
  const c = p.current_rule, s = p.safe_plan, r = p.risk_plan;
  const row = (key: string, label: string, f: (x: PlanStats) => string): PlanRow => ({
    key, label, current: f(c), safe: s ? f(s) : "—", risk: r ? f(r) : "—",
  });
  const tested = (x: PlanStats) => String(x.n) + (x.open_at_horizon ? ` (${x.open_at_horizon} still held at the end)` : "");
  const rows: PlanRow[] = [
    { key: "rule", label: "Rule", current: CURRENT_RULE_TEXT, safe: s?.label ?? "—", risk: r?.label ?? "—" },
    row("success", "Trades that made money", (x) => pct(x.success_rate)),
    row("mean", "Average result", (x) => ret(x.mean_return)),
    row("typical", "Typical trade", (x) => ret(x.median_return)),
    row("worst", "Worst loss", (x) => ret(x.worst_return)),
    row("days", "Typical days held", (x) => orDash(x.median_days_held, String)),
    row("n", "Trades tested", tested),
  ];
  const options: Named[] = [{ name: "current rule", stats: c }];
  if (s) options.push({ name: "safe plan", stats: s });
  if (r) options.push({ name: "risk plan", stats: r });
  const below = (x: PlanStats | null) => x != null && x.mean_return != null && c.mean_return != null && x.mean_return < c.mean_return;
  const warnings = [
    !s ? SAFE_NONE : p.safe_beats_current ? null : SAFE_NOT_BETTER,
    below(s) ? LESS_THAN_CURRENT("safe plan") : null,
    below(r) ? LESS_THAN_CURRENT("risk plan") : null,
    r && r.mean_return != null && r.mean_return < 0 ? RISK_LOSES : null,
  ].filter((x): x is string => x !== null);
  const segmentRows: SegmentRow[] = p.segments.filter((g) => !g.small_sample).map((g) => ({
    id: `${g.feature}:${g.bucket}`, feature: FEATURE_NAMES[g.feature] ?? g.feature,
    group: GROUP_NAMES[g.bucket] ?? g.bucket, trades: String(g.n), safe: pct(g.safe_success), current: pct(g.current_success),
  }));
  return {
    title: SELL_PLANS_TITLE,
    verdict: verdictText(options),
    asTraded: `Made money as traded: ${pct(p.as_traded.success_rate)} of ${p.as_traded.n} past trades (after charges)`,
    coverage: coverageText(p),
    columns: [...COLUMNS],
    rows,
    safeNotes: planNotes(s),
    riskNotes: planNotes(r),
    warnings,
    waitTime: waitText(p.wait_time),
    validation: p.validation,
    shortHistory: p.short_history ? "Short history: about 1 year of trades" : null,
    notes: p.strategy === "momentum_edge" ? [...NOTES, MOMENTUM_STOP_NOTE] : NOTES,
    segmentsHeading: SEGMENTS_HEADING,
    segmentColumns: [...SEGMENT_COLUMNS],
    segmentRows,
    segmentsEmpty: segmentRows.length ? null : NO_SEGMENTS,
  };
}
