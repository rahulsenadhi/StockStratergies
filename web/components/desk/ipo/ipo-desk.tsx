"use client";

import { useMemo, useState } from "react";
import { BuyCard } from "@/components/desk/buy-card";
import { DeskTable, NameCell } from "@/components/desk/desk-table";
import { HoldExitCard } from "@/components/desk/hold-exit-card";
import { EquityChart } from "@/components/desk/monthly/equity-chart";
import { BigValue, EmptyState, SectionHead, StatBar, StatusPill } from "@/components/desk/primitives";
import { Segmented } from "@/components/desk/segmented";
import { Tabs } from "@/components/desk/tabs";
import { formatSigned, orDash } from "@/lib/desk/format";
import {
  EMPTY_NO_SIGNALS, HIST_NOTE, HOW_IT_WORKS, SIGNAL_VIEWS, filterSignals, ipoBuyItems, ipoEvidenceNote, viewCount, HOW_TO_READ, HOW_TO_READ_TITLE, SCREENER_TITLE, SIGNAL_GUIDE, STAGE_GUIDE,
  chartLabel, resultTone, signalCells, signalTone, summaryStats, tradeCells,
  type IpoSignal, type IpoTrade, type SignalView, type UiIpo,
} from "@/lib/desk/ipo-text";
import type { SellPlans } from "@/lib/desk/sell-plans-text";
import type { DeskColumn } from "@/lib/desk/table";

export const HOLD_EXIT_TITLE = "Hold and exit plan: Newly listed stocks (IPO)";
const NO_SIM = { title: "No IPO simulation is saved", reason: "ipo_edge_equity.csv is missing or unreadable." };

const SIGNAL_COLUMNS: DeskColumn<IpoSignal>[] = [
  { key: "company", label: "Company", kind: "name", priority: 1, sortValue: (r) => r.company ?? r.symbol,
    render: (r) => <NameCell title={signalCells(r).company === "—" ? r.symbol : signalCells(r).company} sub={r.symbol} /> },
  { key: "signal", label: "Signal", kind: "pill", priority: 1, sortValue: (r) => r.signal,
    render: (r) => <StatusPill label={signalCells(r).signal} tone={signalTone(r.signal)} /> },
  { key: "stage", label: "Stage", kind: "text", priority: 2, sortValue: (r) => r.stage, render: (r) => signalCells(r).stage },
  { key: "close", label: "Close", kind: "num", priority: 1, sortValue: (r) => r.close, render: (r) => signalCells(r).close },
  { key: "vsbk", label: "vs Bk%", kind: "num", priority: 1, sortValue: (r) => r.vs_bk, render: (r) => signalCells(r).vsBk },
  { key: "vol", label: "Vol ratio", kind: "num", priority: 2, sortValue: (r) => r.vol_ratio, render: (r) => signalCells(r).volRatio },
  { key: "score", label: "Score", kind: "num", priority: 1, sortValue: (r) => r.score, render: (r) => signalCells(r).score },
];

const SIGNAL_EXTRA: DeskColumn<IpoSignal>[] = [
  { key: "setup", label: "Setup", kind: "text", priority: 3, sortValue: (r) => r.setup, render: (r) => signalCells(r).setup },
  { key: "bk", label: "Bk level", kind: "num", priority: 3, sortValue: (r) => r.bk_level, render: (r) => signalCells(r).bkLevel },
  { key: "ipoval", label: "IPO day value", kind: "num", priority: 3, sortValue: (r) => r.ipo_day_val, render: (r) => signalCells(r).ipoDayVal },
  { key: "liq", label: "Liquidity", kind: "text", priority: 3, render: (r) => signalCells(r).liquidity },
  { key: "prom", label: "Promoter", kind: "text", priority: 3, render: (r) => signalCells(r).promoter },
  { key: "pe", label: "Listing PE", kind: "text", priority: 3, render: (r) => signalCells(r).listingPe },
  { key: "age", label: "Age", kind: "num", priority: 3, sortValue: (r) => r.age_days, render: (r) => signalCells(r).age },
  { key: "hw", label: "Hist Win%", kind: "num", priority: 3, sortValue: (r) => r.hist_win, render: (r) => signalCells(r).histWin },
  { key: "ha", label: "Hist Avg%", kind: "num", priority: 3, sortValue: (r) => r.hist_avg, render: (r) => signalCells(r).histAvg },
];

const TRADE_COLUMNS: DeskColumn<IpoTrade>[] = [
  { key: "stock", label: "Stock", kind: "name", priority: 1, sortValue: (r) => r.symbol, render: (r) => <NameCell title={r.symbol} sub="NSE" /> },
  { key: "bought", label: "Bought", kind: "text", priority: 1, sortValue: (r) => r.entry_date, render: (r) => tradeCells(r).entryDate },
  { key: "at", label: "At", kind: "num", priority: 2, sortValue: (r) => r.entry_price, render: (r) => tradeCells(r).entryPrice },
  { key: "sold", label: "Sold", kind: "text", priority: 1, sortValue: (r) => r.exit_date, render: (r) => tradeCells(r).exitDate },
  { key: "sat", label: "At", kind: "num", priority: 2, sortValue: (r) => r.exit_price, render: (r) => tradeCells(r).exitPrice },
  { key: "result", label: "Result", kind: "pill", priority: 1, sortValue: (r) => r.pnl,
    render: (r) => <StatusPill label={r.result === "Open" ? `Open ${tradeCells(r).pnl}` : tradeCells(r).pnl} tone={resultTone(r.result)} /> },
  { key: "held", label: "Held", kind: "num", priority: 2, sortValue: (r) => r.hold_days,
    render: (r) => `${tradeCells(r).held}${r.hold_days == null ? "" : "d"}` },
  { key: "why", label: "Why sold", kind: "text", priority: 1, sortValue: (r) => r.exit_reason, render: (r) => tradeCells(r).exitReason },
];

function extraTradeColumns(names: string[]): DeskColumn<IpoTrade>[] {
  return names.map((name) => ({
    key: `x-${name}`, label: name, kind: "text" as const, priority: 3 as const,
    sortValue: (r: IpoTrade) => r.extras?.[name] ?? null, render: (r: IpoTrade) => tradeCells(r).extras[name] ?? "—",
  }));
}

function SummaryCard({ data }: { data: UiIpo }) {
  const s = data.summary;
  const traces = data.chart ?? [];
  return (
    <section className="desk-card desk-duo" aria-label="Simulation summary"
      style={s === null ? { gridTemplateColumns: "minmax(0, 1fr)" } : undefined}>
      <div>
        <div className="rd-stat-label">Avg yearly return (CAGR)</div>
        {s === null ? <EmptyState title={NO_SIM.title} reason={NO_SIM.reason} /> : (
          <BigValue text={orDash(s.cagr, (n) => `${formatSigned(n, 1)}%`)} tone={s.cagr == null ? "muted" : s.cagr >= 0 ? "gain" : "loss"} />
        )}
        {summaryStats(s, data.counts).map((x) => (
          <StatBar key={x.label} label={x.label} value={x.sub ? `${x.value} · ${x.sub}` : x.value} tone={x.tone} />
        ))}
      </div>
      {s === null ? null : (
        <div className="desk-stack" style={{ gap: 6 }}>
          <div className="rd-stat-label" style={{ margin: 0 }}>{chartLabel(traces.length)}</div>
          {traces.length > 0 ? <EquityChart traces={traces} /> : <EmptyState title={NO_SIM.title} reason={NO_SIM.reason} />}
        </div>
      )}
    </section>
  );
}

function Screener({ data, ticker }: { data: UiIpo; ticker?: string }) {
  const [allCols, setAllCols] = useState(false);
  const [view, setView] = useState<SignalView>("Buy now");
  const columns = useMemo(() => (allCols ? [...SIGNAL_COLUMNS, ...SIGNAL_EXTRA] : SIGNAL_COLUMNS), [allCols]);
  const rows = useMemo(() => filterSignals(data.signals, view), [data.signals, view]);
  const labels = SIGNAL_VIEWS.map((v) => `${v} (${viewCount(data.signals, v)})`);
  const guide = [...SIGNAL_GUIDE, ...STAGE_GUIDE].map(([k, v]) => `${k} = ${v}`).join(" · ");
  return (
    <section className="desk-stack" style={{ gap: 8 }} aria-label={SCREENER_TITLE}>
      <SectionHead title={SCREENER_TITLE}
        right={<label className="desk-toggle"><input type="checkbox" checked={allCols} onChange={(e) => setAllCols(e.target.checked)} /> All columns</label>} />
      <Segmented options={labels} value={labels[SIGNAL_VIEWS.indexOf(view)]} ariaLabel="Which stocks"
        onChange={(l) => setView(SIGNAL_VIEWS[labels.indexOf(l)])} />
      <p className="rd-note" style={{ margin: 0 }}>{guide}</p>
      {data.signals.length === 0 ? <EmptyState title={EMPTY_NO_SIGNALS.title} reason={EMPTY_NO_SIGNALS.reason} /> : (
        <>
          <div className={allCols ? undefined : "desk-compact"}>
            <DeskTable rows={rows} columns={columns} getRowId={(r) => r.symbol} selectedId={ticker ?? null}
              caption="Newly listed stocks and their setup today" empty="No stocks in this tab today" />
          </div>
          <p className="rd-note" style={{ margin: 0 }}>{HIST_NOTE}</p>
        </>
      )}
    </section>
  );
}

function PastTrades({ data }: { data: UiIpo }) {
  const [allCols, setAllCols] = useState(false);
  const columns = useMemo(() => (allCols ? [...TRADE_COLUMNS, ...extraTradeColumns(data.extra_columns)] : TRADE_COLUMNS),
    [allCols, data.extra_columns]);
  const rows = useMemo(() => [...data.trades].sort((a, b) => (b.exit_date ?? "").localeCompare(a.exit_date ?? "")), [data.trades]);
  return (
    <div className="desk-stack" style={{ gap: 8 }}>
      <div className="desk-row">
        <label className="desk-toggle"><input type="checkbox" checked={allCols} onChange={(e) => setAllCols(e.target.checked)} /> All columns</label>
        <span className="rd-note">Newest exit first</span>
      </div>
      <div className={allCols ? undefined : "desk-compact"}>
        <DeskTable rows={rows} columns={columns} getRowId={(r) => String(r.id)} caption="Model trades, newest exit first"
          empty="No saved IPO trades" />
      </div>
    </div>
  );
}

/** Newly listed stocks (IPO), in render_ipo's order: summary, live screener, then past trades and how it works. */
export function IpoDesk({ data, ticker, sellPlans = null }: { data: UiIpo; ticker: string | undefined; sellPlans?: SellPlans | null }) {
  return (
    <div className="desk-stack" style={{ gap: 24 }}>
      <BuyCard title="What to buy now" items={ipoBuyItems(data.signals)}
        meta="Newly listed stocks that broke above their first weeks' high on strong volume today"
        empty={{ title: "Nothing to buy today", reason: "No newly listed stock broke out today. Stocks close to it are in the Watch tab below." }}
        note={ipoEvidenceNote(data.counts, data.summary)} />
      <SummaryCard data={data} />
      <Screener data={data} ticker={ticker} />
      <HoldExitCard rec={data.exit_rec} title={HOLD_EXIT_TITLE} plans={sellPlans} />
      <Tabs tabs={[
        { id: "trades", label: `Past trades (${data.trades.length})`, content: <PastTrades data={data} /> },
        {
          id: "how", label: "How it works",
          content: (
            <div className="desk-stack" style={{ gap: 10 }}>
              <div className="explain-box" style={{ borderLeftColor: data.colour, margin: 0 }}>
                {HOW_IT_WORKS.map((s, i) => (s.bold ? <b key={i}>{s.text}</b> : <span key={i}>{s.text}</span>))}
              </div>
              <p className="rd-note" style={{ margin: 0 }}>
                <b style={{ color: "var(--rd-text)" }}>{HOW_TO_READ_TITLE}</b><br />{HOW_TO_READ}
              </p>
            </div>
          ),
        },
      ]} />
    </div>
  );
}
