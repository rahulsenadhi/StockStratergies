import path from "node:path";
import { isObj, loadVersionedJson } from "@/lib/desk/versioned-json";
import type { UiCompare } from "@/lib/desk/compare-text";

export * from "@/lib/desk/compare-text";

/** Written by precompute_ui_compare.py after every data update (schema version 1). */
export const COMPARE_FILE = "ui_compare.json";
export const COMPARE_VERSION = 1;
const DEFAULT_DATA_DIR = process.env.DATA_DIR ?? "..";

export type CompareResult = { ok: true; data: UiCompare } | { ok: false; reason: "missing" | "invalid" | "version" };

function hasShape(v: Record<string, unknown>): boolean {
  return Array.isArray(v.years) && Array.isArray(v.strategies) && isObj(v.nifty) && Array.isArray(v.chart);
}

/** Read and check the saved compare data. Never throws: a broken file becomes an empty state. */
export async function loadCompare(dataDir: string = DEFAULT_DATA_DIR): Promise<CompareResult> {
  const res = await loadVersionedJson(path.join(dataDir, COMPARE_FILE), COMPARE_VERSION, hasShape);
  return res.ok ? { ok: true, data: res.value as unknown as UiCompare } : res;
}
