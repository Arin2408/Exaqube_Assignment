import { useEffect, useRef, useState } from "react";
import { BAYS, BLOCKS, ROWS, useStore, yardData } from "../store/store";
import { getSpeed, simNow } from "../lib/clock";
import { closeBays, explain, holdCrane, pinJob, release } from "../lib/actions";
import { craneAt, drawAllCells, drawCell, drawOverlay, drawStaticFrame, interpolatedBay } from "./draw";
import { bayCenterX, bayX, hitTest, makeLayout, type Layout } from "./layout";

const RENDER_DELAY_WALL_S = 0.1; // interpolate 100 ms behind the data

export function YardCanvas() {
  const wrap = useRef<HTMLDivElement>(null);
  const base = useRef<HTMLCanvasElement>(null);
  const over = useRef<HTMLCanvasElement>(null);
  const layout = useRef<Layout | null>(null);
  const hover = useRef<string | null>(null);
  const drop = useRef<string | null>(null);
  const dragSel = useRef<{ block: string; from: number } | null>(null);
  const [size, setSize] = useState({ w: 900, h: 520 });
  const closeSel = useStore((s) => s.closeSel);
  const closeError = useStore((s) => s.closeError);
  const craneMenu = useStore((s) => s.craneMenu);

  // resize -> new layout + full redraw
  useEffect(() => {
    const el = wrap.current!;
    const ro = new ResizeObserver(() => {
      const r = el.getBoundingClientRect();
      setSize({ w: Math.max(400, Math.floor(r.width)), h: Math.max(320, Math.floor(r.height)) });
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  useEffect(() => {
    const dpr = window.devicePixelRatio || 1;
    for (const c of [base.current!, over.current!]) {
      c.width = size.w * dpr;
      c.height = size.h * dpr;
      c.style.width = `${size.w}px`;
      c.style.height = `${size.h}px`;
      c.getContext("2d")!.setTransform(dpr, 0, 0, dpr, 0, 0);
    }
    layout.current = makeLayout(size.w, size.h);
    yardData.fullRedraw = true;
  }, [size]);

  // the render loop: stacks only where dirty, cranes every frame
  useEffect(() => {
    let raf = 0;
    const loop = () => {
      const l = layout.current;
      if (l) {
        const st = useStore.getState();
        const bctx = base.current!.getContext("2d")!;
        if (yardData.fullRedraw) {
          drawStaticFrame(bctx, l);
          drawAllCells(bctx, l, st.closed);
          yardData.fullRedraw = false;
          yardData.dirty.clear();
        } else if (yardData.dirty.size) {
          for (const i of yardData.dirty) {
            const row = (i % ROWS) + 1;
            const bay = (Math.floor(i / ROWS) % BAYS) + 1;
            const bi = Math.floor(i / (ROWS * BAYS));
            drawCell(bctx, l, bi, bay, row, st.closed);
          }
          yardData.dirty.clear();
        }
        const now = performance.now();
        const focus = new Set(st.focusJobs);
        for (const [id, until] of Object.entries(st.flash)) if (until > now) focus.add(id);
        drawOverlay(over.current!.getContext("2d")!, l, {
          cranes: Object.values(st.cranes),
          jobs: st.jobs,
          renderT: simNow() - RENDER_DELAY_WALL_S * getSpeed(),
          wallMs: now,
          focus,
          closeSel: st.closeSel,
          hoverCrane: hover.current,
          dropCrane: drop.current,
        });
      }
      raf = requestAnimationFrame(loop);
    };
    raf = requestAnimationFrame(loop);
    return () => cancelAnimationFrame(raf);
  }, []);

  const pt = (e: React.MouseEvent | React.DragEvent) => {
    const r = over.current!.getBoundingClientRect();
    return { x: e.clientX - r.left, y: e.clientY - r.top };
  };
  const renderT = () => simNow() - RENDER_DELAY_WALL_S * getSpeed();

  const onMouseDown = (e: React.MouseEvent) => {
    const l = layout.current!;
    const { x, y } = pt(e);
    const h = hitTest(l, x, y);
    if (!h) return;
    if (e.shiftKey && h.row > 0) {
      dragSel.current = { block: h.block, from: h.bay };
      useStore.getState().setUi({ closeSel: { block: h.block, from: h.bay, to: h.bay }, closeError: null, craneMenu: null });
      e.preventDefault();
    }
  };
  const onMouseMove = (e: React.MouseEvent) => {
    const l = layout.current!;
    const { x, y } = pt(e);
    const h = hitTest(l, x, y);
    if (dragSel.current && h && h.block === dragSel.current.block) {
      useStore.getState().setUi({ closeSel: { block: h.block, from: dragSel.current.from, to: h.bay } });
    }
    const c = h ? craneAt(l, Object.values(useStore.getState().cranes), h.block, x, renderT()) : null;
    hover.current = c?.id ?? null;
    over.current!.style.cursor = c ? "pointer" : e.shiftKey ? "col-resize" : "default";
  };
  const onMouseUp = () => {
    if (!dragSel.current) return;
    dragSel.current = null;
    const cs = useStore.getState().closeSel;
    if (cs) useStore.getState().setUi({ closeSel: { ...cs } }); // re-render: show the confirm
  };
  const onClick = (e: React.MouseEvent) => {
    if (e.shiftKey) return;
    const l = layout.current!;
    const { x, y } = pt(e);
    const h = hitTest(l, x, y);
    const st = useStore.getState();
    if (!h) return;
    const c = craneAt(l, Object.values(st.cranes), h.block, x, renderT());
    if (c) {
      st.setUi({ craneMenu: st.craneMenu === c.id ? null : c.id, closeSel: null });
      return;
    }
    // a job working in this bay?
    const job = Object.values(st.jobs).find((j) => j.where && j.where[0] === h.block && j.where[1] === h.bay);
    if (job) explain(job.id);
    st.setUi({ craneMenu: null });
  };
  const onDragOver = (e: React.DragEvent) => {
    const l = layout.current!;
    const { x, y } = pt(e);
    const h = hitTest(l, x, y);
    const c = h ? craneAt(l, Object.values(useStore.getState().cranes), h.block, x, renderT()) : null;
    drop.current = c?.id ?? null;
    if (c) e.preventDefault();
  };
  const onDrop = (e: React.DragEvent) => {
    const jobId = e.dataTransfer.getData("text/job-id");
    const c = drop.current;
    drop.current = null;
    if (jobId && c) pinJob(jobId, c);
  };

  // popover positions
  const l = layout.current;
  let selBox: { left: number; top: number } | null = null;
  if (closeSel && l) {
    const bi = BLOCKS.indexOf(closeSel.block);
    selBox = { left: bayX(l, Math.max(closeSel.from, closeSel.to)) + l.cw + 6, top: l.rowsTop(bi) };
  }
  const menuCrane = craneMenu ? useStore.getState().cranes[craneMenu] : null;
  let menuBox: { left: number; top: number } | null = null;
  if (menuCrane && l) {
    const bi = BLOCKS.indexOf(menuCrane.block);
    menuBox = { left: bayCenterX(l, interpolatedBay(menuCrane.id, renderT(), menuCrane.bay)) + 14, top: l.blockTop(bi) + 4 };
  }

  return (
    <div className="yard" ref={wrap} onDragLeave={() => (drop.current = null)}>
      <canvas ref={base} className="layer" />
      <canvas
        ref={over}
        className="layer"
        onMouseDown={onMouseDown}
        onMouseMove={onMouseMove}
        onMouseUp={onMouseUp}
        onMouseLeave={() => { hover.current = null; dragSel.current = null; }}
        onClick={onClick}
        onDragOver={onDragOver}
        onDrop={onDrop}
      />
      <div className="yard-hint">click a crane to hold · shift+drag bays to close · drag a job onto a crane to pin · click a bay to explain its job</div>
      {closeSel && selBox && !dragSel.current && <CloseBaysPopover pos={selBox} error={closeError} />}
      {menuCrane && menuBox && <CraneMenu craneId={menuCrane.id} pos={menuBox} />}
    </div>
  );
}

function CloseBaysPopover({ pos, error }: { pos: { left: number; top: number }; error: string | null }) {
  const sel = useStore((s) => s.closeSel)!;
  const [busy, setBusy] = useState(false);
  const a = Math.min(sel.from, sel.to);
  const b = Math.max(sel.from, sel.to);
  const confirm = async () => {
    setBusy(true);
    const err = await closeBays(sel.block, a, b);
    setBusy(false);
    useStore.getState().setUi(err ? { closeError: err } : { closeSel: null, closeError: null });
  };
  return (
    <div className="popover" style={{ left: Math.min(pos.left, window.innerWidth - 360), top: pos.top }}>
      <div className="popover-title">Close block {sel.block}, bays {a}–{b}?</div>
      <div className="muted small">No placements and no crane presence until released.</div>
      {error && <div className="inline-error">409 · {error}</div>}
      <div className="row gap">
        <button className="btn danger" disabled={busy} onClick={confirm}>Close bays</button>
        <button className="btn" onClick={() => useStore.getState().setUi({ closeSel: null, closeError: null })}>Cancel</button>
      </div>
    </div>
  );
}

function CraneMenu({ craneId, pos }: { craneId: string; pos: { left: number; top: number } }) {
  const c = useStore((s) => s.cranes[craneId]);
  const hold = useStore((s) => s.overrides.find((o) => o.type === "HOLD_CRANE" && o.crane_id === craneId));
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  if (!c) return null;
  const act = async () => {
    setBusy(true);
    const e = hold ? await release(hold.id, `hold on ${craneId}`) : await holdCrane(craneId);
    setBusy(false);
    setErr(e);
    if (!e) useStore.getState().setUi({ craneMenu: null });
  };
  return (
    <div className="popover" style={{ left: Math.min(pos.left, window.innerWidth - 340), top: pos.top }}>
      <div className="popover-title">{c.id} · block {c.block} · bay {c.bay.toFixed(1)}</div>
      <div className="muted small">
        {c.status === "DOWN" ? "BROKEN DOWN · still blocks the rail" : c.held ? "On hold: finishing current work, gets no new jobs" : `${c.queue.length} queued · may work bays ${c.allowed[0]}–${c.allowed[1]}`}
      </div>
      {err && <div className="inline-error">409 · {err}</div>}
      <div className="row gap">
        <button className={`btn ${hold ? "" : "warn"}`} disabled={busy} onClick={act}>{hold ? "Release hold" : "Hold crane"}</button>
        <button className="btn" onClick={() => useStore.getState().setUi({ craneMenu: null })}>Close</button>
      </div>
    </div>
  );
}
