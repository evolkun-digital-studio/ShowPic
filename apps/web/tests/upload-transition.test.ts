// Regression: adding the optional back-photo input changed every front-photo selection into a local-only
// selection. Bottom/pants never reached uploadApparel and the flow stayed on Upload.
import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { BACKEND_CATEGORY, frontUploadAction } from "../src/config/studio.ts";

describe("garment upload transition", () => {
  it("submits a front-only photo immediately, including for Bottom/pants", () => {
    assert.equal(BACKEND_CATEGORY.Bottom, "trousers");
    assert.equal(frontUploadAction(false), "submit");
  });

  it("collects files first only when the user explicitly opts into a back photo", () => {
    assert.equal(frontUploadAction(true), "collect");
  });
});
