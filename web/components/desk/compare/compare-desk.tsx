"use client";

import { DeskTable } from "@/components/desk/desk-table";
import { EquityChart } from "@/components/desk/monthly/equity-chart";
import { EmptyState, SectionHead, StatBar, StatusPill } from "@/components/desk/primitives";
import { formatSigned, orDash, pyFixed } from "@/lib/desk/format";
import {
  CHART_NOTE, CHART_TITLE, EVIDENCE_NOTE, HOW_TO_READ, WARNING_LEAD, beatText, evidenceLines, yearCell, type Evidence, type UiCompare, type YearResult,
} from "@/lib/desk/compare-text";
import type { DeskColumn } from "@/lib/desk/table";

interface YearRow { year: number; cells: Record<string, YearResult | undefined> }

const NIFTY = "__nifty";

function Cell({ y }: { y: YearResult | undefined }) {
  const c = yearCell(y);
  return (
    <span style={{ display: "inline-flex", flexDirection: "column", alignItems: "flex-end" }}>
      <StatusPill label={c.text} tone={c.tone} />
      {c.sub ? <span className="rd-note" style={{ fontSize: 11 }}>{c.sub}</span> : null}
    </span>
  );
}

/** A research finding that limits trust in a strategy's saved results. */
export function ResearchWarning({ text }: { text: string }) {
  return (
    <div className="explain-box" role="note" style={{ borderLeftColor: "var(--warning)", margin: 0 }}>
      <b>{WARNING_LEAD}</b> {text}
    </div>
  );
}

function EvidenceBlock({ e }: { e: Evidence }) {
  const t = evidenceLines(e);
  return (
    <div className="desk-stack" style={{ gap: 4, marginTop: 8 }}>
      <StatusPill label={t.verdict} tone={t.tone} />
      <span className="rd-note">{t.win}</span>
      <span className="rd-note">{t.avg}</span>
    </div>
  );
}

/** Year-by-year table of every strategy next to Nifty, a summary per strategy and the growth chart. */
export function CompareDesk({ data }: { data: UiCompare }) {
  const rows: YearRow[] = [...data.years].reverse().map((year) => ({
    year,
    cells: {
      ...Object.fromEntries(data.strategies.map((s) => [s.id, s.years[String(year)]])),
      [NIFTY]: data.nifty.years[String(year)],
    },
  }));
  const columns: DeskColumn<YearRow>[] = [
    { key: "year", label: "Year", kind: "text", priority: 1, sortValue: (r) => r.year, render: (r) => String(r.year) },
    ...data.strategies.map((s): DeskColumn<YearRow> => ({
      key: s.id, label: s.name, kind: "num", priority: 1,
      sortValue: (r) => r.cells[s.id]?.ret ?? null, render: (r) => <Cell y={r.cells[s.id]} />,
    })),
    { key: NIFTY, label: "Nifty 50", kind: "num", priority: 1, sortValue: (r) => r.cells[NIFTY]?.ret ?? null,
      render: (r) => <Cell y={r.cells[NIFTY]} /> },
  ];
  return (
    <div className="desk-stack" style={{ gap: 24 }}>
      <p className="rd-note" style={{ margin: 0 }}>{HOW_TO_READ}</p>
      <p className="rd-note" style={{ margin: 0 }}>{EVIDENCE_NOTE}</p>
      <section aria-label="Strategy summaries"
        style={{ display: "grid", gap: 12, gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))" }}>
        {data.strategies.map((s) => (
          <div key={s.id} className="desk-card">
            <div className="rd-stat-label">{s.name}</div>
            {s.error ? <EmptyState title="Saved results could not be read" reason={s.error} /> : (
              <>
                <StatBar label="Avg yearly return" value={orDash(s.cagr, (n) => `${formatSigned(n, 1)}%`)}
                  tone={s.cagr == null ? "muted" : s.cagr >= 0 ? "gain" : "loss"} />
                <StatBar label="Worst fall from a peak" value={orDash(s.max_dd, (n) => `${pyFixed(n, 1)}%`)} tone="loss" />
                <StatBar label="Test period" value={`${s.start ?? "—"} → ${s.end ?? "—"}`} />
                <p className="rd-note" style={{ margin: "6px 0 0" }}>{beatText(s.beat_nifty)}</p>
                {s.evidence ? <EvidenceBlock e={s.evidence} /> : null}
                {s.warning ? <div style={{ marginTop: 8 }}><ResearchWarning text={s.warning} /></div> : null}
              </>
            )}
          </div>
        ))}
      </section>
      <section className="desk-stack" style={{ gap: 8 }} aria-label="Year by year">
        <SectionHead title="Year by year" meta="Newest year first · * part year" />
        <DeskTable rows={rows} columns={columns} getRowId={(r) => String(r.year)} caption="Calendar-year returns of each strategy and Nifty 50"
          empty="No saved results yet" />
        {data.nifty.error ? <p className="rd-note" style={{ margin: 0 }}>Nifty 50 prices could not be read.</p> : null}
      </section>
      <section className="desk-card desk-stack" style={{ gap: 6 }} aria-label={CHART_TITLE}>
        <div className="rd-stat-label" style={{ margin: 0 }}>{CHART_TITLE}</div>
        {data.chart.length > 0 ? <EquityChart traces={data.chart} /> : <EmptyState title="No growth chart saved" />}
        <p className="rd-note" style={{ margin: 0 }}>{CHART_NOTE}</p>
      </section>
    </div>
  );
}
