import { useState } from "react";
import { useStore } from "../store/store";
import { release } from "../lib/actions";
import type { OverrideView } from "../types/protocol";

export function Toasts() {
  const toasts = useStore((s) => s.toasts);
  return (
    <div className="toasts">
      {toasts.map((t) => (
        <div key={t.id} className={`toast ${t.kind}`} onClick={() => useStore.getState().dismissToast(t.id)}>
          <b>{t.title}</b>
          {t.lines.map((l, i) => <div key={i} className="small">{l}</div>)}
        </div>
      ))}
    </div>
  );
}

function label(o: OverrideView) {
  switch (o.type) {
    case "PIN_JOB": return `📌 ${o.job_id} → ${o.crane_id}`;
    case "HOLD_CRANE": return `⏸ ${o.crane_id} on hold`;
    case "CLOSE_BAYS": return `⛔ ${o.block} bays ${o.from_bay}–${o.to_bay}`;
    case "PRIORITISE": return `⇡ ${o.job_id} first`;
  }
}

/** Active overrides, each with a release button. */
export function OverridesBar() {
  const overrides = useStore((s) => s.overrides);
  const [err, setErr] = useState<string | null>(null);
  if (!overrides.length) return null;
  return (
    <div className="overrides">
      <span className="muted small">Active overrides:</span>
      {overrides.map((o) => (
        <span key={o.id} className="chip">
          {label(o)}
          <button className="icon-btn" title="release" onClick={async () => setErr(await release(o.id, label(o)))}>✕</button>
        </span>
      ))}
      {err && <span className="inline-error">409 · {err}</span>}
    </div>
  );
}
