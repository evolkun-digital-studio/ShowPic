import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";
import { lockedShootBody, selectableStyles, type ReferenceCompatibility } from "../src/lib/locked-shoot.ts";

const input = { apparelId: "g-1", presetId: "p-1", styleId: "red_studio", shots: 2 };

describe("lockedShootBody", () => {
  it("sends only the garment, the library photo, the preset and the count", () => {
    assert.deepEqual(lockedShootBody(input), {
      Apparel_id: "g-1",
      preset_id: "p-1",
      num_images: 2,
      prompt_mode: "realistic",
      style_id: "red_studio",
      reference_locked: true,
    });
  });

  it("never carries a customisation field, whatever the caller passes in", () => {
    const sneaky = { ...input, gender: "man", skinTone: "fair", camera: "side", light: "flash", look: { hair: "buzz" } };
    const body = lockedShootBody(sneaky) as Record<string, unknown>;
    for (const key of ["look", "camera", "light", "style_strength", "copy_look", "brand_model_id", "custom_prompt",
      "gender", "skin_tone", "age", "body_type", "hair", "vary_model"]) {
      assert.equal(key in body, false, key);
    }
  });

  it("refuses a shoot without a library photo", () => {
    assert.throws(() => lockedShootBody({ ...input, styleId: "" }));
    assert.throws(() => lockedShootBody({ ...input, styleId: "none" }));
  });
});

describe("selectableStyles", () => {
  const v = (style_id: string, compatible: boolean): ReferenceCompatibility =>
    ({ style_id, name: style_id, compatible, reason: compatible ? null : "garment_cut_off", message: null });

  it("offers only photos the server marked compatible", () => {
    assert.deepEqual([...selectableStyles(["a", "b", "c"], [v("a", true), v("b", false)])], ["a"]);
  });

  it("offers nothing until the server has answered", () => {
    assert.equal(selectableStyles(["a"], undefined).size, 0);
  });
});

describe("/shoot customer workflow", () => {
  const flow = readFileSync(new URL("../src/app/(app)/shoot/ShootFlow.tsx", import.meta.url), "utf8");
  const config = readFileSync(new URL("../src/config/shoot-flow.ts", import.meta.url), "utf8");

  it("has no model, look, camera or light customisation step", () => {
    for (const removed of [
      "setGender", "setTone", "setAge", "setBodyType", "setHair", "setVaryModel", "setLight", "setCamera",
      "setOwnDirection", "setCopyLook", "lookOptions", "LookPicker", "Skin tone", "Body type", "Camera angle",
      "Lighting", "Who should wear it", "Head coverings", "Set my own light",
    ]) {
      assert.equal(flow.includes(removed), false, removed);
    }
    assert.match(flow, / Reference photo<\/h2>/); // the one choice: a library photo
  });

  it("offers library photos only, no plain custom backgrounds", () => {
    assert.match(flow, /useLibrary\(\)/);
    assert.match(flow, /<ReferenceImage entry=\{entry\}/);
    assert.equal(config.includes('styleId: "none"'), false);
    for (const removed of ["GENDERS", "TONES", "TONE_IMAGES", "LIGHTS", "CAMERA_ANGLES"]) {
      assert.match(flow, /useLibrary\(\)/);
    assert.match(flow, /<ReferenceImage entry=\{entry\}/);
    assert.equal(config.includes(`export const ${removed}`), false, removed);
    }
  });

  it("builds every live shoot request with lockedShootBody", () => {
    assert.match(flow, /const body = lockedShootBody\(/);
    assert.match(flow, /api\.createShoot\(body, attempt\.current\.key\)/);
    for (const removed of ["skin_tone:", "body_type:", "vary_model:", "style_strength", "copy_look", "DEFAULT_LOOK"]) {
      assert.equal(flow.includes(removed), false, removed);
    }
  });
});
