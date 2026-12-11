import { create } from "zustand";
import { Icon } from "../lib/icons";

const SEEN = "yard-console-guide-seen";

export const useHelp = create<{ shown: boolean; open: () => void; close: () => void }>((set) => ({
  shown: typeof localStorage !== "undefined" && !localStorage.getItem(SEEN),
  open: () => set({ shown: true }),
  close: () => {
    localStorage.setItem(SEEN, "1");
    set({ shown: false });
  },
}));

const STEPS = [
  { t: "Work arrives", d: "Trucks and ships ask for containers to be picked up or dropped off. Each request is a job with a deadline: 30 min for trucks, the ship's departure for vessels." },
  { t: "The allocator decides", d: "Within milliseconds it picks a crane, where the job goes in that crane's queue, and for drop-offs which stack to use, so boxes leaving soon are never buried." },
  { t: "Cranes do the work", d: "Two cranes share each block's rail and can never cross or get closer than 2 bays. The map shows each crane moving and the area it has claimed." },
  { t: "You can step in", d: "Assign a job to a specific crane, pause a crane, close bays for maintenance or push a job to the front. If a change isn't safe, you get the reason." },
];

export function HelpGuide() {
  const { shown, close } = useHelp();
  if (!shown) return null;
  return (
    <>
      <div className="modal-scrim" onClick={close} />
      <div className="modal" role="dialog" aria-label="How this console works">
        <div className="row">
          <div className="grow">
            <h2>How this console works</h2>
            <div className="muted">A container yard with 3 blocks (A, B, C) and 6 cranes. The allocator runs the yard; this screen shows you what it is doing and why.</div>
          </div>
          <button className="icon-btn" onClick={close} aria-label="close"><Icon name="x" size={18} /></button>
        </div>

        <div className="steps">
          {STEPS.map((s, i) => (
            <div className="step" key={s.t}><div className="n">{i + 1}</div><h3>{s.t}</h3><p>{s.d}</p></div>
          ))}
        </div>

        <div className="guide-cols">
          <div>
            <div className="section-title">Reading the map</div>
            <ul className="guide-list">
              <li><span className="what"><i className="sw ramp" /></span>Stack height: darker is emptier, lighter is fuller (max 5 boxes)</li>
              <li><span className="what"><i className="sw c1" /><i className="sw c2" /></span>Cranes: the bar across the block is the crane, the bracket above it is the area it has claimed</li>
              <li><span className="what"><i className="sw" style={{ background: "var(--cyan)" }} /></span>Bays 1–8 have power for refrigerated boxes</li>
              <li><span className="what"><i className="sw res" /></span>Amber dot: a box is on its way to this stack</li>
              <li><span className="what"><i className="sw closed" /></span>Closed for maintenance</li>
            </ul>
          </div>
          <div>
            <div className="section-title">What you can do</div>
            <ul className="guide-list actions">
              <li><span className="what"><Icon name="info" size={14} />Click a job</span>See why it got its crane, in plain words</li>
              <li><span className="what"><Icon name="crane" size={14} />Click a crane</span>See its details, or pause it</li>
              <li><span className="what"><Icon name="pin" size={14} />Drag a job onto a crane</span>Make that crane do it</li>
              <li><span className="what"><kbd>Shift</kbd> + drag on bays</span>Close those bays for maintenance</li>
              <li><span className="what"><Icon name="up" size={14} />Arrow on a job</span>Do this job next</li>
            </ul>
            <div className="section-title" style={{ marginTop: 14 }}>Job colours</div>
            <div className="row">
              <span className="due">due in 24m</span><span className="muted small">on time</span>
              <span className="due AT_RISK">due in 6m</span><span className="muted small">tight</span>
              <span className="due LATE">3m late</span><span className="muted small">late</span>
            </div>
          </div>
        </div>
        <div className="btn-row" style={{ justifyContent: "flex-end", marginTop: 20 }}>
          <button className="btn primary" onClick={close}><Icon name="check" size={14} />Got it</button>
        </div>
      </div>
    </>
  );
}
