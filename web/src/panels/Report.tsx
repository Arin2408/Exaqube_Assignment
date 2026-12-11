import { useEffect, useState } from "react";
import { useStore } from "../store/store";
import { fetchReport } from "../api/rest";
import { craneName, fmtInt, hhmm, JOB_LABEL, reasonShort } from "../lib/format";
import { explain } from "../lib/actions";
import { Icon } from "../lib/icons";
import { craneColor } from "../yard/draw";
import type { RunReport } from "../types/protocol";
import { Breakdown, ScoreChart, vsBaseline } from "./ScoreDetails";

function Stat({ label, value, unit, sub, tone }: { label: string; value: string; unit?: string; sub?: string; tone?: string }) {
  return (
    <div className={`kpi ${tone ?? ""}`}>
      <div className="kpi-top">{label}</div>
      <div className="kpi-value">{value}{unit && <small>{unit}</small>}</div>
      {sub && <div className="kpi-hint">{sub}</div>}
    </div>
  );
}

function verdict(r: RunReport): string {
  const parts: string[] = [];
  if (r.points.trucks === 0 && r.points.ships === 0) parts.push("Every truck and ship was served on time");
  else parts.push(`Lateness cost ${fmtInt(r.points.trucks + r.points.ships)} points`);
  parts.push(r.components.rejected_commands ? `${r.components.rejected_commands} command(s) were refused` : "no command was ever refused");
  return `${r.final ? "" : "So far: "}${parts.join(", and ")}. ${r.points.shuffles ? `Box shuffles account for ${fmtInt(r.points.shuffles)} of the ${fmtInt(r.cost)} points.` : ""}`;
}

export function Report() {
  const open = useStore((s) => s.reportOpen);
  const [r, setR] = useState<RunReport | null>(null);
  const [err, setErr] = useState<string | null>(null);
  // No REST polling: refresh when the /live socket brings news (a new score sample, every
  // 5 sim-minutes, or the run finishing).
  const samples = useStore((s) => s.history.length);
  const done = useStore((s) => !!s.kpis?.complete);
  useEffect(() => {
    if (!open) return;
    let live = true;
    fetchReport().then((x) => { if (live) { setR(x); setErr(null); } }).catch((e) => live && setErr(String(e)));
    return () => { live = false; };
  }, [open, samples, done]);
  if (!open) return null;
  const close = () => useStore.getState().setUi({ reportOpen: false });
  const b = r?.baseline ?? null;
  const cmp = r ? vsBaseline(r.cost, b, r.final) : null;
  const maxJobs = r ? Math.max(1, ...r.cranes.map((c) => c.jobs_done)) : 1;
  const hasTravel = !!r?.cranes.some((c) => c.travel_bays != null);
  return (
    <div className="report">
      <div className="report-inner">
        <div className="report-head">
          <div className="logo"><Icon name="score" size={20} /></div>
          <div className="grow">
            <h1>Run report</h1>
            <div className="muted">
              Scenario <b>{r?.scenario ?? "…"}</b> · seed {r?.seed ?? "…"} · {r ? (r.final ? "final, scored by the simulator" : `so far (${hhmm(r.sim_time)}), live estimate`) : "loading"}
            </div>
          </div>
          <button className="btn" onClick={() => window.print()}><Icon name="box" size={14} />Print / save PDF</button>
          <button className="btn ghost" onClick={close}><Icon name="x" size={14} />Close</button>
        </div>
        {err && <div className="inline-error">Couldn't load the report: {err}</div>}
        {!r ? <div className="muted">Loading…</div> : (
          <>
            <div className="hero">
              <div className="hero-score">
                <div className="muted small">Penalty score · lower is better</div>
                <div className="hero-num num">{fmtInt(r.cost)}</div>
                {cmp && <div className={`cmp ${r.final && b && b.cost > r.cost ? "good" : ""}`}>{cmp}</div>}
                {b && r.final && (
                  <div className="vs-bars">
                    <div><span>This allocator</span><div className="bar lime"><i style={{ width: `${Math.max(1.5, (r.cost / Math.max(r.cost, b.cost)) * 100)}%` }} /></div><b className="num">{fmtInt(r.cost)}</b></div>
                    <div><span>Baseline</span><div className="bar"><i style={{ width: `${(b.cost / Math.max(r.cost, b.cost)) * 100}%` }} /></div><b className="num">{fmtInt(b.cost)}</b></div>
                  </div>
                )}
                <p className="verdict-text">{verdict(r)}</p>
              </div>
              <div className="hero-stats">
                <Stat label="Trucks served on time" value={(r.trucks_in_sla_pct ?? 100).toFixed(1)} unit="%"
                      sub={b?.trucks_within_sla_pct != null ? `baseline ${b.trucks_within_sla_pct}%` : "within 30 minutes"}
                      tone={(r.trucks_in_sla_pct ?? 100) >= 98 ? "good" : "warn"} />
                <Stat label="Average truck visit" value={r.avg_truck_turn_min != null ? r.avg_truck_turn_min.toFixed(1) : "–"} unit="min"
                      sub={b?.avg_truck_turn_min != null ? `baseline ${b.avg_truck_turn_min} min` : "arrival to done"} />
                <Stat label="Jobs completed" value={`${r.jobs_done}/${r.jobs_total}`}
                      sub={b?.jobs_done != null ? `baseline ${b.jobs_done}/${b.jobs_total}` : undefined}
                      tone={r.jobs_done === r.jobs_total ? "good" : "warn"} />
                <Stat label="Decision time (99%)" value={r.latency_ms.p99 != null ? r.latency_ms.p99.toFixed(0) : "–"} unit="ms"
                      sub={`median ${r.latency_ms.p50 ?? "–"} ms · ${fmtInt(r.decisions)} decisions`} />
              </div>
            </div>

            <div className="report-grid">
              <section className="card pad">
                <h2>Where the points came from</h2>
                <Breakdown parts={{ truckMin: r.components.truck_minutes_late, shipMin: r.components.vessel_minutes_late,
                                    shuffles: r.components.relocations, rejected: r.components.rejected_commands }} total={r.cost} />
                <div className="note" style={{ marginTop: 8 }}>
                  Of the {r.components.relocations} shuffles, {r.our_relocations} were planned ahead by the allocator to keep
                  pickups quick and {r.auto_digs} were made automatically while digging a box out.
                </div>
              </section>
              <section className="card pad">
                <h2>Score over the run</h2>
                <ScoreChart history={r.history} now={r.sim_time} cost={r.cost} baseline={b} height={190} />
                <div className="note">The green line is this allocator's running total. The dashed line is where the baseline finished on the same work.</div>
              </section>
            </div>

            <section className="card pad">
              <h2>Cranes</h2>
              <table className="rtable">
                <thead><tr><th>Crane</th><th>Jobs done</th><th className="r">Busy</th>{hasTravel && <th className="r">Distance driven</th>}<th className="r">Finished late</th></tr></thead>
                <tbody>
                  {r.cranes.map((c) => (
                    <tr key={c.id}>
                      <td><span className="crane-dot" style={{ background: craneColor(c.id), display: "inline-block", marginRight: 8 }} />{craneName(c.id)}</td>
                      <td><div className="row"><div className="bar grow"><i style={{ width: `${(c.jobs_done / maxJobs) * 100}%` }} /></div><b className="num" style={{ minWidth: 32, textAlign: "right" }}>{c.jobs_done}</b></div></td>
                      <td className="r num">{c.busy_pct != null ? `${c.busy_pct.toFixed(0)}%` : "–"}</td>
                      {hasTravel && <td className="r num">{c.travel_bays != null ? `${fmtInt(c.travel_bays)} bays` : "–"}</td>}
                      <td className={`r num ${c.late ? "red" : ""}`}>{c.late}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </section>

            <div className="report-grid">
              <section className="card pad">
                <h2>Breakdowns</h2>
                {r.breakdowns.length === 0 ? <div className="note">No crane broke down in this run.</div> : (
                  <ul className="rlist">
                    {r.breakdowns.map((x, i) => (
                      <li key={i}>
                        <span className="feed-ico t-red"><Icon name="alert" size={13} /></span>
                        <div>
                          <b>{craneName(x.crane)}</b> broke down at {hhmm(x.t)} (block {x.block}, bay {x.bay}).
                          <div className="muted small">
                            {x.jobs ? `${x.moved} of ${x.jobs} queued job(s) moved to another crane in ${x.replan_ms} ms; the rest waited for the repair.` : "It had no queued jobs."}
                            {x.active ? " Still down at the end." : " Repaired."}
                          </div>
                        </div>
                      </li>
                    ))}
                  </ul>
                )}
              </section>
              <section className="card pad">
                <h2>Closest calls</h2>
                <div className="note" style={{ marginBottom: 8 }}>Decisions where the runner-up was almost as good. Click one to see the full reasoning.</div>
                {r.close_calls.length === 0 ? <div className="note">None recorded.</div> : (
                  <ul className="rlist">
                    {r.close_calls.map((d) => (
                      <li key={d.decision_id} className="click" onClick={() => { useStore.getState().setUi({ reportOpen: false }); explain(d.job_id); }}>
                        <span className="feed-ico t-blue"><Icon name="info" size={13} /></span>
                        <div>
                          {d.type ? JOB_LABEL[d.type] : "Job"} <b>{d.job_id}</b> at {hhmm(d.t)}: <b>{craneName(d.crane)}</b> beat {d.runner ? craneName(d.runner) : "the alternative"} by {d.margin?.toFixed(2)} pts
                          <div className="muted small">main reason: {reasonShort(d.reason)}</div>
                        </div>
                      </li>
                    ))}
                  </ul>
                )}
              </section>
            </div>

            <section className="card pad">
              <h2>Late jobs</h2>
              {r.late_jobs_total === 0 ? <div className="note">No job finished late.</div> : (
                <>
                  <table className="rtable">
                    <thead><tr><th>Job</th><th>Type</th><th>Crane</th><th className="r">Late by</th><th className="r">Points</th></tr></thead>
                    <tbody>
                      {r.late_jobs.map((j) => (
                        <tr key={j.job} className="click" onClick={() => { useStore.getState().setUi({ reportOpen: false }); explain(j.job); }}>
                          <td><b>{j.job}</b></td><td>{JOB_LABEL[j.type]}</td><td>{j.crane ? craneName(j.crane) : "–"}</td>
                          <td className="r num">{j.late_min.toFixed(0)} min</td><td className="r num red">{j.points.toFixed(0)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                  {r.late_jobs_total > r.late_jobs.length && <div className="note">…and {r.late_jobs_total - r.late_jobs.length} more.</div>}
                </>
              )}
            </section>

            <div className="note" style={{ textAlign: "center", margin: "10px 0 4px" }}>
              Score = truck minutes late + 5 × ship minutes late + 2 × box shuffles + 50 × refused commands.
              {r.reconnects ? ` The connection dropped ${r.reconnects} time(s) and was resumed without losing events.` : ""}
            </div>
          </>
        )}
      </div>
    </div>
  );
}
