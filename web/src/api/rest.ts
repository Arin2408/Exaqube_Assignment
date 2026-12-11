import type { Decision, FullState, PlanDiffItem } from "../types/protocol";

export async function fetchState(): Promise<FullState> {
  const r = await fetch("/state");
  if (!r.ok) throw new Error(`GET /state ${r.status}`);
  return r.json();
}

export async function fetchDecisions(jobId: string): Promise<Decision[]> {
  const r = await fetch(`/decisions/${encodeURIComponent(jobId)}`);
  const body = await r.json();
  if (!r.ok) throw new Error(body.reason ?? `HTTP ${r.status}`);
  return body.decisions;
}

export type OverrideResult =
  | { ok: true; override_id: number | null; plan_diff: PlanDiffItem[]; pending: string[] }
  | { ok: false; status: number; reason: string };

export async function postOverride(body: Record<string, unknown>): Promise<OverrideResult> {
  try {
    const r = await fetch("/overrides", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    const data = await r.json();
    if (r.ok) return { ok: true, ...data };
    return { ok: false, status: r.status, reason: data.reason ?? data.detail ?? `HTTP ${r.status}` };
  } catch (e) {
    return { ok: false, status: 0, reason: `Network error: ${(e as Error).message}` };
  }
}
