import Link from "next/link";
import { PageUpdateButton } from "@/components/desk/page-update-button";
import { ContextBar, EmptyState, PageHeader } from "@/components/desk/primitives";
import { StockDetail } from "@/components/desk/stock-check/stock-detail";
import { stockHref, StockTable } from "@/components/desk/stock-check/stock-table";
import { loadStockCheck } from "@/lib/desk/stock-check";
import { filterRows, parseView, STOCK_CHECK_TEXT, VIEWS } from "@/lib/desk/stock-check-text";

export const dynamic = "force-dynamic";
type SearchParams = Promise<{ [key: string]: string | string[] | undefined }>;
const first = (value: string | string[] | undefined) => (Array.isArray(value) ? value[0] : value)?.slice(0, 100);

/** Stock check: Trendlyne-style second opinion for today's candidates, from saved Python results. */
export default async function StockCheckPage({ searchParams }: { searchParams: SearchParams }) {
  const [doc, params] = await Promise.all([loadStockCheck(), searchParams]);
  const header = (
    <PageHeader title={STOCK_CHECK_TEXT.title} sub={STOCK_CHECK_TEXT.sub}
      right={<PageUpdateButton strategy="Stock check" label="Update Stock check" />} />
  );
  if (!doc) return <>{header}<EmptyState title={STOCK_CHECK_TEXT.notReady} reason={STOCK_CHECK_TEXT.notReadyReason} /></>;
  const view = parseView(first(params.view));
  const q = first(params.q) ?? "";
  const rows = filterRows(doc.rows, { q, view });
  const symbol = first(params.symbol);
  const selected = (symbol ? doc.rows.find((r) => r.symbol === symbol) : rows[0]) ?? null;
  return (
    <>
      {header}
      <ContextBar items={[["Prices", doc.prices_as_of ?? "—"], ["Research", doc.research_generated_at?.slice(0, 10) ?? "not run"],
        ["Companies", String(doc.rows.length)]]} />
      <div className="desk-row">
        <nav className="desk-row" aria-label="Which companies">
          {VIEWS.map((v) => (
            <Link key={v} href={stockHref({ view: v, q: "" })} className="desk-btn desk-btn--icon"
              aria-current={!q && v === view ? "page" : undefined}>
              {STOCK_CHECK_TEXT.viewLabels[v]}
            </Link>
          ))}
        </nav>
        <form method="get" action="/stock-check" className="desk-row" role="search">
          <span className="portfolio-field">
            <label htmlFor="stock-check-q" className="sr-only">{STOCK_CHECK_TEXT.searchLabel}</label>
            <input id="stock-check-q" name="q" type="search" defaultValue={q} placeholder={STOCK_CHECK_TEXT.searchLabel} />
          </span>
          <button type="submit" className="desk-btn desk-btn--primary">Search</button>
        </form>
      </div>
      {selected ? <StockDetail row={selected} notAvailable={doc.not_available} /> : null}
      <StockTable rows={rows} view={view} q={q} selected={selected?.symbol ?? null} />
    </>
  );
}
