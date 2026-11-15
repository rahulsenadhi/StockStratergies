import { EmptyState, PageHeader } from "@/components/desk/primitives";
import { PageUpdateButton } from "@/components/desk/page-update-button";
import { PlanDesk } from "@/components/desk/plan/plan-desk";
import { loadPlan } from "@/lib/desk/plan";
import { PLAN_TEXT } from "@/lib/desk/plan-text";

export const dynamic = "force-dynamic";

/** Today's plan: one list of what to sell, buy and keep, across all strategies (one money pot). */
export default async function PlanPage() {
  const doc = await loadPlan();
  return (
    <>
      <PageHeader title={PLAN_TEXT.title} sub={PLAN_TEXT.sub}
        right={<PageUpdateButton strategy="all" label="Update all data" />} />
      {doc ? <PlanDesk doc={doc} /> : <EmptyState title={PLAN_TEXT.notReady} />}
    </>
  );
}
