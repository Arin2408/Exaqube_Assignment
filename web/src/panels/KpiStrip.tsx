import { useStore } from "../store/store";
import { useTick } from "../lib/tick";
import { hhmm } from "../lib/format";

function Kpi({ label, value, tone, title }: { label: string; value: string; tone?: "ok" | "warn" | "bad"; title?: string }) {
  return (
    <div className={`kpi ${tone ?? ""}`} title={title}>
      <div className="kpi-value">{value}</div>
      <div className="kpi-label">{label}</div>
    </div>
  );
}

export function KpiStrip() {
  const k = useStore((s) => s.kpis);
  const connected = useStore((s) => s.connected);
  const scenario = useStore((s) => s.scenario);
  const now = useTick((s) => s.now);
  if (!k) return <div className="kpis">Waiting for the allocator…</div>;
  const p99 = k.latency_ms.p99;
  const sla = k.trucks_in_sla_pct;
  const simConnected = k.connected !== false;
  return (
    <div className="kpis">
      <Kpi label="cost (live est.)" value={k.cost.toFixed(0)} title="truck min late + 5×vessel min late + 2×relocations + 50×rejections"
           tone={k.rejections > 0 ? "bad" : undefined} />
      <Kpi label="trucks in SLA" value={`${sla.toFixed(1)}%`} tone={sla >= 98 ? "ok" : sla >= 90 ? "warn" : "bad"} />
      <Kpi label="late vessel min" value={k.v_late_min.toFixed(1)} tone={k.v_late_min > 0 ? "bad" : "ok"} />
      <Kpi label="late truck min" value={k.t_late_min.toFixed(1)} tone={k.t_late_min > 0 ? "warn" : "ok"} />
      <Kpi label="relocations" value={String(k.relocations)} />
      <Kpi label="crane util." value={`${k.utilisation_pct.toFixed(0)}%`} />
      <Kpi label="p99 decision" value={p99 == null ? "–" : `${p99.toFixed(1)} ms`} tone={p99 == null ? undefined : p99 < 200 ? "ok" : "bad"} />
      <Kpi label="rejected cmds" value={String(k.rejections)} tone={k.rejections ? "bad" : "ok"} />
      <Kpi label="open / blocked" value={`${k.open_jobs} / ${k.ops.blocked_jobs ?? 0}`} tone={(k.ops.blocked_jobs ?? 0) > 0 ? "warn" : undefined} />
      <div className="kpi-spacer" />
      <div className="clock">
        <div className="kpi-value">{hhmm(now || k.sim_time)}</div>
        <div className="kpi-label">
          {scenario} ·{" "}
          <span className={connected && simConnected ? "dot ok" : "dot bad"} />
          {!connected ? "console offline" : !simConnected ? "sim reconnecting" : k.complete ? "run complete" : "live"}
        </div>
      </div>
      {k.final && <Kpi label="final cost (simulator)" value={String(k.final.cost)} tone="ok" />}
    </div>
  );
}
