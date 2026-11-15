/**
 * Pure (client-safe) types and display text for the sell-plan research saved by
 * research_sell_rules.py (sell_rules_research.json). Python computes every number;
 * this file only formats them. No node:fs here.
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
  median_days_to_recover: number | null;
  never_recovered_pct: number | null;
  median_dip_pct: number | null;
}

export interface SellPlans {
  trades: number;
  scored: number;
  skipped: Record<string, number>;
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

export type SellPlanStrategy = "momentum_edge" | "monthly_rotation" | "ipo_edge";

export const SELL_PLANS_TITLE = "Sell plans from past trades";
export const SELL_PLANS_EMPTY = "Sell-plan research not run yet. It runs with Update data.";
export const SEGMENTS_HEADING = "Works best on (safe plan, past trades)";
export const SEGMENT_COLUMNS = ["Buy-day feature", "Group", "Trades", "Safe plan success", "Current rule success"] as const;
const COLUMNS = ["", "Current rule", "Safe plan (stop at most 8%)", "Risk plan"] as const;
const CURRENT_RULE_TEXT = "As traded (strategy's own exits)";
const NOTES = [
  "Tested out-of-sample: each plan was chosen on earlier trades and scored on later trades it had not seen. " +
    "After charges and 0.1% slippage per side, for a ₹1,00,000 position.",
  "A stock can open below the stop, so the worst loss can be larger than the stop.",
  "These stops act like a stop-loss order on the day's low; the strategy's own Momentum stop acts on the close " +
    "and sells at the next open.",
];
const UNSTABLE = "The best rule changed from period to period; treat this plan as rough.";
const SAFE_NOT_BETTER = "No sell rule with an 8% stop beat the current rule on past trades.";
const SAFE_NONE = "Not enough past trades to choose a safe plan.";
const RISK_LOSES = "No sell rule made money on average on the later trades for this strategy.";
const NO_SEGMENTS = "No group has 15 or more trades yet.";
const FEATURE_NAMES: Record<string, string> = {
  volatility_20d: "Volatility (20 days)", volume_surge: "Volume surge", ema_distance_pct: "Distance above 220-day EMA",
  price: "Price", entry_type: "Entry type", setup_type: "Setup type",
};
const GROUP_NAMES: Record<string, string> = {
  low: "Low", middle: "Middle", high: "High", ATH: "All-time high", "52W_HIGH_FALLBACK": "52-week high",
  STANDARD: "Standard", "EARLY BOOM": "Early boom", "U-TURN": "U-turn", FLAG: "Flag",
};

const pct = (v: number | null | undefined): string => orDash(v, (x) => `${pyFixed(x * 100, 0)}%`);
const ret = (v: number | null | undefined): string => orDash(v, (x) => `${formatSigned(x, 1)}%`);

export interface PlanRow { key: string; label: string; current: string; safe: string; risk: string }
export interface SegmentRow { id: string; feature: string; group: string; trades: string; safe: string; current: string }

function planNotes(p: SellPlan | null): string[] {
  if (!p) return [];
  const { chosen, periods } = p.times_chosen;
  const notes = periods > 0 ? [`Chosen in ${chosen} of ${periods} test periods`] : [];
  if (p.low_confidence) notes.push(`Low confidence: ${p.n} trades`);
  if (periods > 0 && chosen / periods < 0.5) notes.push(UNSTABLE);
  return notes;
}

function waitText(w: WaitTime): string | null {
  if (!w.dipped) return null;
  const typical = w.median_days_to_recover != null ? `, typically in ${w.median_days_to_recover} trading days` : "";
  const never = w.never_recovered_pct != null ? `; ${pyFixed(w.never_recovered_pct * 100, 0)}% had not within 250 days` : "";
  const dip = w.median_dip_pct != null ? ` Typical dip: ${pyFixed(w.median_dip_pct, 1)}%.` : "";
  return `If you hold through a dip: ${w.recovered} of ${w.dipped} trades that dipped got back to the buy price${typical}${never}.${dip}`;
}

/** Every display string for the sell-plans section of the Hold and exit card. */
export function sellPlanText(p: SellPlans) {
  const c = p.current_rule, s = p.safe_plan, r = p.risk_plan;
  const row = (key: string, label: string, f: (x: PlanStats) => string): PlanRow => ({
    key, label, current: f(c), safe: s ? f(s) : "—", risk: r ? f(r) : "—",
  });
  const rows: PlanRow[] = [
    { key: "rule", label: "Rule", current: CURRENT_RULE_TEXT, safe: s?.label ?? "—", risk: r?.label ?? "—" },
    row("success", "Success rate", (x) => pct(x.success_rate)),
    row("mean", "Average return", (x) => ret(x.mean_return)),
    row("median", "Median return", (x) => ret(x.median_return)),
    row("worst", "Worst loss", (x) => ret(x.worst_return)),
    row("n", "Trades tested", (x) => String(x.n)),
  ];
  const segmentRows: SegmentRow[] = p.segments.filter((g) => !g.small_sample).map((g) => ({
    id: `${g.feature}:${g.bucket}`, feature: FEATURE_NAMES[g.feature] ?? g.feature,
    group: GROUP_NAMES[g.bucket] ?? g.bucket, trades: String(g.n), safe: pct(g.safe_success), current: pct(g.current_success),
  }));
  return {
    title: SELL_PLANS_TITLE,
    asTraded: `Made money as traded: ${pct(p.as_traded.success_rate)} of ${p.as_traded.n} past trades (after charges)`,
    columns: [...COLUMNS],
    rows,
    notes: NOTES,
    safeNotes: planNotes(s),
    riskNotes: planNotes(r),
    safeMessage: !s ? SAFE_NONE : p.safe_beats_current ? null : SAFE_NOT_BETTER,
    riskMessage: r && r.mean_return != null && r.mean_return < 0 ? RISK_LOSES : null,
    waitTime: waitText(p.wait_time),
    validation: `Validation: ${p.validation}.`,
    shortHistory: p.short_history ? "Short history: 1 year" : null,
    segmentsHeading: SEGMENTS_HEADING,
    segmentColumns: [...SEGMENT_COLUMNS],
    segmentRows,
    segmentsEmpty: segmentRows.length ? null : NO_SEGMENTS,
  };
}
