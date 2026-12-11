import { useStore } from "../store/store";
import { useTick } from "../lib/tick";
import { hhmm } from "../lib/format";
import { Icon, type IconName } from "../lib/icons";
import { useHelp } from "./HelpGuide";
import { ScorePopover } from "./ScoreDetails";
import { NewRunButton, useNewRun } from "./NewRun";

type Tone = "good" | "warn" | "bad" | undefined;

function Kpi({ icon, label, value, unit, hint, tone, bar, title, onClick }: {
  icon: IconName; label: string; value: string; unit?: string; hint: string; tone?: Tone;
  bar?: { pct: number; cls: string }; title?: string; onClick?: () => void;
}) {
  return (
    <div className={`kpi ${tone ?? ""} ${onClick ? "clickable" : ""}`} title={title} onClick={onClick}>
      <div className="kpi-top"><span className="kpi-ico"><Icon name={icon} size={13} /></span>{label}</div>
      <div className="kpi-value">{value}{unit && <small>{unit}</small>}</div>
      {bar ? <div className={`bar ${bar.cls}`}><i style={{ width: `${Math.max(2, Math.min(100, bar.pct))}%` }} /></div>
           : <div className="kpi-hint">{hint}</div>}
    </div>
  );
}

/** Page title on the left, live status chips on the right. */
export function Header() {
  const k = useStore((s) => s.kpis);
  const connected = useStore((s) => s.connected);
  const scenario = useStore((s) => s.scenario);
  const speed = useStore((s) => s.speed);
  const now = useTick((s) => s.now);
  const openHelp = useHelp((s) => s.open);
  const simUp = k?.connected !== false;
  const waiting = k?.started === false;
  const status = !connected ? "Console offline" : k?.complete ? "Run finished" : waiting ? "No run yet · click New run"
    : !simUp ? "Reconnecting to simulator" : "Live";
  return (
    <div className="header">
      <div className="title">
        <h1>Yard Operations</h1>
        <div className="sub">Real-time crane allocation · cranes are assigned automatically, you can step in at any time</div>
      </div>
      <div className="chips">
        <span className="pill"><span className={`live-dot ${!connected ? "off" : k?.complete || waiting ? "done" : !simUp ? "off" : ""}`} />{status}</span>
        <span className="pill" title="simulated time of day"><Icon name="clock" size={13} /><b className="num">{hhmm(now || k?.sim_time || 0)}</b></span>
        {scenario && <span className="pill">Scenario <b>{scenario}</b></span>}
        <span className="pill" title="simulated seconds per real second"><b>{speed}×</b> speed</span>
        <button className="pill btn-pill" onClick={openHelp}><Icon name="help" size={14} />How it works</button>
        <NewRunButton />
      </div>
    </div>
  );
}

/** Once a run ends the allocator stops connecting; say so instead of looking stuck. */
export function RunFinished() {
  const k = useStore((s) => s.kpis);
  if (!k?.complete) return null;
  return (
    <div className="overrides" style={{ borderColor: "rgba(198,241,107,.35)", background: "rgba(198,241,107,.06)" }}>
      <span className="lbl" style={{ color: "var(--lime)" }}><Icon name="check" size={13} />This run has finished</span>
      <span className="small" style={{ color: "var(--text2)" }}>
        Final score {(k.final?.cost ?? k.cost).toFixed(0)}. Cranes are idle because the simulation is over.
        Start another one with the button, any scenario and seed.
      </span>
      <div className="row" style={{ marginLeft: "auto" }}>
        <button className="btn" onClick={() => useStore.getState().setUi({ reportOpen: true })}>
          <Icon name="score" size={14} />View run report
        </button>
        <button className="btn primary" onClick={() => useNewRun.getState().show()}>
          <Icon name="play" size={13} />Start a new run
        </button>
      </div>
    </div>
  );
}

export function KpiCards() {
  const k = useStore((s) => s.kpis);
  if (!k) return <div className="kpis"><div className="kpi"><div className="kpi-hint">Waiting for the allocator…</div></div></div>;
  const pop = <ScorePopover />;
  const sla = k.trucks_in_sla_pct;
  const p99 = k.latency_ms.p99;
  const blocked = k.ops.blocked_jobs ?? 0;
  return (
    <div className="kpis">
      {pop}
      <Kpi icon="score" label={k.final ? "Final score" : "Penalty score"} value={(k.final?.cost ?? k.cost).toFixed(0)}
           hint="Lower is better · click for details" tone={k.rejections > 0 ? "bad" : undefined}
           title="Click to see where the points come from"
           onClick={() => useStore.getState().setUi({ scoreOpen: !useStore.getState().scoreOpen })} />
      <Kpi icon="truck" label="Trucks served on time" value={sla.toFixed(1)} unit="%" hint=""
           tone={sla >= 98 ? "good" : sla >= 90 ? "warn" : "bad"}
           bar={{ pct: sla, cls: sla >= 98 ? "lime" : sla >= 90 ? "amber" : "red" }}
           title="Share of trucks handled within 30 minutes of arriving" />
      <Kpi icon="ship" label="Ship delay" value={k.v_late_min.toFixed(0)} unit="min" tone={k.v_late_min > 0 ? "bad" : "good"}
           hint={k.v_late_min > 0 ? "Ship work finished late" : "No ship is waiting on us"}
           title={`Truck lateness: ${k.t_late_min.toFixed(0)} min`} />
      <Kpi icon="shuffle" label="Box shuffles" value={String(k.relocations)} hint="Boxes moved to reach another"
           title="Relocations: moving a box out of the way to reach the one below" />
      <Kpi icon="crane" label="Cranes busy" value={k.utilisation_pct.toFixed(0)} unit="%" hint=""
           bar={{ pct: k.utilisation_pct, cls: "" }} title="Share of crane time spent working" />
      <Kpi icon="gauge" label="Decision time" value={p99 == null ? "–" : p99.toFixed(0)} unit={p99 == null ? "" : "ms"}
           tone={p99 == null ? undefined : p99 < 200 ? "good" : "warn"}
           hint={blocked ? `${blocked} job${blocked > 1 ? "s" : ""} can't be reached yet` : `Target under 200 ms · ${k.rejections} rejected`}
           title="99th percentile: time from a job arriving to its crane being chosen. Jobs that no crane can reach keep counting." />
    </div>
  );
}
