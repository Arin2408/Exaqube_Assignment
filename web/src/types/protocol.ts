// Mirrors backend/app/api/views.py

export type Risk = "ON_TIME" | "AT_RISK" | "LATE" | "UNKNOWN";
export type JobType = "GATE_IN" | "GATE_OUT" | "DISCHARGE" | "LOAD";
export type JobState = "PENDING" | "BLOCKED" | "ASSIGNED" | "STARTED" | "DONE" | "CANCELLED";

export interface RelocItem {
  relocate: string;
  from_bay: number;
  to_bay: number | null;
  for_job: string | null;
}

export interface CraneView {
  id: string;
  block: string;
  bay: number;
  status: "UP" | "DOWN";
  held: boolean;
  moving: boolean;
  range: [number, number];
  allowed: [number, number];
  queue: (string | RelocItem)[];
  park_bay: number | null;
  transfer_to: string | null;
  down_since: number | null;
  est_up_at: number | null;
  t: number;
}

export interface JobView {
  id: string;
  type: JobType;
  state: JobState;
  crane: string | null;
  pos: number | null;
  container: string;
  reefer: boolean;
  ready_at: number;
  due_at: number | null;
  deadline: number;
  eta: number | null;
  risk: Risk;
  slot: [string, number, number] | null;
  where: [string, number] | null;
  block_hint: string | null;
  pinned: string | null;
  prioritised: boolean;
  blocked_reason: string | null;
}

export interface Kpis {
  sim_time: number;
  cost: number;
  t_late_min: number;
  v_late_min: number;
  relocations: number;
  rejections: number;
  trucks_in_sla_pct: number;
  avg_truck_turn_min: number | null;
  utilisation_pct: number;
  open_jobs: number;
  projected_late_points: number;
  latency_ms: { p50: number | null; p95: number | null; p99: number | null; max: number | null; samples: number };
  connected?: boolean;
  complete?: boolean;
  started?: boolean; // false until the first simulator snapshot
  ops: Record<string, number>;
  final?: { cost: number; components: Record<string, number> };
}

export interface AlertView {
  id: string;
  kind: "CRANE_DOWN";
  crane: string;
  block: string;
  bay: number;
  sim_time: number;
  est_up_at: number | null;
  jobs_at_risk: { job_id: string; type: JobType; state: JobState; new_crane: string | null; reason: string | null; late_by_s: number }[];
  replan_ms: number;
  active: boolean;
}

export interface OverrideView {
  id: number;
  type: "PIN_JOB" | "HOLD_CRANE" | "CLOSE_BAYS" | "PRIORITISE";
  job_id?: string;
  crane_id?: string;
  block?: string;
  from_bay?: number;
  to_bay?: number;
}

export interface BlockState {
  closed: [number, number][];
  heights: number[][]; // [bay-1][row-1]
  reserved: number[][];
}

export interface FullState {
  version: number;
  sim_time: number;
  speed: number;
  last_seq: number;
  scenario: string;
  config: { bays: number; rows: number; blocks: string[] };
  blocks: Record<string, BlockState>;
  cranes: CraneView[];
  jobs: JobView[];
  overrides: OverrideView[];
  kpis: Kpis;
  alerts: AlertView[];
  activity: ActivityItem[];
  history: HistoryPoint[];
  baseline: Baseline | null;
}

export interface PlanDiffItem {
  job_id: string;
  from_crane: string | null;
  to_crane: string | null;
  from_pos?: number | null;
  to_pos?: number | null;
  slot?: [string, number, number] | null;
  blocked?: string | null;
  why?: string;
}

export interface Frame {
  type: "frame";
  version: number;
  sim_time: number;
  wall_ms: number;
  cranes: CraneView[];
  stacks: { block: string; bay: number; row: number; h: number; r: number }[];
  jobs: JobView[];
  removed_jobs: string[];
  kpis?: Kpis;
  closed?: Record<string, [number, number][]>;
  overrides?: OverrideView[];
  plan_diff?: PlanDiffItem[];
  activity?: ActivityItem[];
  history?: HistoryPoint[];
}

export interface Candidate {
  crane: string;
  slot: [string, number, number] | null;
  position: number | "append";
  cost: number;
  eta: number;
  breakdown: Record<string, number>;
  digahead: [string, [string, number, number]][];
}

export interface Decision {
  decision_id: number;
  trigger: string;
  sim_time: number;
  latency_ms: number;
  inputs: { job?: Record<string, unknown>; cranes?: Record<string, { block: string; bay: number; range: [number, number]; allowed: [number, number]; queue: number }> };
  candidates: Candidate[];
  excluded: { option: string; reason: string }[];
  chosen: (Candidate & { blocked?: undefined }) | { blocked: string };
}

// ---- insights (backend/app/insights.py)
export interface ActivityItem {
  id: number;
  t: number;
  kind: "assign" | "waiting" | "done" | "shuffle" | "cancelled" | "crane_down" | "crane_up" |
    "handover" | "override" | "complete";
  job?: string;
  type?: JobType | null;
  crane?: string | null;
  slot?: [string, number, number] | null;
  cost?: number | null;
  reason?: string | null;
  vs?: string | null;
  trigger?: string;
  digahead?: number;
  late_min?: number;
  container?: string;
  block?: string;
  bay?: number;
  jobs?: number | string[];
  replan_ms?: number;
  from_crane?: string;
  to_crane?: string;
  what?: string;
  ok?: boolean;
  from_bay?: number;
  to_bay?: number;
}

export interface HistoryPoint {
  t: number;
  cost: number;
  t_late?: number;
  v_late?: number;
  reloc?: number;
  rejected?: number;
  open?: number;
  queues?: Record<string, number>;
}

export interface Baseline {
  cost: number;
  seed: number;
  components: Record<string, number>;
  trucks_within_sla_pct: number | null;
  avg_truck_turn_min: number | null;
  jobs_done: number | null;
  jobs_total: number | null;
  decision_latency_ms: { p50: number | null; p99: number | null } | null;
}

export interface BayDetail {
  block: string;
  bay: number;
  now: number;
  reefer_power: boolean;
  closed: boolean;
  rows: {
    row: number;
    boxes: { id: string; tier: number; reefer: boolean; departs_at: number | null; buried_by: number }[];
    incoming: { owner: string; departs_at: number | null }[];
    work: { job: string; type: JobType; crane: string | null } | null;
  }[];
}

export type PinPreview =
  | { ok: false; reason: string }
  | { ok: true; same: true; crane: string }
  | {
      ok: true; same?: undefined; crane: string; eta: number; eta_change_min: number | null; late_min: number;
      points: number; lateness_points: number; slot: [string, number, number] | null;
      position: number | "append"; newly_late: { job: string; type: JobType; late_min: number }[];
      from_crane: string | null;
    };

export interface RunReport {
  scenario: string;
  seed: number;
  complete: boolean;
  final: boolean;
  sim_time: number;
  cost: number;
  components: Record<string, number>;
  points: { trucks: number; ships: number; shuffles: number; rejected: number };
  trucks_in_sla_pct: number | null;
  avg_truck_turn_min: number | null;
  jobs_done: number;
  jobs_total: number;
  latency_ms: { p50: number | null; p99: number | null; max: number | null; samples: number };
  auto_digs: number;
  our_relocations: number;
  decisions: number;
  reconnects: number;
  history: HistoryPoint[];
  baseline: Baseline | null;
  cranes: { id: string; jobs_done: number; late: number; busy_pct: number | null; travel_bays: number | null }[];
  breakdowns: { crane: string; block: string; bay: number; t: number; jobs: number; replan_ms: number; moved: number; active: boolean }[];
  close_calls: NotableDecision[];
  costly: NotableDecision[];
  late_jobs: { job: string; type: JobType; late_min: number; points: number; crane: string | null; done: boolean }[];
  late_jobs_total: number;
}

export interface NotableDecision {
  decision_id: number;
  job_id: string;
  type: JobType | null;
  t: number;
  crane: string;
  cost: number;
  runner: string | null;
  runner_cost: number | null;
  reason: string | null;
  margin?: number;
  options: number;
}

export interface RunInfo {
  run_id: string;
  scenario: string;
  speed: number;
  seed: number;
  complete: boolean;
  connected: boolean;
  can_start: boolean;
  start_mode: "process" | "docker" | null;
  scenarios: string[];
}
