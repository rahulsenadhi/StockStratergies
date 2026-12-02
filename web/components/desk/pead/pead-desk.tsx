"use client";

import { useMemo, useState } from "react";
import { BuyCard, type BuyItem } from "@/components/desk/buy-card";
import { DeskTable, NameCell } from "@/components/desk/desk-table";
import { SectionHead, StatusPill } from "@/components/desk/primitives";
import { Segmented } from "@/components/desk/segmented";
import { SellPlansSection } from "@/components/desk/sell-plans-section";
import {
  EVIDENCE_TAKEAWAY, HOW_IT_WORKS, LONG_TEST_NOTE, RESULT_VIEWS, buyNow, buyRule, dayText, emptyBuyReason, filterResults,
  funnelSteps, longEvidenceLines, marketNote, pickCells, profitLine, qualityLabel, recentEvidenceLines, sizeLabel,
  statusPill, surpriseLabel, valueLabel, type PeadPick, type PeadResultRow, type ResultView, type UiPead,
} from "@/lib/desk/pead-text";
import type { SellPlans } from "@/lib/desk/sell-plans-text";
import type { DeskColumn } from "@/lib/desk/table";

const PICK_COLUMNS: DeskColumn<PeadPick>[] = [
  { key: "company", label: "Company", kind: "name", priority: 1, sortValue: (r) => r.symbol,
    render: (r) => <NameCell title={r.symbol} sub={r.sector ?? "NSE"} /> },
  { key: "result", label: "Result", kind: "text", priority: 1, sortValue: (r) => r.result_date, render: (r) => pickCells(r).result },
  { key: "bought", label: "Bought (rule)", kind: "text", priority: 2, sortValue: (r) => r.buy_date ?? "", render: (r) => pickCells(r).bought },
  { key: "now", label: "Now / sold at", kind: "num", priority: 2, render: (r) => pickCells(r).now },
  { key: "change", label: "Change", kind: "pill", priority: 1, sortValue: (r) => r.change_pct ?? null,
    render: (r) => <StatusPill label={pickCells(r).change} tone={pickCells(r).changeTone} /> },
  { key: "status", label: "What the rule did", kind: "pill", priority: 1, sortValue: (r) => r.status,
    render: (r) => <StatusPill label={statusPill(r).label} tone={statusPill(r).tone} /> },
];

const RESULT_COLUMNS: DeskColumn<PeadResultRow>[] = [
  { key: "company", label: "Company", kind: "name", priority: 1, sortValue: (r) => r.symbol,
    render: (r) => <NameCell title={r.symbol} sub={r.sector ?? "NSE"} /> },
  { key: "day", label: "Result", kind: "text", priority: 1, sortValue: (r) => r.result_date, render: (r) => dayText(r.result_date) },
  { key: "surprise", label: "Profit surprise", kind: "text", priority: 1, sortValue: (r) => r.surprise_rank,
    render: (r) => surpriseLabel(r.surprise_rank) },
  { key: "value", label: "Price vs sector", kind: "text", priority: 2, render: (r) => valueLabel(r.pb, r.pb_sector_median) },
  { key: "quality", label: "Business", kind: "text", priority: 2, sortValue: (r) => r.quality, render: (r) => qualityLabel(r.quality) },
  { key: "size", label: "Size", kind: "text", priority: 3, sortValue: (r) => r.size, render: (r) => sizeLabel(r.size) },
  { key: "picked", label: "Picked", kind: "pill", priority: 1, sortValue: (r) => (r.picked ? 1 : 0),
    render: (r) => <StatusPill label={r.picked ? "Picked" : "No"} tone={r.picked ? "gain" : "muted"} /> },
];

function toBuyItems(data: UiPead): BuyItem[] {
  return buyNow(data.picks).map((p) => ({
    id: p.symbol, title: p.symbol, sub: `Result ${dayText(p.result_date)} · ${profitLine(p)}`,
    action: buyRule(p), actionSub: `Sell after ${data.hold_days} trading days or the day before its next result`,
  }));
}

function Funnel({ data }: { data: UiPead }) {
  const steps = funnelSteps(data.funnel);
  const top = Math.max(steps[0]?.count ?? 0, 1);
  return (
    <section className="desk-card desk-stack" style={{ gap: 10 }} aria-label="Why so few picks">
      <SectionHead title="Why so few picks?" meta={`Results since ${dayText(data.funnel.since)}`} />
      <ol className="pead-funnel">
        {steps.map((s) => (
          <li key={s.label}>
            <span className="pead-funnel__bar">
              <span className="pead-funnel__fill" style={{ width: `${Math.max((s.count / top) * 100, 2)}%` }} />
              <span className="pead-funnel__label">{s.label}</span>
            </span>
            <span className="pead-funnel__count">{s.count}</span>
          </li>
        ))}
      </ol>
      <p className="rd-note" style={{ margin: 0 }}>
        Each line keeps only the companies that also pass that check. A picked company is then bought only if the next open is high enough.
      </p>
    </section>
  );
}

function Evidence({ data }: { data: UiPead }) {
  const long = data.evidence.long;
  // NSE's old results list ends in early 2025 (a few late filings after), so the span is named, not computed.
  const span = "2008–2025";
  return (
    <section className="desk-card desk-stack" style={{ gap: 10 }} aria-label="Does it work">
      <SectionHead title="Does it work?" />
      <div className="pead-evidence">
        <div>
          <b>Recent test (exact rule)</b>
          <ul>{recentEvidenceLines(data.evidence.recent).map((l) => <li key={l}>{l}</li>)}</ul>
        </div>
        <div>
          <b>{`Long test, ${span} (the idea, all NSE companies)`}</b>
          <ul>{longEvidenceLines(long).map((l) => <li key={l}>{l}</li>)}</ul>
        </div>
      </div>
      <p className="buy-card__note buy-card__note--info" style={{ margin: 0 }}>{EVIDENCE_TAKEAWAY}</p>
      <p className="rd-note" style={{ margin: 0 }}>{LONG_TEST_NOTE}</p>
    </section>
  );
}

function RecentResults({ rows }: { rows: PeadResultRow[] }) {
  const [view, setView] = useState<ResultView>("Picked");
  const shown = useMemo(() => filterResults(rows, view), [rows, view]);
  return (
    <section className="desk-stack" style={{ gap: 8 }} aria-label="Recent results">
      <SectionHead title="Recent results checked" meta={`${rows.length} results in the last 90 days`}
        right={<Segmented options={RESULT_VIEWS} value={view} onChange={setView} ariaLabel="Which results" />} />
      <DeskTable rows={shown} columns={RESULT_COLUMNS} getRowId={(r) => `${r.symbol}-${r.result_date}`}
        caption="Quarterly results and the buy rule's checks" empty="No results in this view" />
    </section>
  );
}

/** PEAD page, action first: what to buy, recent picks, why so few, does it work, every recent result, how it works. */
export function PeadDesk({ data, sellPlans = null }: { data: UiPead; sellPlans?: SellPlans | null }) {
  const picks = useMemo(() => data.picks.filter((p) => p.status !== "buy_now"), [data.picks]);
  return (
    <div className="desk-stack" style={{ gap: 24 }}>
      <BuyCard title="What to buy at the next market open" items={toBuyItems(data)}
        meta={data.prices_as_of ? `Prices up to ${dayText(data.prices_as_of)}` : undefined}
        empty={{ title: "Nothing to buy today", reason: emptyBuyReason(data) }}
        note={marketNote(data.market, data.evidence.long)} />
      <section className="desk-stack" style={{ gap: 8 }} aria-label="Recent picks">
        <SectionHead title="Recent picks (last 90 days)" meta="What the rule did with each pick" />
        <DeskTable rows={picks} columns={PICK_COLUMNS} getRowId={(r) => `${r.symbol}-${r.result_date}`}
          caption="Recent PEAD picks and how they did" empty="No picks in the last 90 days" />
        <p className="rd-note" style={{ margin: 0 }}>
          The rule buys only at the open right after the result. Buying later was not tested.
        </p>
      </section>
      <Funnel data={data} />
      <Evidence data={data} />
      <RecentResults rows={data.recent_results} />
      <section className="desk-card" style={{ padding: "12px 14px" }} aria-label="PEAD sell plans">
        <SellPlansSection plans={sellPlans} />
      </section>
      <section className="desk-card desk-stack" style={{ gap: 8 }} aria-label="How it works">
        <SectionHead title="How it works" />
        <ol className="pead-steps">{HOW_IT_WORKS.map((s) => <li key={s}>{s}</li>)}</ol>
      </section>
    </div>
  );
}
