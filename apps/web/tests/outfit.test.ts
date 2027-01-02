import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { bottomAllowsContinue, bottomBackendCategory, canAddBottom, BOTTOM_TYPES } from "../src/lib/outfit.ts";
import { lockedShootBody } from "../src/lib/locked-shoot.ts";

const input = { apparelId: "g-1", presetId: "p-1", styleId: "red_studio", shots: 2 };

describe("top + bottom", () => {
  it("offers a bottom only with a top or outerwear", () => {
    assert.equal(canAddBottom("Top"), true);
    assert.equal(canAddBottom("Outerwear"), true);
    for (const c of ["Dress", "Bottom", "Set", null, undefined, ""]) assert.equal(canAddBottom(c), false, String(c));
  });

  it("maps every bottom type to a lower-body back-end category, and refuses none", () => {
    assert.deepEqual(BOTTOM_TYPES.map((t) => bottomBackendCategory(t.id)), ["trousers", "jeans", "skirt"]);
    assert.throws(() => bottomBackendCategory(null));
  });

  it("blocks the flow while the bottom is checking or rejected, never drops it silently", () => {
    assert.equal(bottomAllowsContinue("none"), true);
    assert.equal(bottomAllowsContinue("ready"), true);
    assert.equal(bottomAllowsContinue("checking"), false);
    assert.equal(bottomAllowsContinue("rejected"), false);
  });

  it("sends bottom_apparel_id only when a bottom was added", () => {
    assert.equal("bottom_apparel_id" in lockedShootBody(input), false);
    assert.equal("bottom_apparel_id" in lockedShootBody({ ...input, bottomApparelId: null }), false);
    assert.equal(lockedShootBody({ ...input, bottomApparelId: "b-1" }).bottom_apparel_id, "b-1");
  });
});
