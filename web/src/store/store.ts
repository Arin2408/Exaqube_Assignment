import { create } from "zustand";
import type {
  ActivityItem, AlertView, Baseline, CraneView, Decision, Frame, FullState, HistoryPoint, JobView, Kpis,
  OverrideView, PlanDiffItem,
} from "../types/protocol";
import { syncClock } from "../lib/clock";

export const BLOCKS = ["A", "B", "C"];
export const BAYS = 40;
export const ROWS = 6;

export const cellIndex = (blockIdx: number, bay: number, row: number) =>
  (blockIdx * BAYS + (bay - 1)) * ROWS + (row - 1);

// ---- non-reactive data read by the canvas loop (no React re-render per frame) ----------
export const yardData = {
  heights: new Uint8Array(BLOCKS.length * BAYS * ROWS),
  reserved: new Uint8Array(BLOCKS.length * BAYS * ROWS),
  dirty: new Set<number>(),
  fullRedraw: true,
  // crane position samples for interpolation: [simTime, bay]
  samples: {} as Record<string, [number, number][]>,
};

export interface Toast {
  id: number;
  kind: "ok" | "error" | "info";
  title: string;
  lines: string[];
}

interface UiState {
  explainJob: string | null;
  explain: Decision[] | null;
  explainError: string | null;
  focusJobs: string[]; // highlighted (alert click, plan diff)
  toasts: Toast[];
  dropError: { crane: string; text: string } | null;
  closeSel: { block: string; from: number; to: number } | null;
  closeError: string | null;
  craneMenu: string | null;
  flash: Record<string, number>; // job id -> until perf time
  dragJob: string | null; // job being dragged (dataTransfer is unreadable during dragover)
  rightTab: "queues" | "activity";
  seenActivity: number; // last activity id the operator has seen
  scoreOpen: boolean;
  reportOpen: boolean;
}

interface Store extends UiState {
  connected: boolean;
  version: number;
  scenario: string;
  speed: number;
  cranes: Record<string, CraneView>;
  jobs: Record<string, JobView>;
  kpis: Kpis | null;
  alerts: AlertView[];
  overrides: OverrideView[];
  closed: Record<string, [number, number][]>;
  activity: ActivityItem[];
  history: HistoryPoint[];
  baseline: Baseline | null;
  hydrate: (s: FullState) => void;
  applyFrame: (f: Frame) => void;
  upsertAlert: (a: AlertView) => void;
  setUi: (p: Partial<UiState>) => void;
  toast: (t: Omit<Toast, "id">) => void;
  dismissToast: (id: number) => void;
  setConnected: (c: boolean) => void;
  resetForNewRun: () => void;
}

let toastId = 1;

export const useStore = create<Store>((set, get) => ({
  connected: false,
  version: 0,
  scenario: "",
  speed: 60,
  cranes: {},
  jobs: {},
  kpis: null,
  alerts: [],
  overrides: [],
  closed: { A: [], B: [], C: [] },
  explainJob: null,
  explain: null,
  explainError: null,
  focusJobs: [],
  toasts: [],
  dropError: null,
  closeSel: null,
  closeError: null,
  craneMenu: null,
  flash: {},
  dragJob: null,
  rightTab: "queues",
  seenActivity: 0,
  scoreOpen: false,
  reportOpen: false,
  activity: [],
  history: [],
  baseline: null,

  hydrate: (s) => {
    syncClock(s.sim_time, s.speed);
    BLOCKS.forEach((b, bi) => {
      const blk = s.blocks[b];
      for (let bay = 1; bay <= BAYS; bay++)
        for (let row = 1; row <= ROWS; row++) {
          const i = cellIndex(bi, bay, row);
          yardData.heights[i] = blk.heights[bay - 1][row - 1];
          yardData.reserved[i] = blk.reserved[bay - 1][row - 1];
        }
    });
    yardData.fullRedraw = true;
    const cranes: Record<string, CraneView> = {};
    for (const c of s.cranes) {
      cranes[c.id] = c;
      yardData.samples[c.id] = [[c.t, c.bay]];
    }
    const jobs: Record<string, JobView> = {};
    for (const j of s.jobs) jobs[j.id] = j;
    const closed: Record<string, [number, number][]> = {};
    for (const b of BLOCKS) closed[b] = s.blocks[b].closed;
    set({
      version: s.version, scenario: s.scenario, speed: s.speed, cranes, jobs, kpis: s.kpis,
      alerts: s.alerts, overrides: s.overrides, closed,
      activity: s.activity ?? [], history: s.history ?? [], baseline: s.baseline ?? null,
      seenActivity: get().seenActivity || (s.activity?.length ? s.activity[s.activity.length - 1].id : 0),
    });
  },

  applyFrame: (f) => {
    if (f.version <= get().version && f.version !== 0) return; // stale
    syncClock(f.sim_time);
    for (const st of f.stacks) {
      const i = cellIndex(BLOCKS.indexOf(st.block), st.bay, st.row);
      yardData.heights[i] = st.h;
      yardData.reserved[i] = st.r;
      yardData.dirty.add(i);
    }
    const patch: Partial<Store> = { version: f.version };
    if (f.cranes.length) {
      const cranes = { ...get().cranes };
      for (const c of f.cranes) {
        const prev = cranes[c.id];
        cranes[c.id] = c;
        const s = (yardData.samples[c.id] ||= []);
        if (prev && prev.block !== c.block) s.length = 0; // transferred: no sliding across
        s.push([c.t, c.bay]);
        if (s.length > 8) s.splice(0, s.length - 8);
      }
      patch.cranes = cranes;
    }
    if (f.jobs.length || f.removed_jobs.length) {
      const jobs = { ...get().jobs };
      for (const j of f.jobs) jobs[j.id] = j;
      for (const id of f.removed_jobs) delete jobs[id];
      patch.jobs = jobs;
    }
    if (f.kpis) patch.kpis = f.kpis;
    if (f.closed) {
      patch.closed = f.closed;
      yardData.fullRedraw = true;
    }
    if (f.overrides) patch.overrides = f.overrides;
    if (f.activity?.length) {
      const seen = new Set(get().activity.map((a) => a.id));
      patch.activity = [...get().activity, ...f.activity.filter((a) => !seen.has(a.id))].slice(-300);
      if (get().rightTab === "activity") patch.seenActivity = f.activity[f.activity.length - 1].id;
    }
    if (f.history?.length) {
      const h = get().history;
      const add = f.history.filter((p) => !h.length || p.t > h[h.length - 1].t);
      if (add.length) patch.history = [...h, ...add];
    }
    set(patch);
    if (f.plan_diff && f.plan_diff.length) planDiffToast("Plan updated", f.plan_diff);
  },

  upsertAlert: (a) => {
    const alerts = get().alerts.filter((x) => x.id !== a.id);
    set({ alerts: [...alerts, a] });
  },

  setUi: (p) => set(p),

  toast: (t) => {
    const id = toastId++;
    set({ toasts: [...get().toasts, { ...t, id }].slice(-4) });
    setTimeout(() => get().dismissToast(id), t.kind === "error" ? 9000 : 6000);
  },
  dismissToast: (id) => set({ toasts: get().toasts.filter((t) => t.id !== id) }),
  setConnected: (c) => set({ connected: c }),
  resetForNewRun: () => {
    yardData.samples = {};
    yardData.fullRedraw = true;
    set({ version: -1, cranes: {}, jobs: {}, alerts: [], overrides: [], activity: [], history: [],
          seenActivity: 0, explainJob: null, explain: null, focusJobs: [], flash: {}, craneMenu: null,
          closeSel: null, closeError: null, dropError: null, scoreOpen: false, reportOpen: false });
  },
}));

export function planDiffToast(title: string, diff: PlanDiffItem[]) {
  const st = useStore.getState();
  const lines = diff.slice(0, 8).map((d) => {
    if (d.job_id === "—") return d.why ?? "no queued jobs were affected";
    if (d.blocked) return `${d.job_id}: off ${d.from_crane} → BLOCKED (${d.blocked})`;
    const from = d.from_crane ? `${d.from_crane}${d.from_pos ? ` #${d.from_pos}` : ""}` : "pool";
    const to = d.to_crane ? `${d.to_crane}${d.to_pos ? ` #${d.to_pos}` : ""}` : "pool (replanning)";
    return `${d.job_id}: ${from} → ${to}`;
  });
  if (diff.length > 8) lines.push(`…and ${diff.length - 8} more`);
  const until = performance.now() + 4000;
  const flash = { ...st.flash };
  for (const d of diff) flash[d.job_id] = until;
  st.setUi({ flash });
  st.toast({ kind: "info", title, lines });
}
