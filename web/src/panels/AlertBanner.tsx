import { useStore } from "../store/store";
import { useTick } from "../lib/tick";
import { countdown, craneName, hhmm } from "../lib/format";
import { Icon } from "../lib/icons";

/** A crane breakdown must be impossible to miss: a red card that says what happened and what we did. */
export function AlertBanner() {
  const all = useStore((s) => s.alerts);
  const alerts = all.filter((a) => a.active);
  const jobs = useStore((s) => s.jobs);
  const now = useTick((s) => s.now);
  if (!alerts.length) return null;
  return (
    <>
      {alerts.map((a) => {
        const ids = a.jobs_at_risk.map((j) => j.job_id);
        const blocked = a.jobs_at_risk.filter((j) => jobs[j.job_id]?.state === "BLOCKED").length;
        return (
          <div key={a.id} className="alert">
            <span className="alert-ico"><Icon name="alert" size={18} /></span>
            <div className="grow">
              <div className="alert-title">{craneName(a.crane)} has broken down</div>
              <div className="alert-body">
                Stopped at block {a.block}, bay {a.bay} since {hhmm(a.sim_time)}
                {a.est_up_at ? <>, expected back in about <b>{countdown(a.est_up_at - now)}</b></> : <>, repair time unknown</>}.
                It still blocks the rail, so the other crane in this block can't pass it.{" "}
                {ids.length > 0
                  ? <>Its <b>{ids.length}</b> job{ids.length === 1 ? " was" : "s were"} re-planned in {a.replan_ms.toFixed(1)} ms{blocked ? `; ${blocked} must wait for the repair` : ""}.</>
                  : <>It had no queued jobs.</>}
              </div>
              {ids.length > 0 && (
                <div className="alert-jobs">
                  {a.jobs_at_risk.slice(0, 10).map((j) => {
                    const live = jobs[j.job_id];
                    const waiting = live?.state === "BLOCKED";
                    const to = live?.crane ? craneName(live.crane) : waiting ? "waiting for repair" : live ? "re-planning" : "done";
                    return <span key={j.job_id} className={`tag ${waiting ? "bad" : "ok"}`}>{j.job_id} → {to}</span>;
                  })}
                </div>
              )}
            </div>
            {ids.length > 0 && (
              <button className="btn" onClick={() => useStore.getState().setUi({ focusJobs: ids })}>
                <Icon name="eye" size={14} />Show on map
              </button>
            )}
          </div>
        );
      })}
    </>
  );
}
