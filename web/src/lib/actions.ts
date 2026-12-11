// Operator actions: every override goes through here and reports back inline.
import { fetchDecisions, postOverride } from "../api/rest";
import { planDiffToast, useStore } from "../store/store";

export async function pinJob(jobId: string, craneId: string) {
  const st = useStore.getState();
  st.setUi({ dropError: null });
  const r = await postOverride({ type: "PIN_JOB", job_id: jobId, crane_id: craneId });
  if (r.ok) {
    const diff = r.plan_diff.length ? r.plan_diff
      : [{ job_id: jobId, from_crane: useStore.getState().jobs[jobId]?.crane ?? null, to_crane: craneId }];
    planDiffToast(`Pinned ${jobId} → ${craneId}`, diff);
  } else {
    st.setUi({ dropError: { crane: craneId, text: r.reason } });
    setTimeout(() => {
      if (useStore.getState().dropError?.crane === craneId) useStore.getState().setUi({ dropError: null });
    }, 8000);
  }
}

export async function holdCrane(craneId: string): Promise<string | null> {
  const r = await postOverride({ type: "HOLD_CRANE", crane_id: craneId });
  if (r.ok) {
    planDiffToast(`${craneId} on hold`, r.plan_diff.length ? r.plan_diff
      : [{ job_id: "—", from_crane: craneId, to_crane: null, why: "no queued work to move" }]);
    return null;
  }
  return r.reason;
}

export async function release(overrideId: number, label: string): Promise<string | null> {
  const r = await postOverride({ type: "RELEASE", override_id: overrideId });
  if (r.ok) {
    useStore.getState().toast({ kind: "ok", title: `Released: ${label}`, lines: r.plan_diff.map((d) => `${d.job_id}: ${d.from_crane ?? "pool"} → ${d.to_crane ?? "pool"}`) });
    return null;
  }
  return r.reason;
}

export async function closeBays(block: string, from: number, to: number): Promise<string | null> {
  const r = await postOverride({ type: "CLOSE_BAYS", block, from_bay: from, to_bay: to });
  if (r.ok) {
    planDiffToast(`Closed ${block} bays ${from}–${to}`, r.plan_diff.length ? r.plan_diff
      : [{ job_id: "—", from_crane: null, to_crane: null, why: "nothing queued there" }]);
    return null;
  }
  return r.reason;
}

export async function prioritise(jobId: string): Promise<string | null> {
  const r = await postOverride({ type: "PRIORITISE", job_id: jobId });
  if (r.ok) {
    planDiffToast(`${jobId} to the front`, r.plan_diff);
    return null;
  }
  useStore.getState().toast({ kind: "error", title: `Can't prioritise ${jobId}`, lines: [r.reason] });
  return r.reason;
}

export async function explain(jobId: string) {
  const st = useStore.getState();
  st.setUi({ explainJob: jobId, explain: null, explainError: null, focusJobs: [jobId], craneMenu: null, closeSel: null });
  try {
    const d = await fetchDecisions(jobId);
    if (useStore.getState().explainJob === jobId) useStore.getState().setUi({ explain: d });
  } catch (e) {
    if (useStore.getState().explainJob === jobId) useStore.getState().setUi({ explainError: (e as Error).message });
  }
}
