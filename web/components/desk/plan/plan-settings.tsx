"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { SectionHead } from "@/components/desk/primitives";
import { PLAN_TEXT, sharesProblem, type PlanDoc } from "@/lib/desk/plan-text";

/** Total money and one share per strategy. Python validates and saves (POST /api/plan/settings). */
export function PlanSettings({ doc }: { doc: PlanDoc }) {
  const router = useRouter();
  const [total, setTotal] = useState(doc.money.total == null ? "" : String(doc.money.total));
  const [shares, setShares] = useState<Record<string, string>>(
    Object.fromEntries(doc.strategies.map((s) => [s.id, String(s.share_pct)])));
  const [busy, setBusy] = useState(false);
  const [errors, setErrors] = useState<string[]>([]);
  const numbers = Object.fromEntries(Object.entries(shares).map(([k, v]) => [k, Number(v)]));
  const problem = sharesProblem(numbers);

  async function save() {
    setBusy(true);
    setErrors([]);
    try {
      const res = await fetch("/api/plan/settings", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ total_money: Number(total), shares: numbers }),
      });
      const out = (await res.json()) as { ok?: boolean; errors?: string[] };
      if (out.ok) router.refresh();
      else setErrors(out.errors ?? ["Could not save. Try again."]);
    } catch {
      setErrors(["Could not reach the app. Try again."]);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="desk-card desk-stack" style={{ gap: 8 }} aria-label={PLAN_TEXT.settingsTitle}>
      <SectionHead title={PLAN_TEXT.settingsTitle} />
      <label className="portfolio-field">
        <span>{PLAN_TEXT.totalLabel}</span>
        <input type="number" min={1} step={1000} value={total} onChange={(e) => setTotal(e.target.value)} />
      </label>
      <div className="rd-list">
        {doc.strategies.map((s) => (
          <div key={s.id} className="rd-li" style={{ alignItems: "center" }}>
            <span className="rd-li__main">
              <span className="rd-li__title">{s.name}</span>
              <span className="rd-li__sub desk-wrap">{s.has_feed ? s.past ?? "" : `${s.past ?? ""} · ${PLAN_TEXT.noFeed}`}</span>
            </span>
            <label className="portfolio-field" style={{ width: 96 }}>
              <span className="sr-only">{`${s.name} share in %`}</span>
              <input type="number" min={0} max={100} step={5} value={shares[s.id] ?? "0"}
                onChange={(e) => setShares({ ...shares, [s.id]: e.target.value })} />
            </label>
          </div>
        ))}
      </div>
      <p className="rd-note" style={{ margin: 0 }}>{PLAN_TEXT.sharesHelp}</p>
      {problem ? <p className="rd-note" role="alert" style={{ margin: 0, color: "var(--rd-loss)" }}>{problem}</p> : null}
      {errors.map((e) => <p key={e} className="rd-note" role="alert" style={{ margin: 0, color: "var(--rd-loss)" }}>{e}</p>)}
      <button type="button" className="desk-btn desk-btn--primary" disabled={busy || Boolean(problem) || !(Number(total) > 0)}
        onClick={save}>{busy ? PLAN_TEXT.saving : PLAN_TEXT.save}</button>
    </section>
  );
}
