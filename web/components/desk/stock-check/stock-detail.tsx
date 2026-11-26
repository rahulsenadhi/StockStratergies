import { Checklist, SectionHead, StatBar } from "@/components/desk/primitives";
import { formatRupees } from "@/lib/desk/format";
import {
  bandTone, EVIDENCE_TEXT, GROUP_LABELS, OUTCOME_PILL, SCORE_GROUPS, STOCK_CHECK_TEXT, type Group, type StockRow,
} from "@/lib/desk/stock-check-text";

const GROUP_ORDER: readonly Group[] = ["strength", "ownership", "value", "trend"];

/** One company's checklist, grouped like Trendlyne, with the evidence behind each check. */
export function StockDetail({ row, notAvailable }: { row: StockRow; notAvailable: string[] }) {
  return (
    <section id="detail" className="desk-card desk-stack" aria-label={`${row.name} checklist`}>
      <SectionHead title={row.name}
        meta={[row.symbol, row.industry, `close ${formatRupees(row.close, 2)}`].filter(Boolean).join(" · ")} />
      <div className="desk-row">
        {SCORE_GROUPS.map((g) => (
          <StatBar key={g} label={GROUP_LABELS[g]} tone={bandTone(row.bands[g])}
            value={row.scores[g] === null ? "Unknown" : `${row.scores[g]} / 100`} />
        ))}
      </div>
      <p className="rd-note">{STOCK_CHECK_TEXT.scoreHelp}</p>
      {GROUP_ORDER.map((g) => {
        const checks = row.checks.filter((c) => c.group === g);
        if (checks.length === 0) return null;
        return (
          <div key={g} className="desk-stack" style={{ gap: 6 }}>
            <h3 className="rd-stat-label">{GROUP_LABELS[g]}</h3>
            <Checklist checks={checks.map((c) => ({
              title: c.label, label: OUTCOME_PILL[c.outcome].label, tone: OUTCOME_PILL[c.outcome].tone,
              note: [c.value, EVIDENCE_TEXT[c.evidence]].filter(Boolean).join(" · "),
            }))} />
          </div>
        );
      })}
      {notAvailable.length ? (
        <p className="rd-note">{STOCK_CHECK_TEXT.notAvailableTitle}: {notAvailable.join(", ")}.</p>
      ) : null}
    </section>
  );
}
