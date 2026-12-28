// Regression (audit 2026-12-28): the upload step defaulted to "Top", so jeans uploaded without a choice were
// dressed as a top (a denim jacket). The garment type is now a required choice with no fallback.
import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { BACKEND_CATEGORY, CATEGORIES, CATEGORY_REQUIRED, toBackendCategory } from "../src/config/studio.ts";
import type { ApparelCategory } from "../src/lib/types.ts";

describe("garment category is required", () => {
  for (const missing of [null, undefined, "" as ApparelCategory, "Shoes" as ApparelCategory]) {
    it(`refuses ${JSON.stringify(missing)} instead of sending "top"`, () => {
      assert.throws(() => toBackendCategory(missing), { message: CATEGORY_REQUIRED });
    });
  }

  // Exactly what each choice is sent as. These must be categories the API accepts (garments/router.py CATEGORIES).
  const expected: Record<ApparelCategory, string> = {
    Dress: "dress", Top: "top", Bottom: "trousers", Set: "other", Outerwear: "jacket",
  };
  for (const c of CATEGORIES) {
    it(`sends ${c} as ${expected[c]}, unchanged`, () => {
      assert.equal(toBackendCategory(c), expected[c]);
      assert.equal(BACKEND_CATEGORY[c], expected[c]);
    });
  }

  it("offers every mapped category and nothing the back end does not support", () => {
    assert.deepEqual([...CATEGORIES].sort(), Object.keys(expected).sort());
  });
});
