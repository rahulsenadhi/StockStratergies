import Link from "next/link";
import { StatusPill } from "@/components/desk/primitives";
import type { Tone } from "@/lib/desk/format";

export interface BuyItem {
  id: string;
  title: string;
  sub?: string;
  action: string;
  actionSub?: string;
  href?: string;
}

export interface BuyCardProps {
  title: string;
  meta?: string;
  items: BuyItem[];
  empty: { title: string; reason: string };
  note?: { tone: Tone; text: string } | null;
  footer?: string;
}

/** "What to buy" at the top of a strategy page: the model's buys in plain words, or why there are none. */
export function BuyCard({ title, meta, items, empty, note, footer }: BuyCardProps) {
  const has = items.length > 0;
  return (
    <section className={`desk-card buy-card${has ? "" : " buy-card--empty"}`} aria-label={title}>
      <div className="buy-card__head">
        <h2>{title}</h2>
        <StatusPill label={has ? `${items.length} to buy` : "Nothing to buy"} tone={has ? "gain" : "muted"} />
      </div>
      {meta ? <p className="rd-note" style={{ margin: 0 }}>{meta}</p> : null}
      {has ? (
        <ul className="buy-card__list">
          {items.map((it) => (
            <li key={it.id} className="buy-card__item">
              <span className="buy-card__main">
                <span className="buy-card__name">{it.href ? <Link href={it.href}>{it.title}</Link> : it.title}</span>
                {it.sub ? <span className="buy-card__sub">{it.sub}</span> : null}
              </span>
              <span className="buy-card__right">
                <span className="buy-card__action">{it.action}</span>
                {it.actionSub ? <span className="buy-card__action-sub">{it.actionSub}</span> : null}
              </span>
            </li>
          ))}
        </ul>
      ) : (
        <div className="buy-card__empty"><b>{empty.title}</b><span>{empty.reason}</span></div>
      )}
      {note ? <p className={`buy-card__note buy-card__note--${note.tone}`} role="note">{note.text}</p> : null}
      {footer ? <p className="rd-note" style={{ margin: 0 }}>{footer}</p> : null}
    </section>
  );
}
