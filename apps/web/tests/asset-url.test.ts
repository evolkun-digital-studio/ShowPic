import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { assetUrl } from "../src/lib/asset-url.ts";

describe("assetUrl", () => {
  it("passes absolute, protocol-relative and root-relative URLs through unchanged", () => {
    assert.equal(assetUrl("https://cdn.example/a.png", "https://base"), "https://cdn.example/a.png");
    assert.equal(assetUrl("//cdn.example/a.png", "https://base"), "//cdn.example/a.png");
    assert.equal(assetUrl("/static/a.png", "https://base"), "/static/a.png");
  });

  it("joins a storage key onto the base with exactly one slash", () => {
    assert.equal(assetUrl("library/a.png", "https://base/"), "https://base/library/a.png");
    assert.equal(assetUrl("library/a.png", " https://base// "), "https://base/library/a.png");
  });

  it("returns undefined, not a broken URL, when no base is configured", () => {
    assert.equal(assetUrl("library/a.png", ""), undefined);
    assert.equal(assetUrl("library/a.png", "   "), undefined);
  });
});
