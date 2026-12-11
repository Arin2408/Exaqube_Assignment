import { memo, useState } from "react";
import { useStore } from "../store/store";
import { craneName, hhmm, JOB_LABEL, plainReasons, reasonShort, slotLabel } from "../lib/format";
import { explain } from "../lib/actions";
import { Icon, type IconName } from "../lib/icons";
import type { ActivityItem } from "../types/protocol";

type Tone = "lime" | "amber" | "red" | "blue" | "muted";
interface Line { icon: IconName; tone: Tone; title: React.ReactNode; sub?: React.ReactNode; group: Group }
type Group = "decisions" | "done" | "shuffles" | "alerts";

const TRIGGER_CONTEXT: Record<string, string> = {
  CRANE_DOWN: "re-planned after a breakdown",
  REJECTED: "re-planned after the simulator refused",
  JOB_FAILED: "re-planned after a failed attempt",
  OVERRIDE: "following your change",
  UNASSIGNED: "handed over from a busier crane",
  RECONNECT: "re-planned after reconnecting",
  RETRY: "a crane became free",
  CRANE_UP: "a crane was repaired",
  JOB_DONE: "a crane became free",
  JOB_CANCELLED: "room freed by a cancellation",
};

const OVERRIDE_TEXT: Record<string, (a: ActivityItem) => string> = {
  PIN_JOB: (a) => `You assigned ${a.job} to ${craneName(a.crane ?? "")}`,
  HOLD_CRANE: (a) => `You paused ${craneName(a.crane ?? "")}`,
  CLOSE_BAYS: (a) => `You closed block ${a.block} bays ${a.from_bay}–${a.to_bay}`,
  PRIORITISE: (a) => `You moved ${a.job} to the front`,
  RELEASE: () => "You undid a manual change",
};

export function describe(a: ActivityItem): Line {
  const label = a.type ? JOB_LABEL[a.type] : "Job";
  const ship = a.type === "LOAD" || a.type === "DISCHARGE";
  switch (a.kind) {
    case "assign":
      return {
        icon: ship ? "ship" : "truck", tone: "lime", group: "decisions",
        title: <>{label} <b>{a.job}</b> → <b>{craneName(a.crane ?? "")}</b></>,
        sub: <>
          {reasonShort(a.reason)}{a.vs && a.reason !== "only" ? ` (vs ${craneName(a.vs)})` : ""}
          {a.slot ? ` · to stack ${slotLabel(a.slot)}` : ""}
          {a.digahead ? ` · moves ${a.digahead} box${a.digahead > 1 ? "es" : ""} aside first` : ""}
          {a.trigger && TRIGGER_CONTEXT[a.trigger] ? ` · ${TRIGGER_CONTEXT[a.trigger]}` : ""}
        </>,
      };
    case "waiting":
      return { icon: "wait", tone: "amber", group: "alerts",
               title: <>{label} <b>{a.job}</b> is waiting for a crane</>,
               sub: plainReasons(a.reason as string)[0] };
    case "done": {
      const late = (a.late_min ?? 0) > 0;
      return { icon: "check", tone: late ? "red" : "muted", group: "done",
               title: <>{label} <b>{a.job}</b> done by {craneName(a.crane ?? "")}</>,
               sub: late ? `${a.late_min} min late` : "on time" };
    }
    case "shuffle":
      return { icon: "shuffle", tone: "muted", group: "shuffles",
               title: <>Box {a.container} moved aside</>,
               sub: a.reason === "RELOCATE"
                 ? `planned ahead so a pickup is quicker${a.slot ? ` · now at ${slotLabel(a.slot)}` : ""}`
                 : "it was on top of a box being picked up · +2 points" };
    case "cancelled":
      return { icon: "x", tone: "muted", group: "done", title: <>Job <b>{a.job}</b> was cancelled</>, sub: "the customer no longer needs it" };
    case "crane_down":
      return { icon: "alert", tone: "red", group: "alerts",
               title: <><b>{craneName(a.crane ?? "")}</b> broke down at {a.block}-{String(a.bay).padStart(2, "0")}</>,
               sub: a.jobs ? `${a.jobs} job(s) re-planned in ${a.replan_ms} ms` : "it had no jobs queued" };
    case "crane_up":
      return { icon: "check", tone: "lime", group: "alerts", title: <><b>{craneName(a.crane ?? "")}</b> is repaired</>, sub: "back at work" };
    case "handover": {
      const n = Array.isArray(a.jobs) ? a.jobs.length : 0;
      return { icon: "shuffle", tone: "blue", group: "decisions",
               title: <>{craneName(a.from_crane ?? "")} hands {n} job{n === 1 ? "" : "s"} to {craneName(a.to_crane ?? "")}</>,
               sub: "to even out the work between neighbours" };
    }
    case "override":
      return { icon: "pin", tone: a.ok ? "amber" : "red", group: "alerts",
               title: (OVERRIDE_TEXT[a.what ?? ""] ?? (() => "Manual change"))(a),
               sub: a.ok ? "applied" : `refused: ${plainReasons(a.reason)[0] ?? ""}` };
    case "complete":
      return { icon: "check", tone: "lime", group: "alerts", title: <>Run finished</>, sub: `final score ${a.cost ?? "–"}` };
  }
}

const Row = memo(function Row({ a }: { a: ActivityItem }) {
  const d = describe(a);
  return (
    <div className={`feed-row ${a.job ? "click" : ""}`} onClick={() => a.job && explain(a.job)}
         title={a.job ? "Click to see why" : undefined}>
      <span className="feed-time num">{hhmm(a.t)}</span>
      <span className={`feed-ico t-${d.tone}`}><Icon name={d.icon} size={13} /></span>
      <div className="feed-text">
        <div className="feed-title">{d.title}</div>
        {d.sub && <div className="feed-sub">{d.sub}</div>}
      </div>
    </div>
  );
});

const FILTERS: [Group | "all", string][] = [["all", "All"], ["decisions", "Decisions"], ["done", "Finished"], ["shuffles", "Shuffles"], ["alerts", "Alerts"]];

export function ActivityFeed() {
  const items = useStore((s) => s.activity);
  const [f, setF] = useState<Group | "all">("all");
  const shown = items.filter((a) => f === "all" || describe(a).group === f).slice(-150).reverse();
  return (
    <>
      <div className="tabs">
        {FILTERS.map(([k, label]) => (
          <button key={k} className={`tab ${f === k ? "on" : ""}`} onClick={() => setF(k)}>{label}</button>
        ))}
      </div>
      <div className="qlist feed">
        {shown.length === 0 && <div className="empty" style={{ paddingLeft: 4 }}>Nothing yet. Events appear here as they happen.</div>}
        {shown.map((a) => <Row key={a.id} a={a} />)}
      </div>
    </>
  );
}

/** One-line "latest news" for the map header. */
export function Ticker() {
  const last = useStore((s) => {
    for (let i = s.activity.length - 1; i >= 0; i--) if (s.activity[i].kind !== "shuffle") return s.activity[i];
    return null;
  });
  if (!last) return null;
  const d = describe(last);
  return (
    <div className="ticker" key={last.id} onClick={() => useStore.getState().setUi({ rightTab: "activity", seenActivity: last.id })}
         title="Open the activity feed">
      <span className={`feed-ico t-${d.tone}`}><Icon name={d.icon} size={12} /></span>
      <span className="feed-time num">{hhmm(last.t)}</span>
      <span className="ticker-text">{d.title}</span>
    </div>
  );
}
