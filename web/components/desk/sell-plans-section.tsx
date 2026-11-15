"use client";

import { DeskTable } from "@/components/desk/desk-table";
import {
  SELL_PLANS_EMPTY, SELL_PLANS_TITLE, sellPlanText, type PlanRow, type SegmentRow, type SellPlans,
} from "@/lib/desk/sell-plans-text";
import type { DeskColumn } from "@/lib/desk/table";

function planColumns(labels: string[]): DeskColumn<PlanRow>[] {
  const [, current, safe, risk] = labels;
  return [
    { key: "label", label: "", kind: "text", priority: 1, render: (r) => r.label },
    { key: "current", label: current, kind: "text", priority: 1, render: (r) => r.current },
    { key: "safe", label: safe, kind: "text", priority: 1, render: (r) => r.safe },
    { key: "risk", label: risk, kind: "text", priority: 1, render: (r) => r.risk },
  ];
}

function segmentColumns(labels: string[]): DeskColumn<SegmentRow>[] {
  const [feature, group, trades, safe, current] = labels;
  return [
    { key: "feature", label: feature, kind: "text", priority: 1, render: (r) => r.feature },
    { key: "group", label: group, kind: "text", priority: 1, render: (r) => r.group },
    { key: "trades", label: trades, kind: "num", priority: 2, render: (r) => r.trades },
    { key: "safe", label: safe, kind: "num", priority: 1, render: (r) => r.safe },
    { key: "current", label: current, kind: "num", priority: 1, render: (r) => r.current },
  ];
}

const note = (text: string, key?: string) => <p key={key} className="rd-note" style={{ margin: 0 }}>{text}</p>;

/** Sell plans from past trades: decision line first, then current rule vs safe vs risk plan. */
export function SellPlansSection({ plans }: { plans: SellPlans | null }) {
  if (!plans) {
    return (
      <div className="desk-stack" style={{ gap: 4 }}>
        <div className="rd-stat-label">{SELL_PLANS_TITLE}</div>
        {note(SELL_PLANS_EMPTY)}
      </div>
    );
  }
  const t = sellPlanText(plans);
  return (
    <div className="desk-stack sp-section" style={{ gap: 6 }}>
      <div className="rd-stat-label">{t.title}</div>
      {t.verdict ? <p style={{ margin: 0, fontWeight: 600 }}>{t.verdict}</p> : null}
      {note(`${t.asTraded}. ${t.coverage}`)}
      <DeskTable rows={t.rows} columns={planColumns(t.columns)} getRowId={(r) => r.key} caption={t.title} />
      {t.warnings.map((w) => <p key={w} className="rd-note" style={{ margin: 0, color: "var(--rd-loss)" }}>{w}</p>)}
      {t.safeNotes.length ? note(`Safe plan: ${t.safeNotes.join(". ")}.`) : null}
      {t.riskNotes.length ? note(`Risk plan: ${t.riskNotes.join(". ")}.`) : null}
      {t.shortHistory ? note(t.shortHistory) : null}
      {t.waitTime ? note(t.waitTime) : null}
      <details className="desk-disclosure">
        <summary>{t.segmentsHeading}</summary>
        <div>
          {t.segmentRows.length ? (
            <DeskTable rows={t.segmentRows} columns={segmentColumns(t.segmentColumns)} getRowId={(r) => r.id}
              caption={t.segmentsHeading} />
          ) : note(t.segmentsEmpty ?? "")}
        </div>
      </details>
      {note(t.validation)}
      {t.notes.map((x) => note(x, x))}
    </div>
  );
}
