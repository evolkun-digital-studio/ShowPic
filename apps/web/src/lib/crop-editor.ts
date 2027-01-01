// Boxes on an uploaded sheet, as fractions of the picture (0..1), so zoom and screen size never matter.
// No imports on purpose: tests/crop-editor.test.ts runs this file directly with node --test.

export type Box = { x: number; y: number; w: number; h: number };
export type Handle = "move" | "nw" | "ne" | "sw" | "se";
export const MIN_SIDE = 0.01;

const clamp = (v: number, lo: number, hi: number) => Math.min(hi, Math.max(lo, v));

/** The box after dragging it (or one corner) by dx, dy. It never leaves the picture and never turns inside out. */
export function dragBox(b: Box, handle: Handle, dx: number, dy: number): Box {
  if (handle === "move") return { ...b, x: clamp(b.x + dx, 0, 1 - b.w), y: clamp(b.y + dy, 0, 1 - b.h) };
  let [x0, y0, x1, y1] = [b.x, b.y, b.x + b.w, b.y + b.h];
  if (handle.includes("w")) x0 = clamp(x0 + dx, 0, x1 - MIN_SIDE); else x1 = clamp(x1 + dx, x0 + MIN_SIDE, 1);
  if (handle.includes("n")) y0 = clamp(y0 + dy, 0, y1 - MIN_SIDE); else y1 = clamp(y1 + dy, y0 + MIN_SIDE, 1);
  return { x: x0, y: y0, w: x1 - x0, h: y1 - y0 };
}

/** A new box between two points, or null when it is only a click. */
export function drawnBox(ax: number, ay: number, bx: number, by: number): Box | null {
  const [x0, x1] = [clamp(Math.min(ax, bx), 0, 1), clamp(Math.max(ax, bx), 0, 1)];
  const [y0, y1] = [clamp(Math.min(ay, by), 0, 1), clamp(Math.max(ay, by), 0, 1)];
  return x1 - x0 < MIN_SIDE || y1 - y0 < MIN_SIDE ? null : { x: x0, y: y0, w: x1 - x0, h: y1 - y0 };
}
