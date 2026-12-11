import { BAYS, BLOCKS, ROWS } from "../store/store";

export interface Layout {
  width: number;
  height: number;
  left: number; // x of bay 1's left edge
  cw: number; // cell width
  ch: number; // cell height
  railH: number; // crane strip above each block's rows
  blockTop: (bi: number) => number; // y of the rail strip
  rowsTop: (bi: number) => number; // y of row 1
  blockH: number;
}

export function makeLayout(width: number, height: number): Layout {
  const left = 42;
  const right = 10;
  const railH = 30;
  const gap = 18;
  const top = 20; // bay numbers
  const cw = (width - left - right) / BAYS;
  const ch = Math.max(9, Math.min(24, (height - top - BLOCKS.length * (railH + gap)) / (BLOCKS.length * ROWS)));
  const blockH = railH + ROWS * ch;
  const blockTop = (bi: number) => top + bi * (blockH + gap);
  return {
    width, height, left, cw, ch, railH, blockH, blockTop,
    rowsTop: (bi) => blockTop(bi) + railH,
  };
}

export function bayX(l: Layout, bay: number) {
  return l.left + (bay - 1) * l.cw;
}

export function bayCenterX(l: Layout, bay: number) {
  return l.left + (bay - 0.5) * l.cw;
}

/** Which block / bay / row is under a point (row 0 = rail strip). */
export function hitTest(l: Layout, x: number, y: number): { block: string; bay: number; row: number } | null {
  for (let bi = 0; bi < BLOCKS.length; bi++) {
    const t = l.blockTop(bi);
    if (y >= t && y < t + l.blockH) {
      const bay = Math.floor((x - l.left) / l.cw) + 1;
      if (bay < 1 || bay > BAYS) return null;
      const row = y < l.rowsTop(bi) ? 0 : Math.floor((y - l.rowsTop(bi)) / l.ch) + 1;
      return { block: BLOCKS[bi], bay, row: Math.min(row, ROWS) };
    }
  }
  return null;
}
