"use client";

import { DeskTable, NameCell } from "@/components/desk/desk-table";
import { ChangePill, SectionHead } from "@/components/desk/primitives";
import { HELD_CARD_TITLE, HELD_RANK_LABEL, heldSub, type RankRow } from "@/lib/desk/monthly-text";
import type { DeskColumn } from "@/lib/desk/table";

interface HeldRow {
  symbol: string;
  rank: RankRow | undefined;
}

const COLUMNS: DeskColumn<HeldRow>[] = [
  { key: "company", label: "Company", kind: "name", priority: 1,
    render: (r) => <NameCell title={r.rank?.company ?? r.symbol} sub={r.rank ? `${r.symbol} · NSE` : "Not in today's ranking"} /> },
  { key: "rank", label: HELD_RANK_LABEL, kind: "num", priority: 1, render: (r) => (r.rank ? `#${r.rank.rank}` : "—") },
  { key: "move", label: "Month move", kind: "num", priority: 1,
    render: (r) => (r.rank ? <ChangePill value={r.rank.month_ret} /> : "—") },
];

interface HeldCardProps {
  ranking: RankRow[];
  held: { date: string; symbols: string[] } | null | undefined;
  nextRotation: string | undefined;
}

/** The latest month-end pick: what the model holds now, fixed until the next rotation. */
export function HeldCard({ ranking, held, nextRotation }: HeldCardProps) {
  if (!held || held.symbols.length === 0) return null;
  const rows = held.symbols.map((symbol) => ({ symbol, rank: ranking.find((r) => r.symbol === symbol) }));
  return (
    <section className="desk-stack" style={{ gap: 6 }} aria-label={HELD_CARD_TITLE}>
      <SectionHead title={HELD_CARD_TITLE} />
      <p className="rd-note" style={{ margin: 0 }}>{heldSub(held.date, nextRotation)}</p>
      <DeskTable rows={rows} columns={COLUMNS} getRowId={(r) => r.symbol} caption={HELD_CARD_TITLE} />
    </section>
  );
}
