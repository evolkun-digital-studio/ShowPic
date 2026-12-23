import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { classifyGarment, waitForGarment } from "../src/lib/garment-wait.ts";

function fakeClock() {
  let t = 0;
  return { now: () => t, sleep: async (ms: number) => void (t += ms) };
}

describe("garment analysis wait", () => {
  it("resolves ready", async () => {
    const states = [{ status: "analysing" }, { status: "analysing" }, { status: "ready", warnings: ["blur"] }];
    const clock = fakeClock();
    const r = await waitForGarment(async () => states.shift()!, clock);
    assert.deepEqual(r, { status: "ready", issues: [], warnings: ["blur"] });
  });

  it("separates 'analysis could not finish' (retryable) from photo rejections", () => {
    assert.equal(classifyGarment({ status: "rejected", issues: ["analysis_failed"] })?.status, "analysis_failed");
    assert.equal(classifyGarment({ status: "rejected", issues: ["analysis_unavailable"] })?.status, "analysis_failed");
    assert.equal(classifyGarment({ status: "rejected", issues: ["too_small"] })?.status, "rejected");
    assert.equal(classifyGarment({ status: "analysing" }), null);
  });

  it("never polls forever: times out", async () => {
    const clock = fakeClock();
    let polls = 0;
    const r = await waitForGarment(async () => (polls++, { status: "analysing" }), {
      ...clock, timeoutMs: 10_000, intervalMs: 1_000,
    });
    assert.equal(r.status, "timed_out");
    assert.ok(polls <= 11, `polled ${polls} times`);
  });

  it("stops when aborted", async () => {
    const ac = new AbortController();
    ac.abort();
    await assert.rejects(waitForGarment(async () => ({ status: "analysing" }), { signal: ac.signal }));
  });
});
