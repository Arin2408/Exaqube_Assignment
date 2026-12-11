import { useEffect, useState } from "react";
import { fetchPinPreview } from "../api/rest";
import { useTick } from "../lib/tick";
import { countdown, craneName } from "../lib/format";
import { Icon } from "../lib/icons";
import type { PinPreview } from "../types/protocol";

const cache = new Map<string, { at: number; p: PinPreview }>();

/** Dry-run result of "make this crane do this job", fetched while the job is dragged over it. */
export function usePinPreview(jobId: string | null, craneId: string | null): PinPreview | null {
  const key = jobId && craneId ? `${jobId}|${craneId}` : null;
  const [p, setP] = useState<PinPreview | null>(key ? cache.get(key)?.p ?? null : null);
  useEffect(() => {
    if (!key || !jobId || !craneId) { setP(null); return; }
    const hit = cache.get(key);
    if (hit && performance.now() - hit.at < 2000) { setP(hit.p); return; }
    setP(hit?.p ?? null);
    let live = true;
    fetchPinPreview(jobId, craneId).then((res) => {
      cache.set(key, { at: performance.now(), p: res });
      if (live) setP(res);
    }).catch(() => {});
    return () => { live = false; };
  }, [key, jobId, craneId]);
  return p;
}

export function PreviewBox({ jobId, craneId }: { jobId: string; craneId: string }) {
  const p = usePinPreview(jobId, craneId);
  const now = useTick((s) => s.now);
  if (!p) return <div className="preview loading"><Icon name="clock" size={13} />Checking what would happen…</div>;
  if (!p.ok) return <div className="preview bad"><Icon name="x" size={14} /><div><b>Not possible.</b> {p.reason.replace(/RTG-/g, "Crane ")}</div></div>;
  if (p.same) return <div className="preview"><Icon name="check" size={14} /><div>{jobId} is already on {craneName(craneId)}. Dropping pins it there.</div></div>;
  const change = p.eta_change_min;
  return (
    <div className={`preview ${p.late_min > 0 || p.newly_late.length ? "warn" : "ok"}`}>
      <Icon name={p.late_min > 0 || p.newly_late.length ? "alert" : "check"} size={14} />
      <div>
        <b>Drop to give {jobId} to {craneName(craneId)}</b>
        <div>
          Done in ~{countdown(p.eta - now)}
          {change != null && Math.abs(change) >= 1 ? <> ({Math.abs(change).toFixed(0)} min {change > 0 ? "later" : "sooner"} than now)</> : null}
          {p.late_min > 0 ? <> · <span className="red">{p.late_min.toFixed(0)} min late</span></> : <> · on time</>}
        </div>
        {p.newly_late.map((n) => (
          <div key={n.job} className="amber">{n.job} on {craneName(craneId)} would become {n.late_min.toFixed(0)} min late</div>
        ))}
        {p.from_crane && <div className="muted">Moves it off {craneName(p.from_crane)}.</div>}
      </div>
    </div>
  );
}
