import { memo, useState } from "react";
import { useStore } from "../store/store";
import { useTick } from "../lib/tick";
import { countdown, craneName, dueText, JOB_ICON, JOB_LABEL, plainReasons, riskOf, slotLabel } from "../lib/format";
import { explain, pinJob, prioritise } from "../lib/actions";
import { Icon } from "../lib/icons";
import type { CraneView, RelocItem } from "../types/protocol";
import { craneColor } from "../yard/draw";
import { PreviewBox } from "./PinPreview";

export type CraneStatus = "down" | "transfer" | "hold" | "moving" | "working" | "idle";

export function craneStatus(c: CraneView): CraneStatus {
  if (c.status === "DOWN") return "down";
  if (c.transfer_to) return "transfer";
  if (c.held) return "hold";
  if (c.queue.length) return "working";
  if (c.moving) return "moving";
  return "idle";
}

export const STATUS_LABEL: Record<CraneStatus, string> = {
  down: "Broken down", transfer: "Changing block", hold: "Paused", moving: "Moving", working: "Working", idle: "Idle",
};

export function StatusPill({ c }: { c: CraneView }) {
  const s = craneStatus(c);
  return <span className={`status s-${s}`}>{s === "transfer" ? `To block ${c.transfer_to}` : STATUS_LABEL[s]}</span>;
}

export const JobCard = memo(function JobCard({ id }: { id: string }) {
  const j = useStore((s) => s.jobs[id]);
  const now = useTick((s) => s.now);
  const selected = useStore((s) => s.explainJob === id);
  const flashing = useStore((s) => (s.flash[id] ?? 0) > performance.now() || s.focusJobs.includes(id));
  if (!j) return null;
  const risk = riskOf(j.deadline, j.eta, now);
  const started = j.state === "STARTED";
  const where = j.slot ? slotLabel(j.slot) : j.where ? `${j.where[0]}-${String(j.where[1]).padStart(2, "0")}` : "";
  return (
    <div
      className={`job risk-${risk} ${selected ? "selected" : ""} ${flashing ? "flash" : ""} ${started ? "started" : ""}`}
      draggable={!started}
      onDragStart={(e) => {
        e.dataTransfer.setData("text/job-id", id);
        e.dataTransfer.effectAllowed = "move";
        useStore.getState().setUi({ dragJob: id });
      }}
      onDragEnd={() => useStore.getState().setUi({ dragJob: null })}
      onClick={() => explain(id)}
      title={`Click: why this crane? · Drag onto a crane: make it do this job\nContainer ${j.container}${j.eta ? ` · expected done in ${countdown(j.eta - now)}` : ""}`}
    >
      <span className={`job-ico ${JOB_ICON[j.type]}`}><Icon name={JOB_ICON[j.type]} size={15} /></span>
      <div className="job-main">
        <div className="job-name">
          {JOB_LABEL[j.type]}
          {j.reefer && <span title="refrigerated box" style={{ color: "var(--cyan)", display: "grid" }}><Icon name="snow" size={12} /></span>}
          {j.pinned && <span title={`you assigned this to ${craneName(j.pinned)}`} style={{ color: "var(--amber)", display: "grid" }}><Icon name="pin" size={12} /></span>}
          {j.prioritised && <span title="you moved this to the front" style={{ color: "var(--amber)", display: "grid" }}><Icon name="up" size={12} /></span>}
        </div>
        <div className="job-meta">{j.id}{where && <> · {j.slot ? "to" : "at"} {where}</>}</div>
      </div>
      <span className={`due ${started ? "started" : risk}`}>{started ? "In progress" : dueText(j.deadline - now)}</span>
      {!started && !j.prioritised ? (
        <button className="icon-btn" title="Do this job next" onClick={(e) => { e.stopPropagation(); prioritise(id); }}>
          <Icon name="up" size={14} />
        </button>
      ) : <span />}
      {j.state === "BLOCKED" && j.blocked_reason && (
        <div className="blocked-reason" title={plainReasons(j.blocked_reason).join("\n")}>
          Waiting: {plainReasons(j.blocked_reason)[0]}
        </div>
      )}
    </div>
  );
});

function RelocRow({ r }: { r: RelocItem }) {
  return (
    <div className="job reloc" title="Moving a box out of the way so a later pickup doesn't have to dig">
      <span className="job-ico"><Icon name="shuffle" size={14} /></span>
      <div className="job-main">
        <div className="job-name">Box shuffle</div>
        <div className="job-meta">bay {r.from_bay} → {r.to_bay ?? "?"}{r.for_job ? ` · clears the way for ${r.for_job}` : ""}</div>
      </div>
      <span /><span />
    </div>
  );
}

function Workload({ c }: { c: CraneView }) {
  const now = useTick((s) => s.now);
  const jobs = useStore((s) => s.jobs);
  let until = now;
  let n = 0;
  for (const q of c.queue) {
    if (typeof q !== "string") continue;
    n++;
    const e = jobs[q]?.eta;
    if (e && e > until) until = e;
  }
  const mins = Math.max(0, (until - now) / 60);
  return (
    <div className="workload">
      <div className="row"><span>{n} job{n === 1 ? "" : "s"} queued</span><span className="num">{n ? `busy for ~${countdown(until - now)}` : "free now"}</span></div>
      <div className="bar"><i style={{ width: `${Math.min(100, (mins / 60) * 100)}%` }} /></div>
    </div>
  );
}

const CraneCard = memo(function CraneCard({ id }: { id: string }) {
  const c = useStore((s) => s.cranes[id]);
  const dropError = useStore((s) => (s.dropError?.crane === id ? s.dropError.text : null));
  const dragJob = useStore((s) => s.dragJob);
  const [over, setOver] = useState(false);
  if (!c) return null;
  const down = c.status === "DOWN";
  return (
    <div
      className={`crane-card ${down ? "down" : ""} ${c.held ? "held" : ""} ${over ? "drop-over" : ""}`}
      onDragOver={(e) => { if (!down) e.preventDefault(); if (!over) setOver(true); }}
      onDragLeave={(e) => { if (!e.currentTarget.contains(e.relatedTarget as Node)) setOver(false); }}
      onDrop={(e) => {
        setOver(false);
        const jid = e.dataTransfer.getData("text/job-id");
        if (jid) pinJob(jid, id);
      }}
    >
      <div className="crane-head" onClick={() => useStore.getState().setUi({ craneMenu: id })} title="Click for details or to pause this crane">
        <span className="crane-dot" style={{ background: craneColor(id) }} />
        <b>{craneName(id)}</b>
        <StatusPill c={c} />
      </div>
      <div className="crane-sub">
        {down
          ? <>Block {c.block} · stuck at bay {Math.round(c.bay)} · blocks the rail until repaired</>
          : <>Block {c.block} · at bay {Math.round(c.bay)} · can reach bays {c.allowed[0]}–{c.allowed[1]}</>}
      </div>
      {over && dragJob && <PreviewBox jobId={dragJob} craneId={id} />}
      {!down && <Workload c={c} />}
      {dropError && <div className="inline-error">Not possible: {dropError}</div>}
      <div className="queue">
        {c.queue.length === 0 && (
          <div className="empty">{down ? "Gets no work until it is repaired. Any jobs it had were moved to other cranes." : c.held ? "Paused: gets no new work." : "Nothing queued. Waiting for work."}</div>
        )}
        {c.queue.map((q, i) =>
          typeof q === "string" ? <JobCard key={q} id={q} /> : <RelocRow key={`r${i}${q.relocate}`} r={q} />,
        )}
      </div>
    </div>
  );
});

function Pool() {
  const jobs = useStore((s) => s.jobs);
  const pool = Object.values(jobs).filter((j) => j.state === "PENDING" || j.state === "BLOCKED");
  pool.sort((a, b) => a.deadline - b.deadline);
  if (!pool.length) return null;
  return (
    <div className={`crane-card pool ${pool.some((j) => j.state === "BLOCKED") ? "has-blocked" : ""}`}>
      <div className="crane-head">
        <span className="crane-dot" style={{ background: "var(--amber)" }} />
        <b>Waiting for a crane</b>
        <span className="status s-hold">{pool.length}</span>
      </div>
      <div className="crane-sub">No crane can safely take these yet. They are retried automatically.</div>
      <div className="queue">{pool.map((j) => <JobCard key={j.id} id={j.id} />)}</div>
    </div>
  );
}

type Filter = "all" | "working" | "idle" | "hold" | "down";

export function CraneQueues() {
  const cranes = useStore((s) => s.cranes);
  const [filter, setFilter] = useState<Filter>("all");
  const list = Object.values(cranes).sort((a, b) => a.id.localeCompare(b.id));
  const st = (c: CraneView) => craneStatus(c);
  const match: Record<Filter, (c: CraneView) => boolean> = {
    all: () => true,
    working: (c) => ["working", "moving", "transfer"].includes(st(c)),
    idle: (c) => st(c) === "idle",
    hold: (c) => st(c) === "hold",
    down: (c) => st(c) === "down",
  };
  const tabs: [Filter, string][] = [["all", "All"], ["working", "Working"], ["idle", "Idle"], ["hold", "Paused"], ["down", "Broken"]];
  return (
    <>
      <div className="tabs">
        {tabs.map(([f, label]) => {
          const n = list.filter(match[f]).length;
          return (
            <button key={f} className={`tab ${filter === f ? "on" : ""} ${f === "down" && n ? "alarm" : ""}`} onClick={() => setFilter(f)}>
              {label}<span className="n">{n}</span>
            </button>
          );
        })}
      </div>
      <div className="qlist">
        {filter === "all" && <Pool />}
        {list.filter(match[filter]).map((c) => <CraneCard key={c.id} id={c.id} />)}
        {list.filter(match[filter]).length === 0 && <div className="empty" style={{ paddingLeft: 4 }}>No cranes in this group.</div>}
      </div>
    </>
  );
}
