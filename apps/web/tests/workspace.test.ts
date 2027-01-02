import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { activePath, inCollection, initials, memberSummary, outputActionAllowed, shootHref, verification } from "../src/lib/workspace.ts";
import { referencePreset } from "../src/config/shoot-flow.ts";

describe("workspace navigation", () => {
  it("marks descendants active on a segment boundary", () => {
    assert.equal(activePath("/gallery/female", "/gallery"), true);
    assert.equal(activePath("/shoots/a", "/shoots"), true);
    assert.equal(activePath("/shoots/a", "/shoot"), false);
    assert.equal(activePath("/garments-old", "/garments"), false);
  });
  it("carries original identifiers safely into the creation route", () => {
    const params = new URL(shootHref("g%1", "library/entry"), "http://localhost").searchParams;
    assert.equal(params.get("garment"), "g%1");
    assert.equal(params.get("reference"), "library/entry");
    assert.equal(shootHref(), "/shoot");
  });
});

describe("profile menu", () => {
  it("shortens names and emails to initials", () => {
    assert.equal(initials("Taylor"), "T");
    assert.equal(initials("  ada  king lovelace"), "AK");
    assert.equal(initials("test@example.com"), "T");
  });
  it("shows the role with a singular or plural member count", () => {
    assert.equal(memberSummary("owner", 1), "Owner · 1 member");
    assert.equal(memberSummary("admin", 2), "Admin · 2 members");
  });
});

describe("model collections", () => {
  it("uses metadata and keeps unclassified entries in All Models", () => {
    assert.equal(inCollection("man", "male"), true);
    assert.equal(inCollection("woman", "female"), true);
    assert.equal(inCollection("woman", "male"), false);
    for (const gender of ["androgynous", "", "unknown"]) {
      assert.equal(inCollection(gender, ""), true);
      assert.equal(inCollection(gender, "male"), false);
      assert.equal(inCollection(gender, "female"), false);
    }
  });
});

describe("photoshoot states", () => {
  it("distinguishes pending, failed and unknown verification from explicit acceptance", () => {
    assert.equal(verification(undefined, "generating"), "Verification pending");
    assert.equal(verification(true, "failed"), "Not verified");
    assert.equal(verification(false, "ready"), "Not verified");
    assert.equal(verification(undefined, "needs_review"), "Verification unknown");
    assert.equal(verification(true, "ready"), "Verification unknown");
    const passed = { checks: [{ verdict: "PASS" }, { verdict: "UNKNOWN", mandatory: false }] };
    const unknown = { checks: [{ verdict: "UNKNOWN" }] };
    const failed = { checks: [{ verdict: "FAIL" }] };
    assert.equal(verification(true, "ready", passed), "Verified");
    assert.equal(verification(true, "ready", unknown), "Verification unknown");
    assert.equal(verification(true, "ready", failed), "Not verified");
    assert.equal(outputActionAllowed(true, "ready", unknown, true), false);
    assert.equal(outputActionAllowed(true, "ready", undefined, true), false);
    assert.equal(outputActionAllowed(true, "ready", undefined, false), true);
    assert.equal(outputActionAllowed(true, "needs_review", unknown, true, true), true);
    assert.equal(outputActionAllowed(false, "needs_review", failed, true, true), false);
    assert.equal(outputActionAllowed(true, "generating", unknown, true, true), false);
  });
  it("uses server preset pricing and skips flat lay for unmapped references", () => {
    const preset = { id: "s", name: "Studio", slug: "studio-grey", kind: "studio", credits_per_image: 4, params: {} };
    const street = { ...preset, id: "t", slug: "street-lifestyle", credits_per_image: 7 };
    const flat = { ...preset, id: "f", slug: "flatlay", kind: "flatlay" };
    assert.equal(referencePreset([preset, street], "street_walk")?.credits_per_image, 7);
    assert.equal(referencePreset([flat, preset], "new_reference")?.id, "s");
    assert.equal(referencePreset([flat], "new_reference"), undefined);
  });
});
