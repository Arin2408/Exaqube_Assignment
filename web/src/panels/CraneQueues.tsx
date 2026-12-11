import { memo, useState } from "react";
import { useStore } from "../store/store";
import { useTick } from "../lib/tick";
import { countdown, riskOf, slotLabel, TYPE_SHORT } from "../lib/format";
import { explain, pinJob, prioritise } from "../lib/actions";
import type { RelocItem } from "../types/protocol";
import { craneColor } from "../yard/draw";

export const JobCard = memo(function JobCard({ id }: { id: string }) {
  const j = useStore((s) => s.jobs[id]);
  const now = useTick((s) => s.now);
  const selected = useStore((s) => s.explainJob === id);
  const flashing = useStore((s) => (s.flash[id] ?? 0) > performance.now() || s.focusJobs.includes(id));
  if (!j) return null;
  const risk = riskOf(j.deadline, j.eta, now);
  const left = j.deadline - now;
  const vessel = j.type === "DISCHARGE" || j.type === "LOAD";
  const started = j.state === "STARTED";
  return (
    <div
      className={`job risk-${risk} ${vessel ? "vessel" : ""} ${selected ? "selected" : ""} ${flashing ? "flash" : ""} ${started ? "started" : ""}`}
      draggable={!started}
      onDragStart={(e) => {
        e.dataTransfer.setData("text/job-id", id);
        e.dataTransfer.effectAllowed = "move";
      }}
      onClick={() => explain(id)}
      title={`${j.type} ${j.container}${j.reefer ? " (reefer)" : ""}\ndeadline in ${countdown(left)} · ETA ${j.eta ? countdown(j.eta - now) : "?"}\nclick: why this crane · drag onto a crane: pin`}
    >
      <span className={`badge t-${j.type}`}>{TYPE_SHORT[j.type]}</span>
      <span className="job-id">{j.id}</span>
      {j.reefer && <span className="tag reefer" title="reefer">❄</span>}
      {j.pinned && <span className="tag" title={`pinned to ${j.pinned}`}>📌</span>}
      {j.prioritised && <span className="tag" title="prioritised">⇡</span>}
      <span className="job-where">{j.slot ? slotLabel(j.slot) : j.where ? `${j.where[0]}-${String(j.where[1]).padStart(2, "0")}` : ""}</span>
      <span className="countdown" title={risk}>{started ? "▶ " : ""}{countdown(left)}</span>
      {!started && !j.prioritised && (
        <button className="icon-btn" title="Move to front (PRIORITISE)" onClick={(e) => { e.stopPropagation(); prioritise(id); }}>⇡</button>
      )}
      {j.state === "BLOCKED" && j.blocked_reason && <div className="blocked-reason">{j.blocked_reason}</div>}
    </div>
  );
});

function RelocRow({ r }: { r: RelocItem }) {
  return (
    <div className="job reloc" title="dig-ahead relocation (no penalty beyond the relocation itself)">
      <span className="badge">REL</span>
      <span className="job-id">{r.relocate.slice(-6)}</span>
      <span className="job-where">bay {r.from_bay}→{r.to_bay}</span>
      {r.for_job && <span className="muted small">for {r.for_job}</span>}
    </div>
  );
}

const CraneCard = memo(function CraneCard({ id }: { id: string }) {
  const c = useStore((s) => s.cranes[id]);
  const dropError = useStore((s) => (s.dropError?.crane === id ? s.dropError.text : null));
  const [over, setOver] = useState(false);
  if (!c) return null;
  const down = c.status === "DOWN";
  const status = down ? "DOWN" : c.transfer_to ? `→ ${c.transfer_to}` : c.held ? "HOLD" : c.moving ? "moving" : c.queue.length ? "working" : "idle";
  return (
    <div
      className={`crane-card ${down ? "down" : ""} ${c.held ? "held" : ""} ${over ? "drop-over" : ""}`}
      onDragOver={(e) => { if (!down) { e.preventDefault(); setOver(true); } }}
      onDragLeave={() => setOver(false)}
      onDrop={(e) => {
        setOver(false);
        const jid = e.dataTransfer.getData("text/job-id");
        if (jid) pinJob(jid, id);
      }}
    >
      <div className="crane-head" onClick={() => useStore.getState().setUi({ craneMenu: id })}>
        <span className="crane-swatch" style={{ background: craneColor(id) }} />
        <b>{id.replace("RTG-", "")}</b>
        <span className="muted">{c.block}·{c.bay.toFixed(0)}</span>
        <span className={`status s-${status.split(" ")[0]}`}>{status}</span>
        <span className="muted small range" title="committed bays / allowed bays">{c.range[0]}–{c.range[1]} <span className="dim">of {c.allowed[0]}–{c.allowed[1]}</span></span>
      </div>
      {dropError && <div className="inline-error">409 · {dropError}</div>}
      <div className="queue">
        {c.queue.length === 0 && <div className="muted small empty">{down ? "broken down: its jobs went back to the pool" : "no queued work"}</div>}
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
  return (
    <div className={`crane-card pool ${pool.some((j) => j.state === "BLOCKED") ? "has-blocked" : ""}`}>
      <div className="crane-head"><b>Pool</b><span className="muted">{pool.length ? `${pool.length} waiting for a crane` : "every job has a crane"}</span></div>
      <div className="queue">{pool.map((j) => <JobCard key={j.id} id={j.id} />)}</div>
    </div>
  );
}

export function CraneQueues() {
  const ids = useStore((s) => Object.keys(s.cranes).sort().join(","));
  return (
    <div className="queues">
      <Pool />
      {ids.split(",").filter(Boolean).map((id) => <CraneCard key={id} id={id} />)}
    </div>
  );
}
