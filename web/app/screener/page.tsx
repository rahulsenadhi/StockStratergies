import { PeadScreenerClient } from "@/components/pead-screener-client";
import { GlossaryDisclosure } from "@/components/desk/glossary";
import { ResearchNotice } from "@/components/desk/notices";
import { PageUpdateButton } from "@/components/desk/page-update-button";
import { PeadDesk } from "@/components/desk/pead/pead-desk";
import { ContextBar, EmptyState, PageHeader, StatusPill } from "@/components/desk/primitives";
import { getPeadScreener } from "@/lib/data/strategies";
import { freshnessLabel, freshnessTone } from "@/lib/desk/format";
import { PEAD_SUB, PEAD_TITLE, loadPead } from "@/lib/desk/pead";
import { savedDataAges } from "@/lib/desk/saved-ages";
import { loadSellPlans } from "@/lib/desk/sell-plans";
import { sectorsOf } from "@/lib/pead-screener";

export const dynamic = "force-dynamic"; // read ui_pead.json and pead_screener.json at request time

const NOT_READY_TITLE = "Saved results for this page are not ready. Run Update PEAD data.";
const NOT_READY: Record<"missing" | "invalid" | "version", string> = {
  missing: "No saved results file (ui_pead.json) was found.",
  invalid: "The saved results file (ui_pead.json) could not be read; it may be mid-update.",
  version: "The saved results file (ui_pead.json) was written by a newer version of the update script.",
};
const RULE = "Profit far above usual · cheaper than its sector · strong company · not one of the largest";

/** After earnings (PEAD): what to buy first, then recent picks, evidence and every recent result. */
export default async function ScreenerPage() {
  const [res, ages, sellPlans, rows] = await Promise.all([loadPead(), savedDataAges(), loadSellPlans("pead"), getPeadScreener()]);
  const age = ages.find((a) => a.name === "PEAD")?.ageDays ?? null;
  const header = (
    <PageHeader title={PEAD_TITLE} sub={PEAD_SUB}
      right={<><StatusPill label={`Picks ${freshnessLabel(age)}`} tone={freshnessTone(age)} />{" "}
        <PageUpdateButton strategy="PEAD" label="Update PEAD data" /></>} />
  );
  if (!res.ok) return <>{header}<EmptyState title={NOT_READY_TITLE} reason={NOT_READY[res.reason]} /></>;
  const data = res.data;
  return (
    <>
      {header}
      <ContextBar items={[["Results checked", `${data.funnel.results} in 90 days`], ["Hold", `${data.hold_days} trading days`], ["Rule", RULE]]} />
      <PeadDesk data={data} sellPlans={sellPlans} />
      {rows.length > 0 ? (
        <details className="desk-card" style={{ marginTop: 24 }}>
          <summary style={{ cursor: "pointer", fontWeight: 600 }}>Advanced: filter all {rows.length.toLocaleString("en-IN")} saved results</summary>
          <div style={{ marginTop: 12 }}><PeadScreenerClient rows={rows} sectors={sectorsOf(rows)} /></div>
        </details>
      ) : null}
      <ResearchNotice />
      <GlossaryDisclosure />
    </>
  );
}
