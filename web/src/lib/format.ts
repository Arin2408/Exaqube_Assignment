import type { Risk } from "../types/protocol";

export function hhmm(simSeconds: number): string {
  const s = Math.max(0, Math.floor(simSeconds));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  return `${String(h).padStart(2, "0")}:${String(m).padStart(2, "0")}`;
}

/** "12m", "-3m", "1h05" — sim minutes until a deadline. */
export function countdown(seconds: number): string {
  const neg = seconds < 0;
  const m = Math.floor(Math.abs(seconds) / 60);
  const txt = m >= 60 ? `${Math.floor(m / 60)}h${String(m % 60).padStart(2, "0")}` : `${m}m`;
  return neg ? `-${txt}` : txt;
}

export const AT_RISK_S = 600;

/** Risk from the backend ETA, re-evaluated against the moving clock. */
export function riskOf(deadline: number, eta: number | null, now: number): Risk {
  const finish = Math.max(eta ?? now, now);
  const slack = deadline - finish;
  return slack > AT_RISK_S ? "ON_TIME" : slack > 0 ? "AT_RISK" : "LATE";
}

export const TYPE_SHORT: Record<string, string> = {
  GATE_IN: "IN",
  GATE_OUT: "OUT",
  DISCHARGE: "DIS",
  LOAD: "LOAD",
};

export function slotLabel(s: [string, number, number] | null | undefined): string {
  return s ? `${s[0]}-${String(s[1]).padStart(2, "0")}-${s[2]}` : "";
}

/** Plain-English names for the four job types. */
export const JOB_LABEL: Record<string, string> = {
  GATE_IN: "Truck drop-off",
  GATE_OUT: "Truck pickup",
  DISCHARGE: "Ship unload",
  LOAD: "Ship load",
};

export const JOB_ICON: Record<string, "truck" | "ship"> = {
  GATE_IN: "truck",
  GATE_OUT: "truck",
  DISCHARGE: "ship",
  LOAD: "ship",
};

/** "due in 12m" / "3m late" */
export function dueText(secondsLeft: number): string {
  return secondsLeft >= 0 ? `due in ${countdown(secondsLeft)}` : `${countdown(-secondsLeft)} late`;
}

export const RISK_LABEL: Record<string, string> = {
  ON_TIME: "On time",
  AT_RISK: "Tight",
  LATE: "Late",
  UNKNOWN: "",
};

export const craneName = (id: string) => `Crane ${id.replace("RTG-", "")}`;

/** Backend reasons look like "CROSSING: RTG-A1 would reach bay 26, …; CRANE_DOWN: …".
 *  Drop the codes, name cranes the way the console does, and split into sentences. */
export function plainReasons(text: string | null | undefined): string[] {
  if (!text) return [];
  return text
    .split(/;\s*/)
    .map((r) => r.replace(/^[A-Z_]{3,}:\s*/, "").replace(/RTG-/g, "Crane ").replace(/bays (\d+)-\1\b/g, "bay $1").trim())
    .filter(Boolean)
    .map((r) => r.charAt(0).toUpperCase() + r.slice(1));
}

/** Why an option won, as a short phrase (keys are the allocator's score terms). */
export const REASON_SHORT: Record<string, string> = {
  lateness: "least lateness overall",
  eta: "finishes soonest",
  reloc: "fewest box shuffles",
  placement: "best stack for the box",
  travel: "shortest drive",
  reach: "leaves room for the other crane",
  balance: "least busy crane",
  hint: "the suggested block",
  reorder: "no queue reshuffle needed",
  only: "only crane that could do it",
};

export const reasonShort = (r: string | null | undefined) => (r && REASON_SHORT[r]) || "best overall score";

/** "3h20" until a sim time, or "now" */
export function untilText(t: number | null | undefined, now: number): string {
  if (t == null) return "no departure planned";
  const s = t - now;
  if (s <= 0) return "leaving now";
  if (s >= 48 * 3600) return `leaves in ${Math.round(s / 86400)} days`;
  return `leaves in ${countdown(s)}`;
}

export const fmtInt = (n: number) => Math.round(n).toLocaleString("en-US");
