import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { garmentUploadFiles } from "../src/lib/workspace.ts";

describe("garment upload source order", () => {
  it("submits a single source key for a front-only upload", () => {
    assert.deepEqual(garmentUploadFiles("front"), ["front"]);
  });
  it("keeps the back source separate and after the front", () => {
    assert.deepEqual(garmentUploadFiles("front", "back"), ["front", "back"]);
  });
});
