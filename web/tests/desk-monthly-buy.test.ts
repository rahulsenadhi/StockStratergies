import { describe, expect, test } from "vitest";
import { monthlyBuyItems, type RankRow } from "@/lib/desk/monthly-text";

const row = (symbol: string, price: number | null): RankRow => ({
  rank: 1, ticker: `${symbol}.NS`, symbol, company: `${symbol} Ltd`, price, month_ret: 0, bench_ret: 0, rs: 0, label: "",
});

describe("Monthly: what to buy", () => {
  test("the month-end pick with today's price and the keep-until day", () => {
    const items = monthlyBuyItems([row("SBIN", 812.5), row("HAL", 5410)], { date: "2026-11-30", symbols: ["SBIN", "MARUTI"] }, "2026-12-31");
    expect(items[0]).toEqual({ id: "SBIN", title: "SBIN Ltd", sub: "SBIN · picked at the 30 Nov 2026 month end",
      action: "Buy near ₹812.50", actionSub: "Keep until Thu 31 Dec 2026" });
    expect(items[1].action).toBe("Buy at the next open");
    expect(monthlyBuyItems([], null, undefined)).toEqual([]);
  });
});
