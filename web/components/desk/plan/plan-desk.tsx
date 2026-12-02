"use client";

import { PlanSettings } from "@/components/desk/plan/plan-settings";
import { SectionHead } from "@/components/desk/primitives";
import {
  PLAN_TEXT, buyLine, buyStrategy, dayText, moneyLine, pnlText, pricesLine, strategyName, type PlanDoc,
} from "@/lib/desk/plan-text";

const note = (text: string, key?: string) => <p key={key} className="rd-note" style={{ margin: 0 }}>{text}</p>;

function Row({ title, sub, right, tone }: { title: string; sub: string; right?: string; tone?: "loss" | "gain" }) {
  return (
    <div className="rd-li" style={{ alignItems: "flex-start" }}>
      <span className="rd-li__main">
        <span className="rd-li__title">{title}</span>
        <span className="rd-li__sub desk-wrap">{sub}</span>
      </span>
      {right ? <span className="rd-li__val" style={tone ? { color: `var(--rd-${tone})` } : undefined}>{right}</span> : null}
    </div>
  );
}

/** Today's plan: decision first (sell, buy, keep), then the Monthly rotation date and the money settings. */
export function PlanDesk({ doc }: { doc: PlanDoc }) {
  const name = (id: string) => strategyName(doc, id);
  return (
    <div className="desk-stack" style={{ gap: 14 }}>
      {doc.stale ? <p className="rd-note" role="alert" style={{ margin: 0, color: "var(--rd-loss)", fontWeight: 600 }}>
        {PLAN_TEXT.staleBanner}</p> : null}
      {note(`${moneyLine(doc.money)} · ${pricesLine(doc)}`)}

      <section className="desk-card desk-stack" style={{ gap: 6 }} aria-label={PLAN_TEXT.sell}>
        <SectionHead title={PLAN_TEXT.sell} meta={doc.sell.length ? String(doc.sell.length) : undefined} />
        {doc.sell.length ? <div className="rd-list">{doc.sell.map((s) => (
          <Row key={s.symbol} title={s.symbol} tone="loss" right={`${s.shares} shares`} sub={`${s.why} · ${name(s.strategy)}`} />
        ))}</div> : note(PLAN_TEXT.nothingToSell)}
      </section>

      <section className="desk-card desk-stack" style={{ gap: 6 }} aria-label={PLAN_TEXT.buy}>
        <SectionHead title={PLAN_TEXT.buy} meta={doc.buy.length ? String(doc.buy.length) : undefined} />
        {doc.buy.length ? <div className="rd-list">{doc.buy.map((b) => (
          <Row key={b.symbol} title={b.symbol} tone="gain" right={buyLine(b)} sub={`${b.hold} · ${buyStrategy(doc, b)}`} />
        ))}</div> : note(PLAN_TEXT.nothingToBuy)}
        {doc.skipped.length ? (
          <details className="desk-disclosure">
            <summary>{`${PLAN_TEXT.skipped} (${doc.skipped.length})`}</summary>
            <div className="rd-list">{doc.skipped.map((s) => (
              <Row key={`${s.strategy}:${s.symbol}`} title={s.symbol} sub={`${s.why} · ${name(s.strategy)}`} />
            ))}</div>
          </details>
        ) : null}
      </section>

      <section className="desk-card desk-stack" style={{ gap: 6 }} aria-label={PLAN_TEXT.hold}>
        <SectionHead title={PLAN_TEXT.hold} meta={doc.hold.length ? String(doc.hold.length) : undefined} />
        {doc.hold.length ? <div className="rd-list">{doc.hold.map((h) => (
          <Row key={h.symbol} title={h.symbol} right={pnlText(h.pnl_pct)} tone={(h.pnl_pct ?? 0) >= 0 ? "gain" : "loss"}
            sub={`${h.rule} · ${name(h.strategy)}`} />
        ))}</div> : note(PLAN_TEXT.nothingHeld)}
      </section>

      <section className="desk-card desk-stack" style={{ gap: 6 }} aria-label={PLAN_TEXT.rotationTitle}>
        <SectionHead title={PLAN_TEXT.rotationTitle} />
        {note(`Next rotation: ${dayText(doc.next_rotation)} (last trading day of the month). The buy list for Monthly appears that evening.`)}
        {doc.monthly_preview.length ? note(`${PLAN_TEXT.previewNote} ${doc.monthly_preview.join(", ")}`) : null}
      </section>

      {doc.notes.length ? <div className="desk-stack" style={{ gap: 4 }}>{doc.notes.map((n) => note(n, n))}</div> : null}
      {note(PLAN_TEXT.honesty)}
      <PlanSettings doc={doc} />
    </div>
  );
}
