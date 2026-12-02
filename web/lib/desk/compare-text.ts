/**
 * Pure (client-safe) types and wording for Compare past results. Every number was computed in
 * Python (precompute_ui_compare.py) and saved in ui_compare.json. No node:fs here.
 */
import { formatSigned, pyFixed, type Tone } from "@/lib/desk/format";
import type { ChartTrace } from "@/lib/desk/monthly-text";

type Num = number | null;

export interface YearResult { ret: number; worst_fall: number; partial: boolean; flat: boolean }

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

export function beatText(b: { years: number; of: number }): string {
  return b.of === 0 ? "No full year to compare yet" : `Beat Nifty in ${b.years} of ${b.of} full years`;
}
