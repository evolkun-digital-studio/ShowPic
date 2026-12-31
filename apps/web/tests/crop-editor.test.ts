import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { MIN_SIDE, dragBox, drawnBox } from "../src/lib/crop-editor.ts";

const box = { x: 0.2, y: 0.2, w: 0.3, h: 0.4 };
const near = (a: number, b: number) => assert.ok(Math.abs(a - b) < 1e-9, `${a} is not ${b}`);

describe("crop boxes", () => {
  it("move without changing size and stay on the picture", () => {
    const b = dragBox(box, "move", 5, -5);
    near(b.x, 0.7); near(b.y, 0); near(b.w, 0.3); near(b.h, 0.4);
  });
  it("resize from a corner while the opposite corner stays", () => {
    const b = dragBox(box, "nw", -0.1, 0.1);
    near(b.x, 0.1); near(b.y, 0.3); near(b.x + b.w, 0.5); near(b.y + b.h, 0.6);
  });
  it("never turn inside out", () => {
    const b = dragBox(box, "se", -1, -1);
    near(b.w, MIN_SIDE); near(b.h, MIN_SIDE); near(b.x, 0.2);
  });
  it("can be drawn in any direction; a click draws nothing", () => {
    const b = drawnBox(0.5, 0.6, 0.1, 0.2)!;
    near(b.x, 0.1); near(b.y, 0.2); near(b.w, 0.4); near(b.h, 0.4);
    assert.equal(drawnBox(0.5, 0.5, 0.501, 0.9), null);
  });
});
