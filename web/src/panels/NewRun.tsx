import { useEffect, useState } from "react";
import { create } from "zustand";
import { useStore } from "../store/store";
import { fetchRun, startRun } from "../api/rest";
import { hhmm } from "../lib/format";
import { Icon } from "../lib/icons";
import type { RunInfo } from "../types/protocol";

export const useNewRun = create<{ open: boolean; show: () => void; hide: () => void }>((set) => ({
  open: false,
  show: () => set({ open: true }),
  hide: () => set({ open: false }),
}));

const SCENARIOS: Record<string, { title: string; length: string; minutes: number; what: string[] }> = {
  steady: { title: "Steady", length: "8 h", minutes: 8 * 60,
            what: ["300 truck jobs, spread through the day", "No ships, no breakdowns", "A calm day: good to see the basics"] },
  peak: { title: "Peak", length: "4 h", minutes: 4 * 60,
          what: ["200 truck jobs with a rush hour", "250 ship jobs (ship lateness costs 5×)", "The busiest scenario"] },
  chaos: { title: "Chaos", length: "6 h", minutes: 6 * 60,
           what: ["230 truck + 120 ship jobs", "3 crane breakdowns, 20 cancellations", "Messy network and a dropped connection"] },
};
const SPEEDS = [30, 60, 120, 300];

export function NewRunButton({ primary = true }: { primary?: boolean }) {
  const show = useNewRun((s) => s.show);
  return (
    <button className={primary ? "pill btn-pill run-pill" : "btn primary"} onClick={show}>
      <Icon name="play" size={13} />New run
    </button>
  );
}

export function NewRunDialog() {
  const { open, hide } = useNewRun();
  const k = useStore((s) => s.kpis);
  const [info, setInfo] = useState<RunInfo | null>(null);
  const [scenario, setScenario] = useState("steady");
  const [speed, setSpeed] = useState(60);
  const [seed, setSeed] = useState(42);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    setErr(null);
    fetchRun().then((r) => {
      setInfo(r);
      setScenario(r.scenario);
      setSpeed(r.speed);
      setSeed(r.seed);
    }).catch((e) => setErr(String(e)));
  }, [open]);

  if (!open) return null;
  const running = !!k && !k.complete && k.sim_time > 0;
  const wall = SCENARIOS[scenario].minutes * 60 / speed;
  const start = async () => {
    setBusy(true);
    setErr(null);
    const r = await startRun(scenario, speed, seed);
    setBusy(false);
    if (r.ok) hide();
    else setErr(r.reason);
  };
  return (
    <>
      <div className="modal-scrim" onClick={() => !busy && hide()} />
      <div className="modal newrun" role="dialog" aria-label="Start a new run">
        <div className="row">
          <div className="grow">
            <h2>Start a new run</h2>
            <div className="muted">Starts a fresh simulator and connects the allocator to it. The yard, jobs and score start from zero.</div>
          </div>
          <button className="icon-btn" onClick={hide} disabled={busy} aria-label="close"><Icon name="x" size={18} /></button>
        </div>

        <div className="section-title" style={{ marginTop: 18 }}>Scenario</div>
        <div className="scen-grid">
          {Object.entries(SCENARIOS).map(([id, s]) => (
            <button key={id} className={`scen ${scenario === id ? "on" : ""}`} onClick={() => setScenario(id)}>
              <div className="row"><b>{s.title}</b><span className="tag">{s.length} simulated</span>
                {scenario === id && <Icon name="check" size={15} className="scen-check" />}</div>
              <ul>{s.what.map((w) => <li key={w}>{w}</li>)}</ul>
            </button>
          ))}
        </div>

        <div className="newrun-row">
          <div>
            <div className="section-title">Speed</div>
            <div className="seg">
              {SPEEDS.map((v) => <button key={v} className={speed === v ? "on" : ""} onClick={() => setSpeed(v)}>{v}×</button>)}
            </div>
            <div className="note" style={{ marginTop: 6 }}>{speed}× means 1 real second = {speed} simulated seconds. This run takes about <b>{Math.round(wall / 60)} min</b>.</div>
          </div>
          <div>
            <div className="section-title">Seed</div>
            <div className="row">
              <input className="input num" type="number" value={seed} min={0} onChange={(e) => setSeed(Number(e.target.value) || 0)} />
              <button className="btn" onClick={() => setSeed(Math.floor(Math.random() * 10000))}><Icon name="shuffle" size={13} />Random</button>
            </div>
            <div className="note" style={{ marginTop: 6 }}>Same seed = exactly the same jobs. Seed 42 matches the saved baseline results.</div>
          </div>
        </div>

        {running && (
          <div className="inline-error" style={{ background: "rgba(255,193,69,.1)", borderColor: "rgba(255,193,69,.45)", color: "var(--amber)" }}>
            A run is in progress ({hhmm(k!.sim_time)} simulated). Starting a new one stops it; its decisions stay in the log.
          </div>
        )}
        {info && !info.can_start && (
          <div className="inline-error">This allocator can't start a simulator: there is no Docker here and no bundled simulator. Start one yourself, or use <code>docker compose up</code>.</div>
        )}
        {err && <div className="inline-error">Couldn't start: {err}</div>}

        <div className="btn-row" style={{ justifyContent: "flex-end", marginTop: 18 }}>
          <button className="btn ghost" onClick={hide} disabled={busy}>Cancel</button>
          <button className="btn primary" onClick={start} disabled={busy || (info !== null && !info.can_start)}>
            <Icon name={busy ? "clock" : "play"} size={14} />{busy ? "Starting the simulator…" : running ? "Stop current run and start" : "Start run"}
          </button>
        </div>
      </div>
    </>
  );
}
