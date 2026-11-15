import { spawn } from "node:child_process";
import { NextResponse } from "next/server";
import {
  guardPost, lastJsonLine, portfolioPaths, readJsonBody, runMonitor, withPortfolioLock, withTempJson,
} from "@/lib/desk/portfolio";
import { runRecompute } from "@/lib/recompute";
import { BUSY_MESSAGE } from "@/lib/desk/run-update";
import { release, tryAcquire } from "@/lib/job-lock";

export const dynamic = "force-dynamic";
const PLAN_TIMEOUT_MS = 120_000;

const spawnChild = (b: string, a: string[], o: { cwd: string }) =>
  spawn(b, a, { cwd: o.cwd, env: { ...process.env, PYTHONUNBUFFERED: "1", PYTHONUTF8: "1" } });

/**
 * POST {total_money, shares}: Python (`portfolio_monitor.py --plan-settings`) validates and saves the
 * Today's plan settings, then `precompute_ui_plan.py` rebuilds ui_plan.json. 409 while a job runs.
 */
export async function POST(request: Request) {
  const refused = guardPost(request);
  if (refused) return refused;
  const body = await readJsonBody(request);
  if (!body.ok) return body.response;
  if (!tryAcquire()) return NextResponse.json({ ok: false, errors: [BUSY_MESSAGE] }, { status: 409 });
  try {
    return await withPortfolioLock(async () => {
      const saved = await withTempJson(body.value, (file) => runMonitor(["--plan-settings", file]));
      const out = lastJsonLine(saved.stdout);
      if (saved.code !== 0 || out?.ok !== true) {
        const errors = Array.isArray(out?.errors) ? out.errors : [saved.stderr.trim().slice(-300) || "Could not save."];
        return NextResponse.json({ ok: false, errors }, { status: saved.code === 2 ? 400 : 500 });
      }
      const p = portfolioPaths();
      const rebuilt = await runRecompute(spawnChild, {
        bin: p.pythonBin, args: ["precompute_ui_plan.py"], cwd: p.repoRoot, timeoutMs: PLAN_TIMEOUT_MS, label: "plan",
      });
      if (rebuilt.status !== 200) {
        return NextResponse.json({ ok: false, errors: ["Saved, but the plan could not be rebuilt. Run Update all data."] },
          { status: 500 });
      }
      return NextResponse.json({ ok: true });
    });
  } finally {
    release();
  }
}
