import { BAYS, BLOCKS, ROWS, cellIndex, yardData } from "../store/store";
import type { CraneView, JobView } from "../types/protocol";
import { bayCenterX, bayX, type Layout } from "./layout";

export const COLORS = {
  bg: "#17181b",
  tile: "#1d1e22",
  rail: "#121315",
  grid: "#2a2c31",
  text: "#ececec",
  muted: "#7d8189",
  heights: ["#202226", "#2d3136", "#3b4047", "#4b5159", "#5f666f", "#8d949c"],
  reefer: "#5fd3e8",
  reserved: "#ffc145",
  closed: "rgba(150,155,165,0.55)",
  ok: "#c6f16b",
  risk: "#ffc145",
  late: "#ff5d5d",
  down: "#ff5d5d",
  crane: ["#c6f16b", "#ff9a3c"],
};

function roundRect(ctx: CanvasRenderingContext2D, x: number, y: number, w: number, h: number, r: number) {
  ctx.beginPath();
  ctx.moveTo(x + r, y);
  ctx.arcTo(x + w, y, x + w, y + h, r);
  ctx.arcTo(x + w, y + h, x, y + h, r);
  ctx.arcTo(x, y + h, x, y, r);
  ctx.arcTo(x, y, x + w, y, r);
  ctx.closePath();
}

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
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  ctx.font = "10px Inter, ui-sans-serif, system-ui";
  ctx.fillStyle = COLORS.muted;
  for (let bay = 1; bay <= BAYS; bay++) {
    if (bay === 1 || bay % 5 === 0) ctx.fillText(String(bay), bayCenterX(l, bay), 8);
  }
  ctx.textAlign = "left";
  ctx.fillText("bay", 2, 8);
  ctx.textAlign = "center";
  BLOCKS.forEach((b, bi) => {
    const top = l.blockTop(bi);
    // block tile
    ctx.fillStyle = COLORS.tile;
    roundRect(ctx, 0, top - 4, l.left + l.cw * BAYS + 6, l.blockH + 8, 12);
    ctx.fill();
    // block badge
    ctx.fillStyle = "#26282d";
    roundRect(ctx, 6, l.rowsTop(bi) + (ROWS * l.ch) / 2 - 14, 28, 28, 8);
    ctx.fill();
    ctx.fillStyle = COLORS.text;
    ctx.font = "600 13px Inter, ui-sans-serif, system-ui";
    ctx.fillText(b, 20, l.rowsTop(bi) + (ROWS * l.ch) / 2 + 0.5);
    ctx.fillStyle = COLORS.muted;
    ctx.font = "9px Inter, ui-sans-serif, system-ui";
    ctx.fillText("block", 20, l.rowsTop(bi) + (ROWS * l.ch) / 2 + 22);
    // rail
    ctx.fillStyle = COLORS.rail;
    roundRect(ctx, l.left, top, l.cw * BAYS, l.railH - 4, 6);
    ctx.fill();
    ctx.strokeStyle = "#2e3035";
    ctx.lineWidth = 1;
    ctx.setLineDash([2, 4]);
    ctx.beginPath();
    ctx.moveTo(l.left + 4, top + 8.5);
    ctx.lineTo(l.left + l.cw * BAYS - 4, top + 8.5);
    ctx.stroke();
    ctx.setLineDash([]);
    // reefer power points: bays 1-8
    ctx.fillStyle = COLORS.reefer;
    ctx.fillRect(bayX(l, 1) + 1, l.rowsTop(bi) - 3, l.cw * REEFER_MAX - 2, 2);
  });
}

export function drawCell(ctx: CanvasRenderingContext2D, l: Layout, bi: number, bay: number, row: number,
                         closed: Record<string, [number, number][]>) {
  const i = cellIndex(bi, bay, row);
  const h = yardData.heights[i];
  const r = yardData.reserved[i];
  const x = bayX(l, bay);
  const y = l.rowsTop(bi) + (row - 1) * l.ch;
  ctx.fillStyle = COLORS.tile;
  ctx.fillRect(x, y, l.cw, l.ch);
  ctx.fillStyle = COLORS.heights[Math.min(5, h)];
  roundRect(ctx, x + 1, y + 1, l.cw - 2, l.ch - 2, Math.min(3, l.ch / 4));
  ctx.fill();
  if (bay <= REEFER_MAX) {
    ctx.fillStyle = "rgba(95,211,232,0.08)";
    ctx.fillRect(x + 1, y + 1, l.cw - 2, l.ch - 2);
  }

  if (h > 0 && l.cw >= 14 && l.ch >= 11) {
    ctx.fillStyle = h >= 5 ? "#16171a" : "rgba(236,236,236,0.75)";
    ctx.font = `${Math.min(10.5, l.ch - 4)}px Inter, ui-sans-serif, system-ui`;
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
    ctx.fillStyle = "rgba(23,24,27,0.8)";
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
    ctx.fillStyle = "rgba(255,255,255,0.04)";
    ctx.fillRect(bayX(l, c.allowed[0]), top + 17, (c.allowed[1] - c.allowed[0] + 1) * l.cw, 3);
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
      ctx.fillStyle = !j ? "#7d8189" : j.risk === "LATE" ? COLORS.late : j.risk === "AT_RISK" ? COLORS.risk : color;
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
    ctx.globalAlpha = down ? 0.8 : 0.22;
    roundRect(ctx, x - l.cw * 0.48, l.rowsTop(bi) - 2, l.cw * 0.96, ROWS * l.ch + 4, 4);
    ctx.fill();
    ctx.globalAlpha = 1;
    ctx.strokeStyle = bodyColor;
    ctx.lineWidth = o.dropCrane === c.id ? 3 : 1.5;
    ctx.stroke();
    // label on the rail
    const label = c.id.replace("RTG-", "");
    ctx.font = "700 11px Inter, ui-sans-serif, system-ui";
    const text = label + (c.held ? " ⏸" : "") + (down ? " ✖" : "");
    const w = ctx.measureText(text).width + 14;
    ctx.fillStyle = c.held ? "#26282d" : bodyColor;
    ctx.strokeStyle = bodyColor;
    ctx.lineWidth = 1.5;
    if (c.held) ctx.setLineDash([3, 2]);
    roundRect(ctx, x - w / 2, top, w, 17, 8.5);
    ctx.fill();
    ctx.stroke();
    ctx.setLineDash([]);
    ctx.fillStyle = c.held ? bodyColor : down ? "#ffffff" : "#16171a";
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText(text, x, top + 9);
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
