import { CompareDesk } from "@/components/desk/compare/compare-desk";
import { ResearchNotice } from "@/components/desk/notices";
import { EmptyState, PageHeader } from "@/components/desk/primitives";
import { COMPARE_SUB, COMPARE_TITLE, loadCompare } from "@/lib/desk/compare";

export const dynamic = "force-dynamic";

const NOT_READY: Record<"missing" | "invalid" | "version", string> = {
  missing: "No saved results file (ui_compare.json) was found. Run Update all data.",
  invalid: "The saved results file (ui_compare.json) could not be read; it may be mid-update.",
  version: "The saved results file (ui_compare.json) was written by a newer version of the update script.",
};

/** Compare past results: every strategy's saved simulation, year by year, next to Nifty 50. */
export default async function ComparePage() {
  const res = await loadCompare();
  return (
    <>
      <PageHeader title={COMPARE_TITLE} sub={COMPARE_SUB} />
      {res.ok ? <CompareDesk data={res.data} /> : <EmptyState title="Saved results for this page are not ready." reason={NOT_READY[res.reason]} />}
      <ResearchNotice />
    </>
  );
}
