import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { confirmationValidationMessage, extractedDetails, monitorScan, parseColourNames, rejectionMessage, scanCheck, type GarmentAnalysis, type ScanCheck } from "../src/lib/garment-scan.ts";

const accepted: GarmentAnalysis = { status: "ACCEPTED", object_detected: "Shirt", category: "upper_body",
  subcategory: "shirt", can_proceed: true, rejection_reason: null, confidence: null };

describe("authoritative garment scanning", () => {
  it("retains every colour from a multicolour scan and reports actionable confirmation errors", () => {
    const colours = "multicolor, cream, green, pink, blue, orange, purple, black";
    assert.deepEqual(parseColourNames(colours), colours.split(", "));
    assert.deepEqual(parseColourNames("blue, Blue, , white "), ["blue", "white"]);
    assert.equal(parseColourNames(Array.from({ length: 16 }, (_, i) => `colour ${i}`).join(",")).length, 16);
    assert.throws(() => parseColourNames(Array.from({ length: 17 }, (_, i) => `colour ${i}`).join(",")), /up to 16 colour names/);
    assert.equal(confirmationValidationMessage({ errors: [{ loc: ["body", "colour_names"], msg: "Too many colours" }] }), "Colour names: Too many colours");
    assert.equal(confirmationValidationMessage(null), null);
  });
  it("requires both VERIFIED state and an accepted decision", () => {
    for (const status of ["ready", "UPLOADED", "SCANNING", "CLASSIFYING", "ANALYSING", "QUALITY_CHECK", "FAILED", "NEEDS_REVIEW", "REJECTED"])
      assert.notEqual(scanCheck({ status, Apparel_json: { analysis: accepted } }).status, "ready");
    assert.equal(scanCheck({ status: "VERIFIED" }).status, "rejected");
    assert.equal(scanCheck({ status: "VERIFIED", Apparel_json: { analysis: accepted } }).status, "ready");
    assert.equal(scanCheck({ status: "VERIFIED", Apparel_json: { analysis: { ...accepted, can_proceed: false } } }).status, "rejected");
  });
  it("keeps backend stages pending and exposes quality warnings", () => {
    const check = scanCheck({ status: "QUALITY_CHECK", input_quality: { warnings: ["low_resolution"] } });
    assert.equal(check.status, "pending");
    assert.deepEqual(check.warnings, ["low_resolution"]);
  });
  it("explains the detected frying pan and failures without claiming it is a garment", () => {
    const check = scanCheck({ status: "REJECTED", Apparel_json: { analysis: { ...accepted, object_detected: "Frying pan",
      status: "REJECTED", can_proceed: false, rejection_reason: "NON_GARMENT_OBJECT" } } });
    assert.equal(rejectionMessage(check), "This looks like a frying pan. Please upload a clothing item or supported footwear to continue.");
    assert.equal(rejectionMessage({ status: "rejected", state: "FAILED", issues: [], warnings: [] }),
      "We couldn't complete the scan. Please try again.");
  });
  it("fills detected details without inventing missing attributes", () => {
    assert.deepEqual(extractedDetails(), { colours: "", material: "", pattern: "", mustKeep: [], notes: "" });
    const d = extractedDetails({ ...accepted, primary_colour: "Blue", material: "Denim", sleeve_length: "Full length" });
    assert.equal(d.colours, "Blue"); assert.equal(d.material, "Denim"); assert.equal(d.notes, "Sleeves: Full length");
  });
  it("uses actual streaming stages and stops at a rejected product without polling", async () => {
    const stages: string[] = [];
    const result = await monitorScan({
      stream: async (_s, receive) => {
        receive({ status: "CLASSIFYING" });
        receive({ status: "REJECTED" });
      },
      read: async () => { assert.fail("terminal stream must not poll"); },
      onProgress: (c) => stages.push(c.state!),
    });
    assert.deepEqual(stages, ["CLASSIFYING", "REJECTED"]);
    assert.equal(result.status, "rejected");
  });
  it("falls back to polling and only becomes ready on a verified server decision", async () => {
    const states = ["ANALYSING", "QUALITY_CHECK", "VERIFIED"];
    const seen: ScanCheck[] = [];
    const result = await monitorScan({ pollDelayMs: 1,
      stream: async () => { throw Error("SSE unavailable"); },
      read: async () => ({ status: states.shift()!, Apparel_json: { analysis: accepted } }),
      onProgress: (c) => seen.push(c),
    });
    assert.deepEqual(seen.map((c) => c.status), ["pending", "pending", "ready"]);
    assert.equal(result.status, "ready");
  });
  it("ignores an old image's result when replacement cancels an in-flight read", async () => {
    const controller = new AbortController();
    let deliveries = 0;
    const result = monitorScan({ signal: controller.signal, stream: async () => {},
      read: async () => {
        controller.abort();
        return { status: "VERIFIED", Apparel_json: { analysis: accepted } };
      }, onProgress: () => deliveries++,
    });
    await assert.rejects(result, { name: "AbortError" });
    assert.equal(deliveries, 0);
  });
  it("returns a retryable failure on a transport failure or scan timeout", async () => {
    const failed = await monitorScan({ stream: async () => {}, read: async () => { throw Error("offline"); } });
    assert.equal(failed.state, "FAILED");
    const timedOut = await monitorScan({ timeoutMs: 5, pollDelayMs: 10,
      stream: async () => {}, read: async () => ({ status: "CLASSIFYING" }) });
    assert.equal(timedOut.state, "FAILED");
    assert.equal(timedOut.status, "rejected");
  });
});
