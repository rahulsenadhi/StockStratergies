/** Stock check page: saved-file types, plain-words labels and row filtering (no I/O here). */
import type { Tone } from "@/lib/desk/format";

export type Outcome = "pass" | "fail" | "unknown";
export type Evidence = "helped" | "did_not_help" | "not_proven" | "not_researched";
export type Group = "strength" | "ownership" | "value" | "trend";
export type ScoreGroup = "strength" | "value" | "trend";
export type Band = "low" | "middle" | "high" | null;
export type View = "candidates" | "holdings" | "all";

export interface StockCheckItem {
  key: string;
  group: Group;
  label: string;
  outcome: Outcome;
  value: string | null;
  weight: number;
  evidence: Evidence;
}

export interface StockRow {
  symbol: string;
  name: string;
  industry: string | null;
  tags: string[];
  close: number | null;
  price_date?: string | null;
  prices_stale?: boolean | null;
  note?: string | null;
  scores: Record<ScoreGroup, number | null>;
  bands: Record<ScoreGroup, Band>;
  pass_pct: number | null;
  passed: number;
  failed: number;
  checks: StockCheckItem[];
}

export interface StockCheckDoc {
  version: 1;
  generated_at?: string;
  snapshot_id?: string;
  prices_as_of?: string | null;
  research_generated_at?: string | null;
  not_available: string[];
  rows: StockRow[];
}

export const VIEWS: readonly View[] = ["candidates", "holdings", "all"];
export const ROW_LIMIT = 200;

export const STOCK_CHECK_TEXT = {
  title: "Stock check",
  sub: "A second opinion before you buy: company strength, price value and price trend for today's candidates.",
  notReady: "Stock check is not ready yet",
  notReadyReason: "Run precompute_stock_check.py after a company-history snapshot exists.",
  viewLabels: { candidates: "Today's candidates", holdings: "My holdings", all: "All companies" } as Record<View, string>,
  searchLabel: "Search by symbol or name",
  noRows: "No companies match.",
  scoreHelp: "Scores count checks the research found helpful twice and leave out checks it found useless. Unknown checks are not counted.",
  notAvailableTitle: "Not available from our data",
};

export const GROUP_LABELS: Record<Group, string> = {
  strength: "Company strength", ownership: "Ownership", value: "Price value", trend: "Price trend",
};

export const SCORE_GROUPS: readonly ScoreGroup[] = ["strength", "value", "trend"];

export const OUTCOME_PILL: Record<Outcome, { label: string; tone: Tone }> = {
  pass: { label: "Yes", tone: "gain" }, fail: { label: "No", tone: "loss" }, unknown: { label: "Unknown", tone: "muted" },
};

export const EVIDENCE_TEXT: Record<Evidence, string> = {
  helped: "Helped in past signals", did_not_help: "Did not help in past signals (not counted)",
  not_proven: "Not proven by past signals", not_researched: "Not researched",
};

/** Short warning under a company's name: no data at all, or prices that stopped updating. */
export function rowWarning(row: StockRow): string | null {
  if (row.note) return row.note;
  return row.prices_stale && row.price_date ? `Prices stopped updating on ${row.price_date}` : null;
}

export function bandTone(band: Band): Tone {
  return band === "high" ? "gain" : band === "low" ? "loss" : band === "middle" ? "warn" : "muted";
}

export function parseView(value: string | undefined): View {
  return VIEWS.includes(value as View) ? (value as View) : "candidates";
}

/** Plain-text, case-insensitive search over symbol and name; a search looks at every company. */
export function filterRows(rows: readonly StockRow[], opts: { q: string; view: View }, limit = ROW_LIMIT): StockRow[] {
  const q = opts.q.trim().toLowerCase();
  const picked = q
    ? rows.filter((r) => r.symbol.toLowerCase().includes(q) || r.name.toLowerCase().includes(q))
    : rows.filter((r) => opts.view === "all"
      || (opts.view === "holdings" ? r.tags.includes("Holding") : r.tags.length > 0));
  return picked.slice(0, limit);
}
