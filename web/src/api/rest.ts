import type { BayDetail, Decision, FullState, PinPreview, PlanDiffItem, RunInfo, RunReport } from "../types/protocol";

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

export async function fetchBay(block: string, bay: number): Promise<BayDetail> {
  const r = await fetch(`/bay/${block}/${bay}`);
  if (!r.ok) throw new Error(`HTTP ${r.status}`);
  return r.json();
}

export async function fetchPinPreview(jobId: string, craneId: string): Promise<PinPreview> {
  const r = await fetch(`/preview/pin?job_id=${encodeURIComponent(jobId)}&crane_id=${encodeURIComponent(craneId)}`);
  if (!r.ok) return { ok: false, reason: `HTTP ${r.status}` };
  return r.json();
}

export async function fetchReport(): Promise<RunReport> {
  const r = await fetch("/report");
  if (!r.ok) throw new Error(`HTTP ${r.status}`);
  return r.json();
}

export async function fetchRun(): Promise<RunInfo> {
  const r = await fetch("/runs");
  if (!r.ok) throw new Error(`HTTP ${r.status}`);
  return r.json();
}

export async function startRun(scenario: string, speed: number, seed: number): Promise<{ ok: true; run: RunInfo } | { ok: false; reason: string }> {
  try {
    const r = await fetch("/runs", { method: "POST", headers: { "Content-Type": "application/json" },
                                     body: JSON.stringify({ scenario, speed, seed }) });
    const body = await r.json();
    return r.ok ? { ok: true, run: body } : { ok: false, reason: body.reason ?? `HTTP ${r.status}` };
  } catch (e) {
    return { ok: false, reason: `Network error: ${(e as Error).message}` };
  }
}
