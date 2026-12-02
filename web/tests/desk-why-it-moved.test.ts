import { describe, expect, test } from "vitest";
import { breakoutVolume, type RecentRow } from "@/lib/desk/momentum";
import { dayText, heldSub, top5Sub, HELD_CARD_TITLE, TOP5_CARD_TITLE } from "@/lib/desk/monthly";

const rec = (extra: Partial<RecentRow> = {}): RecentRow => ({
  symbol: "UNIONBANK", days_ago: 1, bk_date: "2026-11-12", bk_price: 204.4, close: 203, off_bk: -0.68, ema220: 171.97,
  vol_ratio: 1.19, stop: 172.55, ...extra,
});

describe("Momentum recent breakouts: breakout-day volume", () => {
  test("weak volume says no buy and names the rule", () => {
    const v = breakoutVolume(rec({ bk_vol_ratio: 1.41, bk_volume_ok: false }));
    expect(v.cell).toBe("1.41×");
    expect(v.pill).toEqual({ label: "No buy: weak volume", tone: "warn" });
    expect(v.why).toBe("Broke its high on 1.41× normal volume. The rule needs 1.5×, so there was no buy.");
  });
  test("strong volume says the rule was met", () => {
    const v = breakoutVolume(rec({ bk_vol_ratio: 2.1, bk_volume_ok: true }));
    expect(v.cell).toBe("2.10×");
    expect(v.pill).toEqual({ label: "Volume rule met", tone: "gain" });
    expect(v.why).toBe("Broke its high on 2.10× normal volume, which meets the 1.5× rule.");
  });
  test("strong volume that fails a breakout-quality check is not a buy and says why", () => {
    const v = breakoutVolume(rec({ bk_vol_ratio: 2.1, bk_volume_ok: true,
      rule_check: "New all-time high (past breakouts from below the old high did better)" }));
    expect(v.pill).toEqual({ label: "No buy: check failed", tone: "warn" });
    expect(v.why).toBe("Broke its high on 2.10× normal volume, but no buy: " +
      "new all-time high (past breakouts from below the old high did better).");
  });
  test("a passed check keeps the volume message", () => {
    const v = breakoutVolume(rec({ bk_vol_ratio: 2.1, bk_volume_ok: true, rule_check: "OK" }));
    expect(v.pill).toEqual({ label: "Volume rule met", tone: "gain" });
  });
  test("unknown volume (old file or missing prices) stays neutral", () => {
    for (const r of [rec(), rec({ bk_vol_ratio: null, bk_volume_ok: null })]) {
      const v = breakoutVolume(r);
      expect(v.cell).toBe("—");
      expect(v.pill).toEqual({ label: "Broke out last 7 days", tone: "muted" });
      expect(v.why).toBe("");
    }
  });
});

describe("Monthly: held pick vs today's preview", () => {
  test("dayText shows weekday, day and month", () => {
    expect(dayText("2026-11-30")).toBe("Mon 30 Nov 2026");
    expect(dayText("2026-10-31")).toBe("Sat 31 Oct 2026");
  });
  test("titles say which list is which", () => {
    expect(HELD_CARD_TITLE).toBe("Hold now: month-end pick");
    expect(TOP5_CARD_TITLE).toBe("Leading so far this month (preview)");
  });
  test("held sub names the pick date and the next rotation", () => {
    expect(heldSub("2026-10-31", "2026-11-30"))
      .toBe("Picked at the 31 Oct 2026 month end. Keep these until the next rotation on Mon 30 Nov 2026 (or the next trading day if that is a market holiday).");
    expect(heldSub("2026-10-31", undefined)).toBe("Picked at the 31 Oct 2026 month end. Keep these until the next rotation.");
  });
  test("preview sub warns it changes daily and not to buy from it", () => {
    expect(top5Sub("2026-11-30")).toBe(
      "Changes every day as prices move. The final pick is made on Mon 30 Nov 2026 (or the next trading day if that is a market holiday). Do not buy from this list before then.");
    expect(top5Sub(undefined)).toBe("Changes every day as prices move. The final pick is made at month end. Do not buy from this list before then.");
  });
});

// ---- rendered components ------------------------------------------------------------------
import { createElement as h } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { MomentumDesk } from "@/components/desk/momentum/momentum-desk";
import { HeldCard } from "@/components/desk/monthly/held-card";
import { Top5Card } from "@/components/desk/monthly/top5-card";
import type { Health, UiMomentum } from "@/lib/desk/momentum";
import type { RankRow } from "@/lib/desk/monthly";

const health: Health = {
  n_trades: 0, win_rate: 0, avg_pnl: 0, median_pnl: 0, median_hold: 0, safe_20d_pct: 0,
  universe: "u", verdict_text: "v", top_lift: "t", best_combo: "b", verdict_tone: "muted",
};
const view = { health, counts: { breakout: 0, near: 0, watch: 0, ath: 0, clean: 0, fast: 0 }, signal_ids: [], trade_ids: [] };
const momentum = (recent: RecentRow[]): UiMomentum => ({
  version: 1, generated_at: "2026-11-15T00:00:00", colour: "#7c9cff", summary: null, chart: null,
  views: { all: view, ath: view }, signals: [], tabs: { All: [], "BUY NOW": [], WATCH: [], FORMING: [] }, recent,
  funnel: null, details: Object.fromEntries(recent.map((r) => [r.symbol, { conditions: null, note: null, chart: null, past_trades: 0 }])), trades: [], trade_filters: { periods: {}, years: [], strict: [] }, exit_rec: null,
});

describe("Momentum Recent tab shows why a breakout was not a buy", () => {
  const html = renderToStaticMarkup(h(MomentumDesk, {
    data: momentum([rec({ bk_vol_ratio: 1.41, bk_volume_ok: false })]), ticker: "UNIONBANK" }));
  test("has a breakout volume column with the value", () => {
    expect(html).toContain("Breakout volume");
    expect(html).toContain("1.41×");
    expect(html).toContain("Volume today");
  });
  test("the rail pill and note explain the missed volume rule", () => {
    expect(html).toContain("No buy: weak volume");
    expect(html).toContain("The rule needs 1.5×, so there was no buy.");
  });
});

const rank = (n: number, symbol: string): RankRow => ({
  rank: n, ticker: `${symbol}.NS`, symbol, company: `${symbol} Ltd`, price: 100, month_ret: 2, bench_ret: 1, rs: 1, label: "Hold",
});

describe("Monthly cards separate the held pick from today's preview", () => {
  const ranking = [rank(1, "BAJFINANCE"), rank(27, "BHARTIARTL")];
  test("HeldCard lists the month-end pick, including stocks missing from today's ranking", () => {
    const html = renderToStaticMarkup(h(HeldCard, {
      ranking, held: { date: "2026-10-31", symbols: ["BHARTIARTL", "TECH"] }, nextRotation: "2026-11-30" }));
    expect(html).toContain(HELD_CARD_TITLE);
    expect(html).toContain("BHARTIARTL Ltd");
    expect(html).toContain("TECH");
    expect(html).toContain("Keep these until the next rotation on Mon 30 Nov 2026 (or the next trading day if that is a market holiday).");
    expect(html.replace(/<[^>]*>/g, " ")).not.toMatch(/NaN|null|undefined/);
  });
  test("HeldCard renders nothing without a saved pick", () => {
    expect(renderToStaticMarkup(h(HeldCard, { ranking, held: null, nextRotation: "2026-11-30" }))).toBe("");
  });
  test("Top5Card is labelled as a daily preview", () => {
    const html = renderToStaticMarkup(h(Top5Card, { ranking, top5: ["BAJFINANCE"], nextRotation: "2026-11-30" }));
    expect(html).toContain(TOP5_CARD_TITLE);
    expect(html).toContain("The final pick is made on Mon 30 Nov 2026 (or the next trading day if that is a market holiday).");
  });
});

import { recentLeftOutNote } from "@/lib/desk/momentum";

describe("Momentum Recent tab: stocks left out for old prices", () => {
  test("note names the count and the oldest last price day", () => {
    expect(recentLeftOutNote({ count: 21, oldest: "2026-05-13" })).toBe(
      "21 stocks left out: their saved prices stopped updating (some since 13 May 2026), so their breakout dates are not reliable.");
    expect(recentLeftOutNote({ count: 1, oldest: "2026-09-29" })).toBe(
      "1 stock left out: its saved prices stopped updating (since 29 Sep 2026), so its breakout date is not reliable.");
    expect(recentLeftOutNote(null)).toBe("");
    expect(recentLeftOutNote(undefined)).toBe("");
  });
  test("the Recent tab shows the note", () => {
    const data = { ...momentum([rec({ bk_vol_ratio: 1.41, bk_volume_ok: false })]), recent_left_out: { count: 21, oldest: "2026-05-13" } };
    const html = renderToStaticMarkup(h(MomentumDesk, { data, ticker: "UNIONBANK" }));
    expect(html).toContain("21 stocks left out: their saved prices stopped updating");
  });
});
