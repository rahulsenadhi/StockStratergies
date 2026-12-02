import path from "node:path";
import { isObj, loadVersionedJson } from "@/lib/desk/versioned-json";
import type { UiPead } from "@/lib/desk/pead-text";

export * from "@/lib/desk/pead-text";

/** Written by precompute_ui_pead.py after every PEAD update (schema version 1). */
export const PEAD_FILE = "ui_pead.json";
export const PEAD_VERSION = 1;
const DEFAULT_DATA_DIR = process.env.DATA_DIR ?? "..";

export type PeadResult = { ok: true; data: UiPead } | { ok: false; reason: "missing" | "invalid" | "version" };

function hasShape(v: Record<string, unknown>): boolean {
  return Array.isArray(v.picks) && isObj(v.funnel) && Array.isArray(v.recent_results) && isObj(v.evidence);
}

/** Read and check the saved PEAD page data. Never throws: a broken file becomes an empty state. */
export async function loadPead(dataDir: string = DEFAULT_DATA_DIR): Promise<PeadResult> {
  const res = await loadVersionedJson(path.join(dataDir, PEAD_FILE), PEAD_VERSION, hasShape);
  return res.ok ? { ok: true, data: res.value as unknown as UiPead } : res;
}
