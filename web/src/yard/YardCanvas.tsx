import { useEffect, useRef, useState } from "react";
import { BAYS, BLOCKS, ROWS, useStore, yardData } from "../store/store";
import { getSpeed, simNow } from "../lib/clock";
import { closeBays, explain, holdCrane, pinJob, release } from "../lib/actions";
import { countdown, craneName, JOB_LABEL } from "../lib/format";
import { Icon } from "../lib/icons";
import { useTick } from "../lib/tick";
import { StatusPill } from "../panels/CraneQueues";
import { MapTip, type Tip } from "./MapTip";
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
  const [tip, setTip] = useState<Tip | null>(null);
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
    const st = useStore.getState();
    if (dragSel.current || st.craneMenu || st.closeSel || !h) setTip(null);
    else if (c) setTip({ kind: "crane", x, y, crane: c.id });
    else if (h.row === 0) setTip({ kind: "rail", x, y, block: h.block, bay: h.bay });
    else setTip({ kind: "cell", x, y, block: h.block, bay: h.bay, row: h.row });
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
    setTip(null);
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
    setTip(c ? { kind: "drop", x, y, crane: c.id } : null);
  };
  const onDrop = (e: React.DragEvent) => {
    const jobId = e.dataTransfer.getData("text/job-id");
    const c = drop.current;
    drop.current = null;
    setTip(null);
    if (jobId && c) pinJob(jobId, c);
  };

  // popover positions
  const l = layout.current;
  let selBox: { left: number; top: number } | null = null;
  if (closeSel && l) {
    const bi = BLOCKS.indexOf(closeSel.block);
    const rx = bayX(l, Math.max(closeSel.from, closeSel.to)) + l.cw + 8;
    selBox = { left: rx + 300 < l.width ? rx : bayX(l, Math.min(closeSel.from, closeSel.to)) - 308, top: Math.max(4, Math.min(l.rowsTop(bi), l.height - 230)) };
  }
  const menuCrane = craneMenu ? useStore.getState().cranes[craneMenu] : null;
  let menuBox: { left: number; top: number } | null = null;
  if (menuCrane && l) {
    const bi = BLOCKS.indexOf(menuCrane.block);
    const cx = bayCenterX(l, interpolatedBay(menuCrane.id, renderT(), menuCrane.bay));
    menuBox = { left: cx + 318 < l.width ? cx + 18 : cx - 318, top: Math.max(4, Math.min(l.blockTop(bi), l.height - 300)) };
  }

  return (
    <div className="yard" ref={(el) => { (wrap as React.MutableRefObject<HTMLDivElement | null>).current = el; wrapEl = el; }} onDragLeave={() => { drop.current = null; setTip(null); }}>
      <canvas ref={base} className="layer" />
      <canvas
        ref={over}
        className="layer"
        onMouseDown={onMouseDown}
        onMouseMove={onMouseMove}
        onMouseUp={onMouseUp}
        onMouseLeave={() => { hover.current = null; dragSel.current = null; setTip(null); }}
        onClick={onClick}
        onDragOver={onDragOver}
        onDrop={onDrop}
      />
      {closeSel && selBox && !dragSel.current && <CloseBaysPopover pos={selBox} error={closeError} />}
      {menuCrane && menuBox && <CraneMenu craneId={menuCrane.id} pos={menuBox} />}
      {tip && <MapTip tip={tip} width={size.w} />}
    </div>
  );
}

function CloseBaysPopover({ pos, error }: { pos: { left: number; top: number }; error: string | null }) {
  const sel = useStore((s) => s.closeSel)!;
  const [busy, setBusy] = useState(false);
  const a = Math.min(sel.from, sel.to);
  const b = Math.max(sel.from, sel.to);
  const cancel = () => useStore.getState().setUi({ closeSel: null, closeError: null });
  const confirm = async () => {
    setBusy(true);
    const err = await closeBays(sel.block, a, b);
    setBusy(false);
    useStore.getState().setUi(err ? { closeError: err } : { closeSel: null, closeError: null });
  };
  return (
    <div className="float" style={{ left: Math.max(8, Math.min(pos.left, (wrapWidth() ?? 900) - 310)), top: pos.top }}>
      <div className="float-head">
        <Icon name="block" size={16} />
        <b>Close bays for maintenance?</b>
        <button className="icon-btn x" onClick={cancel}><Icon name="x" size={14} /></button>
      </div>
      <dl className="facts">
        <dt>Block</dt><dd>{sel.block}</dd>
        <dt>Bays</dt><dd>{a === b ? a : `${a} to ${b}`}</dd>
      </dl>
      <div className="note">No boxes will be placed there and no crane will enter until you reopen them. Queued jobs there are moved to other cranes.</div>
      {error && <div className="inline-error">Not possible: {error}</div>}
      <div className="btn-row">
        <button className="btn danger" disabled={busy} onClick={confirm}>Close bays</button>
        <button className="btn ghost" onClick={cancel}>Cancel</button>
      </div>
    </div>
  );
}

let wrapEl: HTMLDivElement | null = null;
const wrapWidth = () => wrapEl?.getBoundingClientRect().width;

function CraneMenu({ craneId, pos }: { craneId: string; pos: { left: number; top: number } }) {
  const c = useStore((s) => s.cranes[craneId]);
  const jobs = useStore((s) => s.jobs);
  const now = useTick((s) => s.now);
  const hold = useStore((s) => s.overrides.find((o) => o.type === "HOLD_CRANE" && o.crane_id === craneId));
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  if (!c) return null;
  const down = c.status === "DOWN";
  const queued = c.queue.filter((q): q is string => typeof q === "string");
  const next = queued.length ? jobs[queued[0]] : null;
  const act = async () => {
    setBusy(true);
    const e = hold ? await release(hold.id, `hold on ${craneId}`) : await holdCrane(craneId);
    setBusy(false);
    setErr(e);
    if (!e) useStore.getState().setUi({ craneMenu: null });
  };
  return (
    <div className="float" style={{ left: Math.max(8, Math.min(pos.left, (wrapWidth() ?? 900) - 310)), top: pos.top }}>
      <div className="float-head">
        <span className="crane-dot" style={{ background: c.id.endsWith("1") ? "var(--lime)" : "var(--orange)" }} />
        <b>{craneName(c.id)}</b>
        <StatusPill c={c} />
        <button className="icon-btn x" onClick={() => useStore.getState().setUi({ craneMenu: null })}><Icon name="x" size={14} /></button>
      </div>
      <dl className="facts">
        <dt>Position</dt><dd>Block {c.block}, bay {c.bay.toFixed(0)}</dd>
        <dt>Can reach</dt><dd>bays {c.allowed[0]}–{c.allowed[1]}</dd>
        <dt>Has claimed</dt><dd>bays {c.range[0]}–{c.range[1]}</dd>
        <dt>Jobs queued</dt><dd>{queued.length}</dd>
        {next && <><dt>Next job</dt><dd>{JOB_LABEL[next.type]} {next.id}</dd></>}
        {down && c.est_up_at != null && <><dt>Back in</dt><dd>~{countdown(c.est_up_at - now)}</dd></>}
      </dl>
      <div className={`note ${down ? "warnc" : ""}`}>
        {down
          ? "Broken down. It still blocks the rail, so the other crane in this block can't pass it."
          : c.held
            ? "Paused: it finishes the job in hand and gets no new work. Its waiting jobs were moved to other cranes."
            : "Cranes on the same rail can't cross and must stay 2 bays apart, so each crane only reaches part of the block."}
      </div>
      {err && <div className="inline-error">Not possible: {err}</div>}
      {!down && (
        <div className="btn-row">
          <button className={`btn ${hold ? "primary" : "warn"}`} disabled={busy} onClick={act}>
            <Icon name={hold ? "check" : "pause"} size={14} />{hold ? "Resume crane" : "Pause crane"}
          </button>
        </div>
      )}
    </div>
  );
}
