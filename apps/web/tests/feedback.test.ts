import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";
import { COMMENT_MAX, correctionNames, isUnsaved, type Correction, type Feedback } from "../src/lib/feedback.ts";
import { loadInsights, setWeakness } from "../src/lib/self-learning.ts";

const issue = (label: string): Correction => ({ category: "x", problem: "general", location: null, correction: "", label });

describe("written feedback", () => {
  it("knows when the text box differs from what is saved", () => {
    assert.equal(isUnsaved(null, "saved"), false);
    assert.equal(isUnsaved("saved ", "saved"), false); // the server trims
    assert.equal(isUnsaved("edited", "saved"), true);
    assert.equal(isUnsaved("", "saved"), true); // clearing it is a change
    assert.equal(isUnsaved("", null), false);
  });

  it("names each kind of correction once", () => {
    const f: Feedback = { available: true, signals: [], corrections: { issues: [issue("Colour"), issue("Colour"), issue("Sleeves")], not_applied: [] } };
    assert.equal(correctionNames(f), "Colour, Sleeves");
    assert.equal(correctionNames({ available: true, signals: [] }), "");
  });

  it("limits the box to what the server accepts, and saves unsaved text before regenerating", () => {
    const read = (p: string) => readFileSync(new URL(p, import.meta.url), "utf8");
    assert.equal(COMMENT_MAX, 1000);
    assert.match(read("../src/components/ImageFeedback.tsx"), /maxLength=\{COMMENT_MAX\}/);
    const page = read("../src/app/looks/[id]/page.tsx");
    assert.ok(page.indexOf("await saveDraft.current()") < page.indexOf("await regenerateLook("));
  });
});

describe("admin insights", () => {
  it("shows nothing when the server has none, and reports a failed change", async () => {
    assert.equal(await loadInsights(async () => new Response("{}", { status: 503 })), null);
    assert.equal(await loadInsights(async () => { throw new Error("offline"); }), null);
    await assert.rejects(setWeakness(async () => new Response("{}", { status: 404 }), "id", true));
  });
});
