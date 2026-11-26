import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { describe, expect, test } from "vitest";
import { loadStockCheck } from "@/lib/desk/stock-check";
import { filterRows, type StockRow } from "@/lib/desk/stock-check-text";

const row = (symbol: string, name: string, tags: string[] = []): StockRow => ({
  symbol, name, industry: null, tags, close: 100,
  scores: { strength: 60, value: null, trend: 40 }, bands: { strength: "high", value: null, trend: "low" },
  pass_pct: 55, passed: 11, failed: 9, checks: [],
});

const ROWS = [row("M&M.NS", "Mahindra & Mahindra", ["Monthly top 5"]), row("TCS.NS", "Tata Consultancy (TCS)"),
  row("BHARATGEAR.NS", "Bharat Gears", ["Holding"]), row("INFY.NS", "Infosys")];

function writeDoc(doc: unknown): string {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "stock-check-"));
  fs.writeFileSync(path.join(dir, "ui_stock_check.json"), JSON.stringify(doc));
  return dir;
}

describe("loadStockCheck", () => {
  test("missing or old-version file is not ready", async () => {
    expect(await loadStockCheck(fs.mkdtempSync(path.join(os.tmpdir(), "none-")))).toBeNull();
    expect(await loadStockCheck(writeDoc({ version: 2, rows: [] }))).toBeNull();
    expect(await loadStockCheck(writeDoc({ version: 1 }))).toBeNull();
  });

  test("reads a saved file", async () => {
    const doc = await loadStockCheck(writeDoc({ version: 1, rows: ROWS, not_available: [], snapshot_id: "x" }));
    expect(doc?.rows).toHaveLength(4);
  });
});

describe("filterRows", () => {
  test("default view shows candidates and holdings", () => {
    expect(filterRows(ROWS, { q: "", view: "candidates" }).map((r) => r.symbol)).toEqual(["M&M.NS", "BHARATGEAR.NS"]);
    expect(filterRows(ROWS, { q: "", view: "holdings" }).map((r) => r.symbol)).toEqual(["BHARATGEAR.NS"]);
    expect(filterRows(ROWS, { q: "", view: "all" })).toHaveLength(4);
  });

  test("search is plain text, case-insensitive, over symbol and name, in every view", () => {
    expect(filterRows(ROWS, { q: "m&m", view: "candidates" }).map((r) => r.symbol)).toEqual(["M&M.NS"]);
    expect(filterRows(ROWS, { q: "(tcs", view: "candidates" }).map((r) => r.symbol)).toEqual(["TCS.NS"]);
    expect(filterRows(ROWS, { q: "infy", view: "holdings" }).map((r) => r.symbol)).toEqual(["INFY.NS"]);
  });

  test("limits the number of rows", () => {
    expect(filterRows(ROWS, { q: "", view: "all" }, 2)).toHaveLength(2);
  });
});

describe("rowWarning", () => {
  test("names missing data first, then stopped prices", async () => {
    const { rowWarning } = await import("@/lib/desk/stock-check-text");
    expect(rowWarning({ ...row("A.NS", "A"), note: "No saved company data or prices yet, so no checks." }))
      .toBe("No saved company data or prices yet, so no checks.");
    expect(rowWarning({ ...row("A.NS", "A"), prices_stale: true, price_date: "2026-04-30" }))
      .toBe("Prices stopped updating on 2026-04-30");
    expect(rowWarning(row("A.NS", "A"))).toBeNull();
  });
});
