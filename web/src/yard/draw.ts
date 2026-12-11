import { BAYS, BLOCKS, ROWS, cellIndex, yardData } from "../store/store";
import type { CraneView, JobView } from "../types/protocol";
import { bayCenterX, bayX, type Layout } from "./layout";

export const COLORS = {
  bg: "#0d1117",
  grid: "#1f2731",
  text: "#c9d4df",
  muted: "#6e7b8b",
  heights: ["#161d26", "#1f3a57", "#28537c", "#326ea1", "#3f8ac4", "#5aa8e6"],
  reefer: "#2fc6c6",
  reserved: "#f0b429",
  closed: "rgba(120,128,140,0.55)",
  ok: "#3fb950",
  risk: "#f0b429",
  late: "#f85149",
  down: "#ff3b30",
  crane: ["#d2a8ff", "#ffd479"],
};

export function craneColor(id: string) {
  return COLORS.crane[id.endsWith("1") ? 0 : 1];
}

const REEFER_MAX = 8;

function isClosed(closed: Record<string, [number, number][]>, block: string, bay: number) {
  return (closed[block] || []).some(([a, b]) => a <= bay && bay <= b);
}

// ---------------------------------------------------------------- stacks layer
export function drawStaticFrame(ctx: CanvasRenderingContext2D, l: Layout) {
  ctx.fillStyle = COLORS.bg;
  ctx.fillRect(0, 0, l.width, l.height);
  ctx.font = "10px ui-monospace, SFMono-Regular, Menlo, monospace";
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  ctx.fillStyle = COLORS.muted;
  for (let bay = 1; bay <= BAYS; bay++) {
    if (bay === 1 || bay % 5 === 0) ctx.fillText(String(bay), bayCenterX(l, bay), 9);
  }
  BLOCKS.forEach((b, bi) => {
    const top = l.blockTop(bi);
    ctx.fillStyle = COLORS.text;
    ctx.font = "bold 14px ui-sans-serif, system-ui";
    ctx.fillText(b, 14, l.rowsTop(bi) + (ROWS * l.ch) / 2);
    // rail
    ctx.fillStyle = "#11161d";
    ctx.fillRect(l.left, top, l.cw * BAYS, l.railH);
    ctx.strokeStyle = "#39434f";
    ctx.lineWidth = 2;
    ctx.beginPath();
    ctx.moveTo(l.left, top + 8);
    ctx.lineTo(l.left + l.cw * BAYS, top + 8);
    ctx.stroke();
    // reefer power points: bays 1-8
    ctx.fillStyle = COLORS.reefer;
    ctx.fillRect(bayX(l, 1), l.rowsTop(bi) - 3, l.cw * REEFER_MAX, 3);
    ctx.font = "9px ui-sans-serif, system-ui";
    ctx.fillText("reefer", bayX(l, 1) + (l.cw * REEFER_MAX) / 2, top + l.railH - 8);
  });
}

export function drawCell(ctx: CanvasRenderingContext2D, l: Layout, bi: number, bay: number, row: number,
                         closed: Record<string, [number, number][]>) {
  const i = cellIndex(bi, bay, row);
  const h = yardData.heights[i];
  const r = yardData.reserved[i];
  const x = bayX(l, bay);
  const y = l.rowsTop(bi) + (row - 1) * l.ch;
  ctx.fillStyle = COLORS.heights[Math.min(5, h)];
  ctx.fillRect(x + 0.5, y + 0.5, l.cw - 1, l.ch - 1);
  if (bay <= REEFER_MAX) {
    ctx.fillStyle = "rgba(47,198,198,0.10)";
    ctx.fillRect(x + 0.5, y + 0.5, l.cw - 1, l.ch - 1);
  }
  if (h + r >= 5) {
    ctx.strokeStyle = "rgba(255,255,255,0.35)";
    ctx.lineWidth = 1;
    ctx.strokeRect(x + 1.5, y + 1.5, l.cw - 3, l.ch - 3);
  }
  if (h > 0 && l.cw >= 14 && l.ch >= 11) {
    ctx.fillStyle = h >= 4 ? "#0d1117" : "#c9d4df";
    ctx.font = `${Math.min(11, l.ch - 3)}px ui-monospace, Menlo, monospace`;
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText(String(h), x + l.cw / 2, y + l.ch / 2 + 0.5);
  }
  if (r > 0) {
    ctx.fillStyle = COLORS.reserved;
    ctx.beginPath();
    ctx.arc(x + l.cw - 3.5, y + 3.5, 2.2, 0, Math.PI * 2);
    ctx.fill();
  }
  if (isClosed(closed, BLOCKS[bi], bay)) {
    ctx.save();
    ctx.beginPath();
    ctx.rect(x, y, l.cw, l.ch);
    ctx.clip();
    ctx.fillStyle = "rgba(40,44,52,0.75)";
    ctx.fillRect(x, y, l.cw, l.ch);
    ctx.strokeStyle = COLORS.closed;
    ctx.lineWidth = 1;
    for (let k = -l.ch; k < l.cw; k += 5) {
      ctx.beginPath();
      ctx.moveTo(x + k, y + l.ch);
      ctx.lineTo(x + k + l.ch, y);
      ctx.stroke();
    }
    ctx.restore();
  }
}

export function drawAllCells(ctx: CanvasRenderingContext2D, l: Layout, closed: Record<string, [number, number][]>) {
  for (let bi = 0; bi < BLOCKS.length; bi++)
    for (let bay = 1; bay <= BAYS; bay++)
      for (let row = 1; row <= ROWS; row++) drawCell(ctx, l, bi, bay, row, closed);
}

// ---------------------------------------------------------------- crane layer
export function interpolatedBay(id: string, renderT: number, fallback: number): number {
  const s = yardData.samples[id];
  if (!s || s.length === 0) return fallback;
  if (renderT <= s[0][0]) return s[0][1];
  for (let k = s.length - 1; k > 0; k--) {
    const [t1, b1] = s[k];
    const [t0, b0] = s[k - 1];
    if (renderT >= t0 && renderT <= t1) {
      const f = t1 > t0 ? (renderT - t0) / (t1 - t0) : 1;
      return b0 + (b1 - b0) * f;
    }
  }
  return s[s.length - 1][1];
}

export interface OverlayInput {
  cranes: CraneView[];
  jobs: Record<string, JobView>;
  renderT: number;
  wallMs: number;
  focus: Set<string>;
  closeSel: { block: string; from: number; to: number } | null;
  hoverCrane: string | null;
  dropCrane: string | null;
}

export function drawOverlay(ctx: CanvasRenderingContext2D, l: Layout, o: OverlayInput) {
  ctx.clearRect(0, 0, l.width, l.height);
  const blink = Math.floor(o.wallMs / 350) % 2 === 0;

  // bay-range selection preview
  if (o.closeSel) {
    const bi = BLOCKS.indexOf(o.closeSel.block);
    const a = Math.min(o.closeSel.from, o.closeSel.to);
    const b = Math.max(o.closeSel.from, o.closeSel.to);
    ctx.fillStyle = "rgba(255,255,255,0.12)";
    ctx.strokeStyle = "#ffffff";
    ctx.setLineDash([4, 3]);
    ctx.fillRect(bayX(l, a), l.rowsTop(bi), (b - a + 1) * l.cw, ROWS * l.ch);
    ctx.strokeRect(bayX(l, a), l.rowsTop(bi), (b - a + 1) * l.cw, ROWS * l.ch);
    ctx.setLineDash([]);
  }

  // focused jobs (alert click / explain / plan diff): outline their box or slot
  for (const id of o.focus) {
    const j = o.jobs[id];
    if (!j || !j.where) continue;
    const bi = BLOCKS.indexOf(j.where[0]);
    const x = bayX(l, j.where[1]);
    ctx.strokeStyle = blink ? "#ffffff" : COLORS.risk;
    ctx.lineWidth = 2;
    ctx.strokeRect(x + 1, l.rowsTop(bi) + 1, l.cw - 2, ROWS * l.ch - 2);
  }

  for (const c of o.cranes) {
    if (c.transfer_to) {
      // in the transfer lane: ghost at bay 1 of the destination
      const bi = BLOCKS.indexOf(c.transfer_to);
      const x = bayCenterX(l, 1);
      ctx.globalAlpha = 0.5;
      ctx.fillStyle = craneColor(c.id);
      ctx.fillRect(x - l.cw * 0.4, l.blockTop(bi) + 12, l.cw * 0.8, l.railH - 12 + ROWS * l.ch);
      ctx.globalAlpha = 1;
      ctx.fillStyle = COLORS.text;
      ctx.font = "10px ui-sans-serif";
      ctx.fillText(`${c.id.slice(4)}→`, x + 18, l.blockTop(bi) + 20);
      continue;
    }
    const bi = BLOCKS.indexOf(c.block);
    if (bi < 0) continue;
    const top = l.blockTop(bi);
    const color = craneColor(c.id);
    const down = c.status === "DOWN";
    const bay = down ? c.bay : interpolatedBay(c.id, o.renderT, c.bay);
    const x = bayCenterX(l, bay);

    // allowed interval (faint) and committed range (bracket)
    ctx.fillStyle = "rgba(255,255,255,0.05)";
    ctx.fillRect(bayX(l, c.allowed[0]), top + 14, (c.allowed[1] - c.allowed[0] + 1) * l.cw, 4);
    const [lo, hi] = c.range;
    ctx.strokeStyle = down ? COLORS.down : color;
    ctx.lineWidth = 2;
    ctx.beginPath();
    ctx.moveTo(bayX(l, lo) + 2, top + 24);
    ctx.lineTo(bayX(l, lo) + 2, top + 20);
    ctx.lineTo(bayX(l, hi + 1) - 2, top + 20);
    ctx.lineTo(bayX(l, hi + 1) - 2, top + 24);
    ctx.stroke();

    // queued job targets
    let n = 0;
    for (const q of c.queue) {
      const jb = typeof q === "string" ? o.jobs[q]?.where?.[1] : q.from_bay;
      if (!jb) continue;
      const jx = bayCenterX(l, jb);
      const j = typeof q === "string" ? o.jobs[q] : null;
      ctx.fillStyle = !j ? "#9aa5b1" : j.risk === "LATE" ? COLORS.late : j.risk === "AT_RISK" ? COLORS.risk : color;
      ctx.beginPath();
      ctx.moveTo(jx, top + l.railH);
      ctx.lineTo(jx - 4, top + l.railH - 6);
      ctx.lineTo(jx + 4, top + l.railH - 6);
      ctx.closePath();
      ctx.fill();
      if (n++ === 0 && Math.abs(jb - bay) > 0.5) {
        // dashed line to the next target
        ctx.strokeStyle = color;
        ctx.globalAlpha = 0.5;
        ctx.setLineDash([3, 3]);
        ctx.beginPath();
        ctx.moveTo(x, top + l.railH - 3);
        ctx.lineTo(jx, top + l.railH - 3);
        ctx.stroke();
        ctx.setLineDash([]);
        ctx.globalAlpha = 1;
      }
    }

    // the gantry: a bar across the rows
    const bodyColor = down ? (blink ? COLORS.down : "#5c1310") : color;
    ctx.fillStyle = bodyColor;
    ctx.globalAlpha = down ? 0.85 : 0.35;
    ctx.fillRect(x - l.cw * 0.45, l.rowsTop(bi), l.cw * 0.9, ROWS * l.ch);
    ctx.globalAlpha = 1;
    ctx.strokeStyle = bodyColor;
    ctx.lineWidth = o.dropCrane === c.id ? 3 : 1.5;
    ctx.strokeRect(x - l.cw * 0.45, l.rowsTop(bi), l.cw * 0.9, ROWS * l.ch);
    // label on the rail
    const label = c.id.replace("RTG-", "");
    ctx.font = "bold 11px ui-sans-serif, system-ui";
    const w = ctx.measureText(label).width + 10;
    ctx.fillStyle = down ? bodyColor : "#0d1117";
    ctx.strokeStyle = bodyColor;
    ctx.lineWidth = c.held ? 2 : 1;
    if (c.held) ctx.setLineDash([3, 2]);
    ctx.fillRect(x - w / 2, top + 1, w, 15);
    ctx.strokeRect(x - w / 2, top + 1, w, 15);
    ctx.setLineDash([]);
    ctx.fillStyle = down ? "#ffffff" : bodyColor;
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText(label + (c.held ? " ⏸" : "") + (down ? " ✖" : ""), x, top + 9);
    if (o.hoverCrane === c.id || o.dropCrane === c.id) {
      ctx.strokeStyle = "#ffffff";
      ctx.lineWidth = 1;
      ctx.strokeRect(x - l.cw * 0.6, top, l.cw * 1.2, l.blockH);
    }
  }
}

/** The crane whose gantry is nearest to a point, within its block. */
export function craneAt(l: Layout, cranes: CraneView[], block: string, x: number, renderT: number): CraneView | null {
  let best: CraneView | null = null;
  let bestD = Infinity;
  for (const c of cranes) {
    if (c.block !== block || c.transfer_to) continue;
    const cx = bayCenterX(l, c.status === "DOWN" ? c.bay : interpolatedBay(c.id, renderT, c.bay));
    const d = Math.abs(cx - x);
    if (d < bestD) {
      bestD = d;
      best = c;
    }
  }
  return best && bestD < Math.max(30, l.cw * 2) ? best : null;
}
