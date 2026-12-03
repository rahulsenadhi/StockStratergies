/**
 * Pure (client-safe) types and plain-words text for the PEAD page ("After earnings").
 * Every number was computed in Python (precompute_ui_pead.py -> ui_pead.json). No node:fs here.
 */
import { formatRupees, formatSigned, type Tone } from "@/lib/desk/format";

type Num = number | null;

export type PickStatus = "buy_now" | "skipped" | "holding" | "sold" | "no_prices";

export interface PeadPick {
  symbol: string;
  sector: string | null;
  result_date: string;
  min_open: Num;
  eps_actual: Num;
  eps_expected: Num;
  quality: string | null;
  pb: Num;
  pb_sector_median: Num;
  size: string | null;
  status: PickStatus;
  buy_date?: string;
  buy_price?: number;
  last_close?: number;
  last_date?: string;
  change_pct?: number;
  sell_by?: string;
  sell_date?: string;
  sell_price?: number;
}

export interface PeadFunnel {
  since: string;
  results: number;
  big_surprise: number;
  cheaper_than_sector: number;
  quality_not_large: number;
  picked: number;
}

export interface PeadResultRow {
  symbol: string;
  sector: string | null;
  result_date: string | null;
  surprise_rank: Num;
  quality: string | null;
  pb: Num;
  pb_sector_median: Num;
  size: string | null;
  picked: boolean;
}

export interface PeadMarket {
  date: string;
  nifty: number;
  avg200: number;
  up: boolean;
}

/** core/evidence.py output for the live test (from ui_compare.json). */
export interface RecentEvidence {
  n: number;
  win_pct: Num;
  win_lo: Num;
  win_hi: Num;
  mean: Num;
  mean_lo: Num;
  mean_hi: Num;
  verdict: string;
  text: string;
}

export interface LongStats {
  n: number;
  win_pct: Num;
  net: Num;
  over_nifty: Num;
  over_nifty_lo: Num;
  over_nifty_hi: Num;
}

export interface LongEvidence {
  first: string | null;
  last: string | null;
  all?: LongStats;
  early?: LongStats;
  late?: LongStats;
  market_up?: LongStats;
  market_down?: LongStats;
}

export interface UiPead {
  version: number;
  generated_at: string;
  prices_as_of: string | null;
  hold_days: number;
  picks: PeadPick[];
  funnel: PeadFunnel;
  recent_results: PeadResultRow[];
  market: PeadMarket | null;
  evidence: { recent: RecentEvidence | null; long: LongEvidence | null };
}

export const PEAD_TITLE = "After earnings (PEAD)";
export const PEAD_SUB =
  "Buys a company the morning after it reports a much bigger profit than usual, then holds it for about three months.";

export const HOW_IT_WORKS: string[] = [
  "A company reports its quarterly profit.",
  "If the profit is far above its usual level (top 10% of all surprises), the company is cheaper than others in its sector, is a strong business (6+ of 8 company checks) and is not one of the largest companies, it becomes a pick.",
  "Buy at the next market open, but only if the price opens at or above the close before the result (the market agrees the news is good).",
  "Sell after 60 trading days (about 3 months), or the day before its next result, whichever comes first.",
];

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** "2026-11-04" -> "4 Nov 2026"; anything else is returned as given. */
export function dayText(iso: string | null | undefined): string {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso ?? "");
  if (!m) return iso ?? "—";
  return `${Number(m[3])} ${MONTHS[Number(m[2]) - 1]} ${m[1]}`;
}

const rupees = (n: number) => formatRupees(n, 2);
const pct = (n: number, d = 1) => `${formatSigned(n, d)}%`;

export function profitLine(p: Pick<PeadPick, "eps_actual" | "eps_expected">): string {
  if (p.eps_actual == null || p.eps_expected == null) return "Profit far above its usual level";
  return `Profit per share ${rupees(p.eps_actual)} vs about ${rupees(p.eps_expected)} usual`;
}

export function buyRule(p: Pick<PeadPick, "min_open">): string {
  return p.min_open == null ? "Buy at the next open" : `Buy at the next open only if it opens at ${rupees(p.min_open)} or more`;
}

export function statusPill(p: PeadPick): { label: string; tone: Tone } {
  switch (p.status) {
    case "buy_now": return { label: "Buy at next open", tone: "gain" };
    case "holding": return { label: `Held · sell by about ${dayText(p.sell_by)}`, tone: "info" };
    case "sold": return { label: `Sold ${dayText(p.sell_date)}`, tone: "muted" };
    case "skipped": return { label: "Skipped: opened too low", tone: "warn" };
    default: return { label: "Buy day passed", tone: "muted" };
  }
}

export interface PickCells { result: string; bought: string; now: string; change: string; changeTone: Tone }

export function pickCells(p: PeadPick): PickCells {
  const bought = p.buy_date && p.buy_price != null ? `${dayText(p.buy_date)} at ${rupees(p.buy_price)}` : "—";
  const nowPrice = p.status === "sold" ? p.sell_price : p.status === "holding" ? p.last_close : undefined;
  const changeShown = p.status === "sold" || p.status === "holding";
  const change = changeShown && p.change_pct != null ? pct(p.change_pct) : "—";
  const changeTone: Tone = !changeShown || p.change_pct == null ? "muted" : p.change_pct >= 0 ? "gain" : "loss";
  return { result: dayText(p.result_date), bought, now: nowPrice == null ? "—" : rupees(nowPrice), change, changeTone };
}

export const buyNow = (picks: PeadPick[]) => picks.filter((p) => p.status === "buy_now");

export function emptyBuyReason(data: UiPead): string {
  const latest = data.picks[0];
  const last = latest ? ` The latest pick was ${latest.symbol} (result ${dayText(latest.result_date)}).` : "";
  return `No company passed every check since the last market day. New results are checked at every update.${last}`;
}

export interface FunnelStep { label: string; count: number }

export function funnelSteps(f: PeadFunnel): FunnelStep[] {
  return [
    { label: "Results reported", count: f.results },
    { label: "Profit far above usual (top 10%)", count: f.big_surprise },
    { label: "Also cheaper than its sector", count: f.cheaper_than_sector },
    { label: "Also a strong company, not one of the largest", count: f.quality_not_large },
    { label: "Picked", count: f.picked },
  ];
}

export function marketNote(m: PeadMarket | null, long: LongEvidence | null): { tone: Tone; text: string } | null {
  if (!m) return null;
  const down = long?.market_down?.over_nifty;
  const up = long?.market_up?.over_nifty;
  if (m.up) {
    const past = up == null ? "" : ` In 2008–2025, picks made in such markets beat Nifty by ${pct(up)} per trade on average.`;
    return { tone: "gain", text: `Market check: Nifty is above its 200-day average.${past} ${MARKET_CAVEAT}` };
  }
  const past = down == null ? "" : ` In 2008–2025, picks made in such markets did ${pct(down)} against Nifty per trade on average.`;
  return { tone: "warn", text: `Market check: Nifty is below its 200-day average.${past} ${MARKET_CAVEAT}` };
}

/** Checked 2 Dec 2026: the weak-market gap came from 2008 and 2021–2025; 2015–2020 went the other way,
 * and the exact rule's 15 weak-market picks (2021–2026) averaged +13%. So it stays information only. */
const MARKET_CAVEAT =
  "This is not a buy rule: the gap did not hold in every period (in 2015–2020 picks in weak markets did better), and the exact rule's picks in weak markets still made money.";

const range = (lo: Num, hi: Num) => (lo == null || hi == null ? "" : ` (likely ${pct(lo)} to ${pct(hi)})`);

export function recentEvidenceLines(e: RecentEvidence | null): string[] {
  if (!e) return ["Not saved yet. Run Update PEAD data."];
  const lines = [`${e.n} trades with the exact rule.`];
  if (e.win_pct != null) {
    const wr = e.win_lo != null && e.win_hi != null ? ` (likely ${Math.round(e.win_lo)}–${Math.round(e.win_hi)}%)` : "";
    lines.push(`${Math.round(e.win_pct)}% made money${wr}.`);
  }
  if (e.mean != null) lines.push(`Average ${pct(e.mean)} per trade${range(e.mean_lo, e.mean_hi)}.`);
  lines.push(e.text);
  return lines;
}

export function longEvidenceLines(l: LongEvidence | null): string[] {
  if (!l?.all) return ["The 17-year test has not been run on this computer."];
  const a = l.all;
  const lines = [
    `${a.n.toLocaleString("en-IN")} trades on every NSE company, including ones that no longer trade.`,
    `Beat Nifty by ${pct(a.over_nifty ?? 0)} per trade on average${range(a.over_nifty_lo, a.over_nifty_hi)}; ${Math.round(a.win_pct ?? 0)}% made money.`,
  ];
  if (l.early && l.late) {
    lines.push(`Before 2021: ${pct(l.early.over_nifty ?? 0)} vs Nifty${range(l.early.over_nifty_lo, l.early.over_nifty_hi)}. From 2021: ${pct(l.late.over_nifty ?? 0)}.`);
  }
  if (l.market_up && l.market_down) {
    lines.push(`Nifty above its 200-day average: ${pct(l.market_up.over_nifty ?? 0)}; below it: ${pct(l.market_down.over_nifty ?? 0)}.`);
  }
  return lines;
}

export const EVIDENCE_TAKEAWAY =
  "The idea is real but smaller and less steady than the recent results suggest: expect a few percent better than Nifty per trade, not the recent average.";
export const LONG_TEST_NOTE =
  "The 17-year test measures the surprise by the price jump on the result day (old profit data is not available), and does not apply the quality, value or size checks.";

const QUALITY: Record<string, string> = { high: "Strong", middle: "Average", low: "Weak" };
export const qualityLabel = (q: string | null) => (q ? QUALITY[q] ?? "Not known" : "Not known");

export function valueLabel(pb: Num, median: Num): string {
  if (pb == null || median == null) return "Not known";
  return pb <= median ? "Cheaper than sector" : "Dearer than sector";
}

const SIZE: Record<string, string> = { large: "Large", mid: "Mid", small: "Small" };
export const sizeLabel = (s: string | null) => (s ? SIZE[s] ?? "Not known" : "Not known");

export function surpriseLabel(rank: Num): string {
  if (rank == null) return "Not known";
  return rank >= 10 ? "Top 10%" : `${Math.round(rank)} of 10`;
}

export const RESULT_VIEWS = ["Picked", "Big surprise", "All"] as const;
export type ResultView = (typeof RESULT_VIEWS)[number];

export function filterResults(rows: PeadResultRow[], view: ResultView): PeadResultRow[] {
  if (view === "Picked") return rows.filter((r) => r.picked);
  if (view === "Big surprise") return rows.filter((r) => (r.surprise_rank ?? 0) >= 10);
  return rows;
}
