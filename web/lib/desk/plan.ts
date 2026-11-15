import path from "node:path";
import { isObj, loadVersionedJson } from "@/lib/desk/versioned-json";
import type { PlanDoc } from "@/lib/desk/plan-text";

const DEFAULT_DATA_DIR = process.env.DATA_DIR ?? "..";
const PLAN_FILE = "ui_plan.json";
const PLAN_VERSION = 1;

const hasShape = (v: Record<string, unknown>): boolean =>
  isObj(v.money) && Array.isArray(v.strategies) && Array.isArray(v.sell) && Array.isArray(v.buy)
  && Array.isArray(v.hold) && Array.isArray(v.notes);

/** Saved Today's plan. Never throws: any problem returns null (not-ready state). */
export async function loadPlan(dataDir: string = DEFAULT_DATA_DIR): Promise<PlanDoc | null> {
  const res = await loadVersionedJson(path.join(dataDir, PLAN_FILE), PLAN_VERSION, hasShape);
  if (!res.ok) return null;
  const doc = res.value as unknown as PlanDoc;
  return { ...doc, skipped: doc.skipped ?? [], monthly_preview: doc.monthly_preview ?? [] };
}
