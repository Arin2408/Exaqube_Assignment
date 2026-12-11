import { useStore } from "../store/store";
import { useTick } from "../lib/tick";
import { countdown, hhmm } from "../lib/format";

/** A crane breakdown must be impossible to miss: sticky red banner + the jobs it hits. */
export function AlertBanner() {
  const all = useStore((s) => s.alerts);
  const alerts = all.filter((a) => a.active);
  const jobs = useStore((s) => s.jobs);
  const now = useTick((s) => s.now);
  if (!alerts.length) return null;
  return (
    <div className="alerts">
      {alerts.map((a) => {
        const ids = a.jobs_at_risk.map((j) => j.job_id);
        const blocked = a.jobs_at_risk.filter((j) => jobs[j.job_id]?.state === "BLOCKED").length;
        return (
          <div key={a.id} className="alert">
            <span className="alert-icon">⚠</span>
            <b>{a.crane} DOWN</b>&nbsp;at block {a.block} bay {a.bay} since {hhmm(a.sim_time)}
            {a.est_up_at ? <> · back in ~{countdown(a.est_up_at - now)}</> : <> · repair time unknown</>}
            &nbsp;· it still blocks the rail ·&nbsp;
            <b>{ids.length} job{ids.length === 1 ? "" : "s"} returned</b>
            {ids.length > 0 && <> (replanned in {a.replan_ms.toFixed(1)} ms{blocked ? `, ${blocked} blocked` : ""})</>}
            <span className="alert-jobs">
              {a.jobs_at_risk.slice(0, 8).map((j) => {
                const live = jobs[j.job_id];
                const to = live?.crane ?? (live?.state === "BLOCKED" ? "BLOCKED" : live ? "pool" : "done");
                return (
                  <span key={j.job_id} className={`chip ${to === "BLOCKED" ? "bad" : ""}`}>
                    {j.job_id} → {to}
                  </span>
                );
              })}
            </span>
            {ids.length > 0 && (
              <button className="btn small" onClick={() => useStore.getState().setUi({ focusJobs: ids })}>
                show on yard
              </button>
            )}
          </div>
        );
      })}
    </div>
  );
}
