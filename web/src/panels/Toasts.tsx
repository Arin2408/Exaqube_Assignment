import { useState } from "react";
import { useStore } from "../store/store";
import { release } from "../lib/actions";
import { craneName } from "../lib/format";
import { Icon } from "../lib/icons";
import type { OverrideView } from "../types/protocol";

export function Toasts() {
  const toasts = useStore((s) => s.toasts);
  return (
    <div className="toasts">
      {toasts.map((t) => (
        <div key={t.id} className={`toast ${t.kind}`} onClick={() => useStore.getState().dismissToast(t.id)}>
          <span className="ti"><Icon name={t.kind === "error" ? "alert" : t.kind === "ok" ? "check" : "info"} size={14} /></span>
          <div>
            <b>{t.title}</b>
            {t.lines.map((l, i) => <div key={i} className="small">{l}</div>)}
          </div>
        </div>
      ))}
    </div>
  );
}

function label(o: OverrideView) {
  switch (o.type) {
    case "PIN_JOB": return `${o.job_id} must go to ${craneName(o.crane_id ?? "")}`;
    case "HOLD_CRANE": return `${craneName(o.crane_id ?? "")} paused`;
    case "CLOSE_BAYS": return `Block ${o.block} bays ${o.from_bay}–${o.to_bay} closed`;
    case "PRIORITISE": return `${o.job_id} first`;
  }
}

/** Manual changes in force, each with an undo button. */
export function OverridesBar() {
  const overrides = useStore((s) => s.overrides);
  const [err, setErr] = useState<string | null>(null);
  if (!overrides.length) return null;
  return (
    <div className="overrides">
      <span className="lbl"><Icon name="pin" size={13} />Your manual changes</span>
      {overrides.map((o) => (
        <span key={o.id} className="tag">
          {label(o)}
          <button title="undo" onClick={async () => setErr(await release(o.id, label(o)))}><Icon name="x" size={12} /></button>
        </span>
      ))}
      {err && <span className="inline-error">Can't undo: {err}</span>}
    </div>
  );
}
