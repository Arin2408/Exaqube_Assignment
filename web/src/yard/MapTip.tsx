import { useEffect, useState } from "react";
import { BLOCKS, useStore } from "../store/store";
import { fetchBay } from "../api/rest";
import { useTick } from "../lib/tick";
import { craneName, dueText, JOB_LABEL, riskOf, untilText } from "../lib/format";
import { Icon } from "../lib/icons";
import { StatusPill } from "../panels/CraneQueues";
import { PreviewBox } from "../panels/PinPreview";
import type { BayDetail } from "../types/protocol";

export type Tip =
  | { kind: "crane"; x: number; y: number; crane: string }
  | { kind: "rail"; x: number; y: number; block: string; bay: number }
  | { kind: "cell"; x: number; y: number; block: string; bay: number; row: number }
  | { kind: "drop"; x: number; y: number; crane: string };

const bayCache = new Map<string, { at: number; d: BayDetail }>();

function useBay(block: string, bay: number): BayDetail | null {
  const key = `${block}${bay}`;
  const [d, setD] = useState<BayDetail | null>(bayCache.get(key)?.d ?? null);
  useEffect(() => {
    const hit = bayCache.get(key);
    setD(hit?.d ?? null);
    if (hit && performance.now() - hit.at < 1500) return;
    let live = true;
    const t = setTimeout(() => {
      fetchBay(block, bay).then((res) => {
        bayCache.set(key, { at: performance.now(), d: res });
        if (live) setD(res);
      }).catch(() => {});
    }, 60);
    return () => { live = false; clearTimeout(t); };
  }, [key, block, bay]);
  return d;
}

function CraneTip({ id }: { id: string }) {
  const c = useStore((s) => s.cranes[id]);
  const jobs = useStore((s) => s.jobs);
  const now = useTick((s) => s.now);
  if (!c) return null;
  const queued = c.queue.filter((q): q is string => typeof q === "string").slice(0, 3);
  return (
    <>
      <div className="tip-head"><b>{craneName(id)}</b><StatusPill c={c} /></div>
      <div className="tip-sub">Block {c.block} · bay {Math.round(c.bay)} · can reach bays {c.allowed[0]}–{c.allowed[1]}</div>
      {queued.length ? (
        <>
          <div className="tip-label">Next up</div>
          {queued.map((q, i) => {
            const j = jobs[q];
            if (!j) return null;
            const risk = riskOf(j.deadline, j.eta, now);
            return (
              <div className="tip-line" key={q}>
                <span className="muted">{i + 1}.</span> {JOB_LABEL[j.type]} {j.id}
                <span className={`due ${j.state === "STARTED" ? "started" : risk}`}>{j.state === "STARTED" ? "In progress" : dueText(j.deadline - now)}</span>
              </div>
            );
          })}
        </>
      ) : <div className="tip-sub">{c.status === "DOWN" ? "Broken down." : "Nothing queued."}</div>}
      <div className="tip-foot">Click for details · drop a job here to assign it</div>
    </>
  );
}

function RailTip({ block, bay }: { block: string; bay: number }) {
  const cranes = useStore((s) => s.cranes);
  const owner = Object.values(cranes).find((c) => c.block === block && !c.transfer_to && c.range[0] <= bay && bay <= c.range[1]);
  const other = owner && Object.values(cranes).find((c) => c.block === block && c.id !== owner.id && !c.transfer_to);
  return (
    <>
      <div className="tip-head"><b>Rail · block {block}, bay {bay}</b></div>
      {owner ? (
        <div className="tip-sub">
          Claimed by <b>{craneName(owner.id)}</b> (bays {owner.range[0]}–{owner.range[1]}): it is there or has work queued in this area.
          {other ? <> {craneName(other.id)} can't come within 2 bays of it until it's done.</> : null}
        </div>
      ) : <div className="tip-sub">Free: no crane has claimed this part of the rail.</div>}
    </>
  );
}

function CellTip({ block, bay, row }: { block: string; bay: number; row: number }) {
  const d = useBay(block, bay);
  const now = useTick((s) => s.now);
  const r = d?.rows.find((x) => x.row === row);
  return (
    <>
      <div className="tip-head">
        <b>Stack {block}-{String(bay).padStart(2, "0")}-{row}</b>
        {d?.reefer_power && <span className="tag" style={{ color: "var(--cyan)" }}><Icon name="snow" size={11} />fridge power</span>}
        {d?.closed && <span className="tag bad">closed</span>}
      </div>
      {!r ? <div className="tip-sub">Loading…</div> : (
        <>
          <div className="tip-sub">{r.boxes.length} of 5 high{r.incoming.length ? ` · ${r.incoming.length} more on the way` : ""}</div>
          {r.boxes.length === 0 && !r.incoming.length && <div className="tip-sub">Empty: room for 5 boxes.</div>}
          {r.incoming.map((x) => (
            <div className="tip-line incoming" key={x.owner}><Icon name="box" size={12} />incoming ({x.owner.startsWith("R:") ? "box moved aside" : x.owner}) · {untilText(x.departs_at, now)}</div>
          ))}
          {[...r.boxes].reverse().map((b) => (
            <div className={`tip-line ${b.buried_by ? "buried" : ""}`} key={b.id}>
              <span className="tier">{b.tier}</span>
              <span className="box-id">{b.id}</span>
              {b.reefer && <Icon name="snow" size={11} />}
              <span className="muted grow-r">{untilText(b.departs_at, now)}</span>
            </div>
          ))}
          {r.boxes.some((b) => b.buried_by) && (
            <div className="tip-warn"><Icon name="alert" size={12} />Highlighted boxes sit under boxes that leave later, so a box shuffle will be needed to get them out.</div>
          )}
          {r.work && <div className="tip-foot">Queued: {JOB_LABEL[r.work.type]} {r.work.job}{r.work.crane ? ` on ${craneName(r.work.crane)}` : ""} · click to see why</div>}
        </>
      )}
    </>
  );
}

export function MapTip({ tip, width }: { tip: Tip; width: number }) {
  const dragJob = useStore((s) => s.dragJob);
  const left = tip.x + 300 > width ? tip.x - 296 : tip.x + 16;
  return (
    <div className={`maptip ${tip.kind === "drop" ? "drop" : ""}`} style={{ left: Math.max(4, left), top: tip.y + 14 }}>
      {tip.kind === "crane" && <CraneTip id={tip.crane} />}
      {tip.kind === "rail" && <RailTip block={tip.block} bay={tip.bay} />}
      {tip.kind === "cell" && <CellTip block={tip.block} bay={tip.bay} row={tip.row} />}
      {tip.kind === "drop" && dragJob && <PreviewBox jobId={dragJob} craneId={tip.crane} />}
    </div>
  );
}

export const blockIndex = (b: string) => BLOCKS.indexOf(b);
