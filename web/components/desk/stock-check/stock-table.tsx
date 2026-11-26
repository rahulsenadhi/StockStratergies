import Link from "next/link";
import { StatusPill } from "@/components/desk/primitives";
import {
  bandTone, GROUP_LABELS, rowWarning, SCORE_GROUPS, STOCK_CHECK_TEXT, type StockRow, type View,
} from "@/lib/desk/stock-check-text";

export function stockHref(params: { view: View; q: string; symbol?: string }): string {
  const sp = new URLSearchParams();
  if (params.view !== "candidates") sp.set("view", params.view);
  if (params.q) sp.set("q", params.q);
  if (params.symbol) sp.set("symbol", params.symbol);
  const qs = sp.toString();
  return `/stock-check${qs ? `?${qs}` : ""}${params.symbol ? "#detail" : ""}`;
}

interface StockTableProps {
  rows: StockRow[];
  view: View;
  q: string;
  selected: string | null;
}

/** Dense list: one row per company, three scores, pass rate; the name opens its checklist. */
export function StockTable({ rows, view, q, selected }: StockTableProps) {
  if (rows.length === 0) return <p className="rd-note">{STOCK_CHECK_TEXT.noRows}</p>;
  return (
    <div className="rd-table-wrap">
      <table className="rd-table">
        <caption className="sr-only">Stock check results</caption>
        <thead>
          <tr>
            <th scope="col" className="rd-th">Company</th>
            {SCORE_GROUPS.map((g) => <th key={g} scope="col" className="rd-th rd-th--num">{GROUP_LABELS[g]}</th>)}
            <th scope="col" className="rd-th rd-th--num">Checks passed</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.symbol} className={r.symbol === selected ? "rd-tr rd-tr--sel" : "rd-tr--static"}>
              <td className="rd-td rd-td--name">
                <Link className="desk-link" href={stockHref({ view, q, symbol: r.symbol })}
                  aria-current={r.symbol === selected ? "true" : undefined}>{r.name}</Link>
                <span className="rd-li__sub"> {r.symbol}{r.tags.length ? ` · ${r.tags.join(" · ")}` : ""}</span>
                {rowWarning(r) ? <span className="rd-li__sub" style={{ display: "block", color: "var(--rd-warn)" }}>{rowWarning(r)}</span> : null}
              </td>
              {SCORE_GROUPS.map((g) => (
                <td key={g} className="rd-td rd-td--num">
                  {r.scores[g] === null ? "—" : <StatusPill label={String(r.scores[g])} tone={bandTone(r.bands[g])} />}
                </td>
              ))}
              <td className="rd-td rd-td--num">
                {r.pass_pct === null ? "—" : `${r.pass_pct}% (${r.passed} yes, ${r.failed} no)`}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
