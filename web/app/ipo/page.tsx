import { GlossaryDisclosure } from "@/components/desk/glossary";
import { IpoDesk } from "@/components/desk/ipo/ipo-desk";
import { ResearchNotice } from "@/components/desk/notices";
import { PageUpdateButton } from "@/components/desk/page-update-button";
import { ContextBar, EmptyState, PageHeader, StatusPill } from "@/components/desk/primitives";
import { freshnessLabel, freshnessTone } from "@/lib/desk/format";
import { CONTEXT_BASIS, CONTEXT_RULE, CONTEXT_UNIVERSE, IPO_SUB, IPO_TITLE, loadIpo } from "@/lib/desk/ipo";
import { savedDataAges } from "@/lib/desk/saved-ages";
import { loadSellPlans } from "@/lib/desk/sell-plans";

export const dynamic = "force-dynamic";

const NOT_READY_TITLE = "Saved results for this page are not ready. Run Update all data.";
const NOT_READY: Record<"missing" | "invalid" | "version", string> = {
  missing: "No saved results file (ui_ipo.json) was found.",
  invalid: "The saved results file (ui_ipo.json) could not be read; it may be mid-update.",
  version: "The saved results file (ui_ipo.json) was written by a newer version of the update script.",
};

type SearchParams = Promise<{ [key: string]: string | string[] | undefined }>;

const firstParam = (v: string | string[] | undefined) => (Array.isArray(v) ? v[0] : v);

/** Newly listed stocks (IPO) in Streamlit render_ipo's section order. */
export default async function IpoPage({ searchParams }: { searchParams: SearchParams }) {
  const [res, ages, params, sellPlans] = await Promise.all([loadIpo(), savedDataAges(), searchParams, loadSellPlans("ipo_edge")]);
  const age = ages.find((a) => a.name === "IPO Edge")?.ageDays ?? null;
  const header = (
    <PageHeader title={IPO_TITLE} sub={IPO_SUB}
      right={<><StatusPill label={`Signals ${freshnessLabel(age)}`} tone={freshnessTone(age)} />{" "}
        <PageUpdateButton strategy="IPO" label="Update IPO data" /></>} />
  );
  if (!res.ok) return <>{header}<EmptyState title={NOT_READY_TITLE} reason={NOT_READY[res.reason]} /></>;
  const data = res.data;
  const period = data.summary ? `${data.summary.start} → ${data.summary.end}` : "—";
  return (
    <>
      {header}
      <ContextBar items={[["Universe", CONTEXT_UNIVERSE], ["Test period", period], ["Rule", CONTEXT_RULE]]} basis={CONTEXT_BASIS} />
      <IpoDesk data={data} ticker={firstParam(params.ticker)} sellPlans={sellPlans} />
      <ResearchNotice />
      <GlossaryDisclosure />
    </>
  );
}
