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
