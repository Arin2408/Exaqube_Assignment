import { useStore } from "../store/store";
import { useTick } from "../lib/tick";
import { craneName, dueText, hhmm, JOB_ICON, JOB_LABEL, plainReasons, riskOf, slotLabel } from "../lib/format";
import { Icon } from "../lib/icons";
import type { Candidate, Decision } from "../types/protocol";

/** What each score term means, in words. Every term is in penalty points (lower is better). */
const TERM: Record<string, { name: string; better: string }> = {
  lateness: { name: "lateness", better: "Less lateness for this job and the jobs queued behind it" },
  eta: { name: "finish time", better: "Gets the job done sooner" },
  reloc: { name: "box shuffles", better: "Fewer boxes to move out of the way" },
  placement: { name: "stack choice", better: "Better stack: the box won't sit on one that leaves earlier" },
  travel: { name: "driving", better: "Shorter drive for the crane" },
  reach: { name: "area claimed", better: "Claims less of the rail, so the other crane keeps room to work" },
  balance: { name: "workload", better: "Gives the work to a less busy crane" },
  hint: { name: "suggested block", better: "Matches the block the request suggested" },
  reorder: { name: "queue jumping", better: "No need to reshuffle the crane's queue" },
};
const TERMS = Object.keys(TERM);

const TRIGGER: Record<string, string> = {
  JOB_REQUEST: "Job arrived",
  RETRY: "Tried again",
  CRANE_DOWN: "A crane broke down",
  CRANE_UP: "A crane was repaired",
  REJECTED: "Simulator refused the last plan",
  JOB_FAILED: "Previous attempt failed",
  OVERRIDE: "You changed the plan",
  UNASSIGNED: "Handed over from a busier crane",
  RECONNECT: "Connection restored",
  SNAPSHOT: "Start of run",
};

const sameOption = (a: Candidate, b: Candidate) =>
  a.crane === b.crane && slotLabel(a.slot) === slotLabel(b.slot) && a.position === b.position;

/** The 1–3 terms where the chosen option beat the runner-up by the most. */
function whyItWon(chosen: Candidate, others: Candidate[]): string[] {
  const runner = others.find((c) => !sameOption(c, chosen));
  if (!runner) return ["It was the only safe option"];
  const gains = TERMS.map((t) => [t, (runner.breakdown[t] ?? 0) - (chosen.breakdown[t] ?? 0)] as const)
    .filter(([, g]) => g > 0.05)
    .sort((a, b) => b[1] - a[1])
    .slice(0, 3);
  if (!gains.length) return [`Slightly better overall score than ${craneName(runner.crane)}`];
  return gains.map(([t, g]) => `${TERM[t].better} (${g.toFixed(1)} pts better than ${craneName(runner.crane)})`);
}

function positionText(p: number | "append") {
  return p === "append" ? "at the end of its queue" : `as job #${p} in its queue`;
}

function DecisionView({ d }: { d: Decision }) {
  const chosen = "blocked" in d.chosen && d.chosen.blocked !== undefined ? null : (d.chosen as Candidate);
  const max = Math.max(...d.candidates.map((c) => c.cost), 1);
  return (
    <>
      {chosen ? (
        <div className="verdict ok">
          <div className="big"><Icon name="check" size={18} className="ok" />{craneName(chosen.crane)} will do this job</div>
          <div className="muted small" style={{ marginTop: 3 }}>
            {chosen.slot ? <>Box goes to stack <b>{slotLabel(chosen.slot)}</b>, </> : null}
            {positionText(chosen.position)}
            {chosen.digahead?.length ? <>. {chosen.digahead.length} box(es) will be moved aside first</> : null}.
          </div>
          <div className="section-title" style={{ marginTop: 12 }}>Why this crane</div>
          <ul className="reasons">{whyItWon(chosen, d.candidates).map((r, i) => <li key={i}>{r}</li>)}</ul>
        </div>
      ) : (
        <div className="verdict blocked">
          <div className="big"><Icon name="wait" size={18} className="warn" />No crane can take it yet</div>
          <ul className="reasons">{plainReasons("blocked" in d.chosen ? d.chosen.blocked : "").map((r, i) => <li key={i}>{r}</li>)}</ul>
          <div className="note" style={{ marginTop: 6 }}>It is retried automatically whenever a crane finishes, gets repaired or moves.</div>
        </div>
      )}

      {d.candidates.length > 0 && (
        <div>
          <div className="section-title">Options compared · lower score is better</div>
          {d.candidates.map((c, i) => {
            const isChosen = !!chosen && sameOption(c, chosen);
            return (
              <div key={i} className={`option ${isChosen ? "chosen" : ""}`}>
                <span className="rank">{isChosen ? <Icon name="check" size={12} /> : i + 1}</span>
                <span className="opt-name">{craneName(c.crane)}{c.slot ? ` → ${slotLabel(c.slot)}` : ""}</span>
                <span className="opt-cost">{c.cost.toFixed(1)}</span>
                <div className={`bar ${isChosen ? "lime" : ""}`}><i style={{ width: `${(c.cost / max) * 100}%` }} /></div>
                <span className="opt-meta">{positionText(c.position)}</span>
              </div>
            );
          })}
        </div>
      )}

      {d.excluded.length > 0 && (
        <div>
          <div className="section-title">Ruled out</div>
          <ul className="ruled">
            {d.excluded.map((e, i) => <li key={i}><Icon name="x" size={13} /><span><b>{e.option.replace(/RTG-/g, "Crane ")}</b>: {plainReasons(e.reason).join(" ")}</span></li>)}
          </ul>
        </div>
      )}

      {d.candidates.length > 0 && (
        <details className="details">
          <summary>Show score details</summary>
          <table className="cands">
            <thead><tr><th>option</th><th>total</th>{TERMS.map((t) => <th key={t} title={TERM[t].better}>{TERM[t].name}</th>)}</tr></thead>
            <tbody>
              {d.candidates.map((c, i) => (
                <tr key={i}>
                  <td>{c.crane.replace("RTG-", "")}</td>
                  <td><b>{c.cost.toFixed(2)}</b></td>
                  {TERMS.map((t) => <td key={t} className="muted">{c.breakdown[t] ? c.breakdown[t].toFixed(2) : ""}</td>)}
                </tr>
              ))}
            </tbody>
          </table>
          <div className="note" style={{ marginTop: 6 }}>1 point = 1 truck minute late. A ship minute late = 5, a box shuffle = 2.</div>
        </details>
      )}
      <div className="note">Decided in {d.latency_ms.toFixed(1)} ms at {hhmm(d.sim_time)} · reason: {TRIGGER[d.trigger] ?? d.trigger}</div>
    </>
  );
}

export function ExplainDrawer() {
  const jobId = useStore((s) => s.explainJob);
  const decisions = useStore((s) => s.explain);
  const error = useStore((s) => s.explainError);
  const job = useStore((s) => (s.explainJob ? s.jobs[s.explainJob] : undefined));
  const now = useTick((s) => s.now);
  if (!jobId) return null;
  const close = () => useStore.getState().setUi({ explainJob: null, explain: null, focusJobs: [] });
  const latest = decisions?.length ? decisions[decisions.length - 1] : null;
  const older = decisions ? decisions.slice(0, -1).reverse() : [];
  const risk = job ? riskOf(job.deadline, job.eta, now) : "UNKNOWN";
  return (
    <>
      <div className="scrim" onClick={close} />
      <aside className="panel">
        <div className="panel-head">
          <div className="job-summary grow">
            {job && <span className={`job-ico ${JOB_ICON[job.type]}`}><Icon name={JOB_ICON[job.type]} size={20} /></span>}
            <div>
              <h2>{job ? JOB_LABEL[job.type] : "Job"} · {jobId}</h2>
              {job && (
                <div className="row small" style={{ marginTop: 4 }}>
                  <span className="muted">Container {job.container}{job.reefer ? " (refrigerated)" : ""}</span>
                  <span className={`due ${job.state === "STARTED" ? "started" : risk}`}>{job.state === "STARTED" ? "In progress" : dueText(job.deadline - now)}</span>
                </div>
              )}
            </div>
          </div>
          <button className="icon-btn" onClick={close} aria-label="close"><Icon name="x" size={18} /></button>
        </div>
        <div className="panel-body">
          {error && <div className="inline-error">{error}</div>}
          {!decisions && !error && <div className="muted">Loading the decision…</div>}
          {decisions && !latest && <div className="muted">No decision recorded for this job yet.</div>}
          {latest && <DecisionView d={latest} />}
          {older.length > 0 && (
            <div className="history">
              <div className="section-title">Earlier decisions for this job</div>
              {older.map((d) => {
                const c = "blocked" in d.chosen && d.chosen.blocked !== undefined ? null : (d.chosen as Candidate);
                return (
                  <div key={d.decision_id} className="history-item">
                    {hhmm(d.sim_time)} · {TRIGGER[d.trigger] ?? d.trigger}: {c ? `${craneName(c.crane)}` : "no crane could take it"}
                  </div>
                );
              })}
            </div>
          )}
        </div>
      </aside>
    </>
  );
}
