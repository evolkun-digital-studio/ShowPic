import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";
import { filterReferences, modelShootBody, offeredFilters, usable, type ModelReference } from "../src/lib/model-shoot.ts";

const input = { apparelId: "g-1", modelId: "m-1", styleId: "red_studio", presetId: "p-1", shots: 1 };
const row = (style_id: string, compatible: boolean, filters: ModelReference["filters"]): ModelReference =>
  ({ style_id, name: style_id, compatible, reason: null, message: null, filters });

describe("modelShootBody", () => {
  it("names the mode, the model and the photo, and never the locked mode", () => {
    const body = modelShootBody(input) as Record<string, unknown>;
    assert.equal(body.generation_mode, "MODEL_IDENTITY_REFERENCE");
    assert.equal(body.model_identity_id, "m-1");
    assert.equal(body.style_id, "red_studio");
    assert.equal("reference_locked" in body, false);
    assert.equal("look" in body, false);
  });
  it("needs a model and a photo", () => {
    assert.throws(() => modelShootBody({ ...input, modelId: "" }), /model/);
    assert.throws(() => modelShootBody({ ...input, styleId: "none" }), /photo/);
  });
});

describe("reference picker", () => {
  const rows = [row("a", true, ["full_body", "studio"]), row("b", true, ["half_body", "outdoor"]), row("c", false, ["sitting"])];
  it("offers only photos the server allows and filters that show something", () => {
    assert.deepEqual(usable(rows).map((r) => r.style_id), ["a", "b"]);
    assert.deepEqual(usable(undefined), []);
    assert.deepEqual(offeredFilters(usable(rows)).map((f) => f.id), ["all", "full_body", "half_body", "studio", "outdoor"]);
    assert.deepEqual(filterReferences(usable(rows), "outdoor").map((r) => r.style_id), ["b"]);
  });
});

describe("customer screens", () => {
  it("offer two collections and no other choice about the person", () => {
    const page = readFileSync(new URL("../src/app/shoot/model/ModelShootFlow.tsx", import.meta.url), "utf8");
    assert.match(page, /\{ id: "female", label: "Female" \}, \{ id: "male", label: "Male" \}/);
    assert.doesNotMatch(page, /skin tone|ethnicity|body type|hair colour|MOCK_MODELS/i);
  });
});
