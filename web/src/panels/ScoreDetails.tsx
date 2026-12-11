import { useStore } from "../store/store";
import { fmtInt, hhmm } from "../lib/format";
import { Icon } from "../lib/icons";
import type { Baseline, HistoryPoint } from "../types/protocol";

export interface Points { trucks: number; ships: number; shuffles: number; rejected: number }
export interface Parts { truckMin: number; shipMin: number; shuffles: number; rejected: number }

/** The four parts of the simulator's score, each as "amount × weight = points" with a bar. */
export function Breakdown({ parts, total }: { parts: Parts; total: number }) {
  const rows = [
    { icon: "truck" as const, label: "Late trucks", amount: `${parts.truckMin.toFixed(0)} min`, w: 1, pts: parts.truckMin },
    { icon: "ship" as const, label: "Late ships", amount: `${parts.shipMin.toFixed(0)} min`, w: 5, pts: 5 * parts.shipMin },
    { icon: "shuffle" as const, label: "Box shuffles", amount: `${parts.shuffles}`, w: 2, pts: 2 * parts.shuffles },
    { icon: "x" as const, label: "Rejected commands", amount: `${parts.rejected}`, w: 50, pts: 50 * parts.rejected },
  ];
  const max = Math.max(1, ...rows.map((r) => r.pts));
  return (
    <div className="breakdown">
      {rows.map((r) => (
        <div key={r.label} className={`bd-row ${r.pts === 0 ? "zero" : ""}`}>
          <span className="bd-ico"><Icon name={r.icon} size={13} /></span>
          <span className="bd-label">{r.label}</span>
          <span className="bd-calc num">{r.amount} × {r.w}</span>
          <span className="bd-pts num">{fmtInt(r.pts)}</span>
          <div className="bar"><i style={{ width: `${(r.pts / max) * 100}%` }} /></div>
        </div>
      ))}
      <div className="bd-total"><span>Total penalty score</span><b className="num">{fmtInt(total)}</b></div>
    </div>
  );
}

/** Score over time (SVG), with the baseline's final score as a dashed line if we have it. */
export function ScoreChart({ history, now, cost, baseline, height = 150 }: {
  history: HistoryPoint[]; now: number; cost: number; baseline: Baseline | null; height?: number;
}) {
  const pts = [...history.map((p) => [p.t, p.cost] as const)];
  if (!pts.length || pts[pts.length - 1][0] < now) pts.push([now, cost]);
  if (pts[0][0] > 0) pts.unshift([0, 0]);
  const W = 600, H = height, L = 44, R = 12, T = 12, B = 22;
  const tMax = Math.max(3600, pts[pts.length - 1][0]);
  const yMax = Math.max(10, ...pts.map((p) => p[1]), baseline ? baseline.cost : 0) * 1.12;
  const x = (t: number) => L + (t / tMax) * (W - L - R);
  const y = (v: number) => T + (1 - v / yMax) * (H - T - B);
  const line = pts.map((p, i) => `${i ? "L" : "M"}${x(p[0]).toFixed(1)},${y(p[1]).toFixed(1)}`).join(" ");
  const area = `${line} L${x(pts[pts.length - 1][0]).toFixed(1)},${y(0)} L${x(pts[0][0])},${y(0)} Z`;
  const ticksY = [0, 0.5, 1].map((f) => f * yMax / 1.12);
  const hours = Math.floor(tMax / 3600);
  const ticksX = Array.from({ length: hours + 1 }, (_, h) => h * 3600).filter((_, i, a) => a.length <= 9 || i % 2 === 0);
  const last = pts[pts.length - 1];
  return (
    <svg className="chart" viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" role="img"
         aria-label="Penalty score over the run">
      <defs>
        <linearGradient id="scorefill" x1="0" x2="0" y1="0" y2="1">
          <stop offset="0" stopColor="#c6f16b" stopOpacity="0.28" />
          <stop offset="1" stopColor="#c6f16b" stopOpacity="0" />
        </linearGradient>
      </defs>
      {ticksY.map((v) => (
        <g key={v}>
          <line x1={L} x2={W - R} y1={y(v)} y2={y(v)} stroke="#2a2c31" />
          <text x={L - 6} y={y(v) + 3} textAnchor="end" className="ax">{fmtInt(v)}</text>
        </g>
      ))}
      {ticksX.map((t) => <text key={t} x={x(t)} y={H - 6} textAnchor="middle" className="ax">{hhmm(t)}</text>)}
      {baseline && (
        <g>
          <line x1={L} x2={W - R} y1={y(baseline.cost)} y2={y(baseline.cost)} stroke="#ff9a3c" strokeDasharray="5 4" strokeWidth={1.5} />
          <text x={W - R - 4} y={y(baseline.cost) - 5} textAnchor="end" className="ax" fill="#ff9a3c">
            baseline final {fmtInt(baseline.cost)}
          </text>
        </g>
      )}
      <path d={area} fill="url(#scorefill)" />
      <path d={line} fill="none" stroke="#c6f16b" strokeWidth={2} vectorEffect="non-scaling-stroke" />
      <circle cx={x(last[0])} cy={y(last[1])} r={4} fill="#c6f16b" />
    </svg>
  );
}

export function vsBaseline(cost: number, b: Baseline | null, final = true): string | null {
  if (!b) return null;
  // a running total vs the baseline's *final* score is not a fair ratio
  if (!final) return `The baseline finished this same work with ${fmtInt(b.cost)} points. Ours so far: ${fmtInt(cost)}.`;
  if (cost <= 0) return `Baseline scored ${fmtInt(b.cost)} on the same work`;
  const r = b.cost / cost;
  return r >= 1.05 ? `${r.toFixed(1)}× lower than the baseline (${fmtInt(b.cost)})`
       : r <= 0.95 ? `${(1 / r).toFixed(1)}× higher than the baseline (${fmtInt(b.cost)})`
       : `about the same as the baseline (${fmtInt(b.cost)})`;
}

/** Click the score card: where the points come from, the score over time, and the baseline. */
export function ScorePopover() {
  const open = useStore((s) => s.scoreOpen);
  const k = useStore((s) => s.kpis);
  const history = useStore((s) => s.history);
  const baseline = useStore((s) => s.baseline);
  if (!open || !k) return null;
  const close = () => useStore.getState().setUi({ scoreOpen: false });
  const final = k.final;
  const comp = final?.components;
  const parts: Parts = comp
    ? { truckMin: comp.truck_minutes_late, shipMin: comp.vessel_minutes_late, shuffles: comp.relocations, rejected: comp.rejected_commands }
    : { truckMin: k.t_late_min, shipMin: k.v_late_min, shuffles: k.relocations, rejected: k.rejections };
  const total = final?.cost ?? k.cost;
  const cmp = vsBaseline(total, baseline, !!final);
  return (
    <>
      <div className="click-away" onClick={close} />
      <div className="score-pop">
        <div className="float-head">
          <Icon name="score" size={16} />
          <b>Where the points come from</b>
          <button className="icon-btn x" onClick={close}><Icon name="x" size={14} /></button>
        </div>
        <div className="note">Every penalty point is something that went worse than perfect. Lower is better.</div>
        <Breakdown parts={parts} total={total} />
        <div className="section-title" style={{ marginTop: 12 }}>Score over the run</div>
        <ScoreChart history={history} now={k.sim_time} cost={total} baseline={baseline} />
        <div className={`cmp ${final && baseline && baseline.cost > total ? "good" : ""}`}>
          {cmp ?? <>No baseline result for this scenario and seed yet. <code>scripts/run_all.sh</code> creates one.</>}
        </div>
        <div className="note">{final ? "Final score, measured by the simulator." : "Live estimate. The simulator's own score is final when the run ends."}</div>
      </div>
    </>
  );
}
