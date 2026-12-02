import { PageHeader } from "@/components/desk/primitives";
import { PortfolioDesk } from "@/components/desk/portfolio/portfolio-desk";
import { loadPortfolioView } from "@/lib/desk/portfolio-view";
import { loadSellPlans } from "@/lib/desk/sell-plans";
import { planChoices, type PlanChoice } from "@/lib/desk/sell-plan-choice";
import type { SellPlanStrategy } from "@/lib/desk/sell-plans-text";

const PLAN_STRATEGIES: SellPlanStrategy[] = ["monthly_rotation", "momentum_edge", "ipo_edge", "pead"];

async function loadPlanChoices(): Promise<Record<string, PlanChoice[]>> {
  const plans = await Promise.all(PLAN_STRATEGIES.map((s) => loadSellPlans(s)));
  return Object.fromEntries(PLAN_STRATEGIES.map((s, i) => [s, planChoices(plans[i], s)]));
}

export const dynamic = "force-dynamic";
type SearchParams = Promise<{ [key: string]: string | string[] | undefined }>;
const first = (value: string | string[] | undefined) => (Array.isArray(value) ? value[0] : value)?.slice(0, 500);

export default async function PortfolioPage({ searchParams }: { searchParams: SearchParams }) {
  const [data, params, choices] = await Promise.all([loadPortfolioView(), searchParams, loadPlanChoices()]);
  return <><PageHeader title="My portfolio" sub="What you bought, and what the model's exit rules say now." />
    <PortfolioDesk data={data} add={first(params.add)} signal={first(params.signal)} plan={first(params.plan)} planChoices={choices} /></>;
}
