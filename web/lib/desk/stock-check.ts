import path from "node:path";
import { loadVersionedJson } from "@/lib/desk/versioned-json";
import type { StockCheckDoc } from "@/lib/desk/stock-check-text";

const DEFAULT_DATA_DIR = process.env.DATA_DIR ?? "..";
const FILE = "ui_stock_check.json";
const VERSION = 1;

const hasShape = (v: Record<string, unknown>): boolean => Array.isArray(v.rows);

/** Saved Stock check results. Never throws: any problem returns null (not-ready state). */
export async function loadStockCheck(dataDir: string = DEFAULT_DATA_DIR): Promise<StockCheckDoc | null> {
  const res = await loadVersionedJson(path.join(dataDir, FILE), VERSION, hasShape);
  if (!res.ok) return null;
  const doc = res.value as unknown as StockCheckDoc;
  return { ...doc, not_available: Array.isArray(doc.not_available) ? doc.not_available : [] };
}
