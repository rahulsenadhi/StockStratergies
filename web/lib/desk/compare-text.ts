/**
 * Pure (client-safe) types and wording for Compare past results. Every number was computed in
 * Python (precompute_ui_compare.py) and saved in ui_compare.json. No node:fs here.
 */
import { formatSigned, pyFixed, type Tone } from "@/lib/desk/format";
import type { ChartTrace } from "@/lib/desk/monthly-text";

type Num = number | null;

export interface YearResult { ret: number; worst_fall: number; partial: boolean; flat: boolean }

/** core/evidence.py: ranges and a plain verdict for a strategy's past trades (or months). */
export interface Evidence {
  n: number; unit: string;
  win_pct: Num; win_lo: Num; win_hi: Num;
  mean: Num; mean_lo: Num; mean_hi: Num;
  verdict: "too_few" | "loses" | "unproven" | "some" | "strong" | string;
  text: string;
}

export interface CompareStrategy {
  id: string;
  name: string;
  start: string | null;
  end: string | null;
  cagr: Num;
  max_dd: Num;
  error: string | null;
  years: Record<string, YearResult>;
  beat_nifty: { years: number; of: number };
  /** Absent in files saved before 2026-12-02. */
  evidence?: Evidence | null;
  /** Research that limits how far the saved results can be trusted (e.g. Monthly hindsight). */
  warning?: string | null;
}

export interface UiCompare {
  version: number;
  generated_at: string;
  years: number[];
  strategies: CompareStrategy[];
  nifty: { years: Record<string, YearResult>; error: string | null };
  chart: ChartTrace[];
}

export const COMPARE_TITLE = "Compare past results";
export const COMPARE_SUB =
  "Compare saved historical simulations year by year. Different dates, data coverage and assumptions can affect the comparison.";
export const HOW_TO_READ =
  "Each cell is that calendar year's return of the strategy's simulated account, with its worst fall from a high in that year. " +
  "* = the strategy covered only part of that year. “No trades” = the account did not move that year. " +
  "Historical results do not establish future profitability.";
export const EVIDENCE_NOTE =
  "How sure: “likely” ranges are 95% ranges from the number of past trades. Trade returns are before charges. " +
  "The entry rules were tuned on these same years, so real results are likely to be somewhat lower.";
export const CHART_TITLE = "Growth since each strategy's own start";
export const CHART_NOTE = "Each line starts at 0% on its own first day, so lines cover different periods.";

/** One year of one strategy: return (with * for a part year), its worst fall, and a tone. */
export function yearCell(y: YearResult | undefined): { text: string; sub: string; tone: Tone } {
  if (!y) return { text: "—", sub: "", tone: "muted" };
  if (y.flat) return { text: "No trades", sub: "", tone: "muted" };
  return {
    text: `${formatSigned(y.ret, 1)}%${y.partial ? "*" : ""}`,
    sub: `worst fall ${pyFixed(y.worst_fall, 1)}%`,
    tone: y.ret >= 0 ? "gain" : "loss",
  };
}

const VERDICT_TONE: Record<string, Tone> = { strong: "gain", some: "info", unproven: "warn", loses: "loss", too_few: "muted" };
const pct0 = (v: Num) => (v == null ? "—" : `${pyFixed(v, 0)}%`);
const sgn1 = (v: Num) => (v == null ? "—" : `${formatSigned(v, 1)}%`);

/** Verdict, win rate and average, each with its likely range, in plain words. */
export function evidenceLines(e: Evidence): { verdict: string; tone: Tone; win: string; avg: string } {
  const months = e.unit === "months";
  return {
    verdict: e.text,
    tone: VERDICT_TONE[e.verdict] ?? "muted",
    win: `${months ? "Up in" : "Won"} ${pct0(e.win_pct)} of ${e.n} ${e.unit} · likely ${pct0(e.win_lo)}–${pct0(e.win_hi)}`,
    avg: `Average ${sgn1(e.mean)} ${months ? "a month" : "per trade"} · likely ${sgn1(e.mean_lo)} to ${sgn1(e.mean_hi)}`,
  };
}

export const WARNING_LEAD = "Read before investing:";

/** The research warning saved for one strategy, or null. */
export function strategyWarning(doc: UiCompare | null, id: string): string | null {
  return doc?.strategies.find((s) => s.id === id)?.warning ?? null;
}

export function beatText(b: { years: number; of: number }): string {
  return b.of === 0 ? "No full year to compare yet" : `Beat Nifty in ${b.years} of ${b.of} full years`;
}
