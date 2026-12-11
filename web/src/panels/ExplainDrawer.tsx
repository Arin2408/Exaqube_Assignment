import { useStore } from "../store/store";
import { hhmm, slotLabel } from "../lib/format";
import type { Candidate, Decision } from "../types/protocol";

const TERMS = ["lateness", "eta", "reloc", "placement", "travel", "reach", "balance", "hint", "reorder"];

function CandRow({ c, chosen }: { c: Candidate; chosen: boolean }) {
  return (
    <tr className={chosen ? "chosen" : ""}>
      <td>{chosen ? "✔ " : ""}{c.crane.replace("RTG-", "")}</td>
      <td>{slotLabel(c.slot) || "—"}</td>
      <td>{c.position}</td>
      <td className="num"><b>{c.cost.toFixed(2)}</b></td>
      {TERMS.map((t) => <td key={t} className="num dim">{c.breakdown[t] ? c.breakdown[t].toFixed(2) : ""}</td>)}
    </tr>
  );
}

function DecisionView({ d }: { d: Decision }) {
  const chosen = "blocked" in d.chosen && d.chosen.blocked !== undefined ? null : (d.chosen as Candidate);
  const cranes = d.inputs.cranes ?? {};
  return (
    <div className="decision">
      <div className="decision-head">
        <b>#{d.decision_id}</b> · {d.trigger} · sim {hhmm(d.sim_time)} · decided in {d.latency_ms.toFixed(2)} ms
      </div>
      {chosen ? (
        <div className="verdict">
          Chose <b>{chosen.crane}</b>{chosen.slot ? <> into slot <b>{slotLabel(chosen.slot)}</b></> : null}, queue position <b>{chosen.position}</b>, cost <b>{chosen.cost.toFixed(2)}</b> points
          {chosen.digahead?.length ? <>, digging {chosen.digahead.length} box(es) ahead to {chosen.digahead.map(([, k]) => slotLabel(k)).join(", ")}</> : null}.
        </div>
      ) : (
        <div className="verdict bad">Blocked: {"blocked" in d.chosen ? d.chosen.blocked : ""}</div>
      )}
      {d.candidates.length > 0 && (
        <table className="cands">
          <thead>
            <tr><th>crane</th><th>slot</th><th>pos</th><th>cost</th>{TERMS.map((t) => <th key={t}>{t}</th>)}</tr>
          </thead>
          <tbody>
            {d.candidates.map((c, i) => (
              <CandRow key={i} c={c} chosen={!!chosen && c.crane === chosen.crane && slotLabel(c.slot) === slotLabel(chosen.slot) && c.position === chosen.position} />
            ))}
          </tbody>
        </table>
      )}
      {d.excluded.length > 0 && (
        <div className="excluded">
          <div className="muted small">Ruled out:</div>
          <ul>{d.excluded.map((e, i) => <li key={i}><b>{e.option}</b>: {e.reason}</li>)}</ul>
        </div>
      )}
      {Object.keys(cranes).length > 0 && (
        <div className="muted small">
          Crane reach at decision time:{" "}
          {Object.entries(cranes).map(([id, c]) => `${id.replace("RTG-", "")} at ${c.block}${c.bay} holds ${c.range[0]}–${c.range[1]}, may use ${c.allowed[0]}–${c.allowed[1]}, ${c.queue} queued`).join(" · ")}
        </div>
      )}
    </div>
  );
}

export function ExplainDrawer() {
  const jobId = useStore((s) => s.explainJob);
  const decisions = useStore((s) => s.explain);
  const error = useStore((s) => s.explainError);
  const job = useStore((s) => (s.explainJob ? s.jobs[s.explainJob] : undefined));
  if (!jobId) return null;
  return (
    <div className="drawer">
      <div className="drawer-head">
        <b>Why: {jobId}</b>
        {job && <span className="muted"> · {job.type} {job.container}{job.reefer ? " ❄" : ""} · {job.state}{job.crane ? ` on ${job.crane}` : ""}</span>}
        <span className="muted small"> · cost terms are score points (1 = a late truck minute; a relocation = 2)</span>
        <button className="btn small right" onClick={() => useStore.getState().setUi({ explainJob: null, explain: null, focusJobs: [] })}>close ✕</button>
      </div>
      {error && <div className="inline-error">{error}</div>}
      {!decisions && !error && <div className="muted">loading…</div>}
      <div className="decisions">
        {decisions?.slice().reverse().map((d) => <DecisionView key={d.decision_id} d={d} />)}
      </div>
    </div>
  );
}
