import path from "node:path";
import { isObj, loadVersionedJson } from "@/lib/desk/versioned-json";
import type { SellPlanStrategy, SellPlans } from "@/lib/desk/sell-plans-text";

export type { SellPlanStrategy, SellPlans } from "@/lib/desk/sell-plans-text";

const DEFAULT_DATA_DIR = process.env.DATA_DIR ?? "..";
const SELL_PLANS_FILE = "sell_rules_research.json";
const SELL_PLANS_VERSION = 1;

const hasShape = (v: Record<string, unknown>): boolean => isObj(v.strategies);

function isPlans(v: unknown): v is SellPlans {
  return isObj(v) && !("error" in v) && isObj(v.as_traded) && isObj(v.current_rule) && isObj(v.wait_time)
    && Array.isArray(v.segments) && typeof v.validation === "string";
}

/** Saved sell-plan research for one strategy. Never throws: any problem returns null (empty state). */
export async function loadSellPlans(strategy: SellPlanStrategy, dataDir: string = DEFAULT_DATA_DIR): Promise<SellPlans | null> {
  const res = await loadVersionedJson(path.join(dataDir, SELL_PLANS_FILE), SELL_PLANS_VERSION, hasShape);
  if (!res.ok) return null;
  const entry = (res.value.strategies as Record<string, unknown>)[strategy];
  return isPlans(entry) ? entry : null;
}
