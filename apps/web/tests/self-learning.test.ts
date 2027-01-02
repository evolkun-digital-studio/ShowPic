import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";
import { toggleSignal } from "../src/lib/feedback.ts";
import { changedAt, loadSelfLearning, saveSelfLearning, type SelfLearning } from "../src/lib/self-learning.ts";

const state = (over: Partial<SelfLearning> = {}): SelfLearning =>
  ({ enabled: false, revision: 3, updated_at: "2026-12-30T10:00:00Z", status: "off", status_reason: "", ...over });
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });

function server(...answers: (Response | Error)[]) {
  const calls: { path: string; init?: RequestInit }[] = [];
  const fetcher = async (path: string, init?: RequestInit) => {
    calls.push({ path, init });
    const answer = answers.shift();
    if (!answer) throw new Error("unexpected request");
    if (answer instanceof Error) throw answer;
    return answer;
  };
  return { calls, fetcher };
}

describe("saveSelfLearning", () => {
  it("sends the wanted state with the revision it was based on, once", async () => {
    const s = server(json(state({ enabled: true, revision: 4, status: "collecting" })));
    const result = await saveSelfLearning(s.fetcher, true, 3);
    assert.equal(result.error, null);
    assert.equal(result.state?.enabled, true);
    assert.equal(s.calls.length, 1);
    assert.equal(s.calls[0].init?.method, "PATCH");
    assert.deepEqual(JSON.parse(String(s.calls[0].init?.body)), { enabled: true, expected_revision: 3 });
  });

  it("shows the server's reason and the stored state after a stale edit", async () => {
    const s = server(json({ error: { message: "Changed by someone else" } }, 409), json(state({ enabled: true, revision: 9 })));
    const result = await saveSelfLearning(s.fetcher, true, 3);
    assert.equal(result.error, "Changed by someone else");
    assert.equal(result.state?.revision, 9);
  });

  it("goes back to the stored state when the network fails", async () => {
    const s = server(new Error("offline"), json(state()));
    const result = await saveSelfLearning(s.fetcher, true, 3);
    assert.ok(result.error);
    assert.equal(result.state?.enabled, false);
  });

  it("claims no state when the stored one can't be read either", async () => {
    const s = server(json({}, 500), new Error("offline"));
    const result = await saveSelfLearning(s.fetcher, true, 3);
    assert.ok(result.error);
    assert.equal(result.state, null);
  });

  it("reports a failed load", async () => {
    await assert.rejects(loadSelfLearning(server(json({}, 503)).fetcher));
  });
});

describe("the admin page", () => {
  const read = (p: string) => readFileSync(new URL(p, import.meta.url), "utf8");
  const page = read("../src/app/admin/(protected)/settings/page.tsx");

  it("has one labelled switch with the agreed helper text", () => {
    assert.equal(page.match(/role="switch"/g)?.length, 1);
    assert.match(page, />Self-learning</);
    assert.ok(page.includes("Use eligible feedback to improve best-shot ranking and apply fixed correction instructions. Turning this off returns new shoots to standard generation."));
  });

  it("is reachable through the admin proxy and the admin navigation", () => {
    assert.match(read("../src/app/internal/admin/backend/[...path]/route.ts"), /"settings"/);
    assert.match(read("../src/app/admin/(protected)/layout.tsx"), /href="\/admin\/settings"/);
  });

  it("says when the setting was never changed", () => {
    assert.equal(changedAt(null), "Never changed");
    assert.equal(changedAt("nonsense"), "Unknown");
  });
});

describe("toggleSignal", () => {
  it("never holds a contradiction and can be taken back", () => {
    assert.deepEqual(toggleSignal([], "like"), ["like"]);
    assert.deepEqual(toggleSignal(["like"], "like"), []);
    assert.deepEqual(toggleSignal(["like"], "dislike"), ["dislike"]);
    assert.deepEqual(toggleSignal(["like"], "wrong_colour"), ["dislike", "wrong_colour"]);
    assert.deepEqual(toggleSignal(["dislike", "wrong_colour"], "wrong_colour"), ["dislike"]);
    assert.deepEqual(toggleSignal(["dislike", "wrong_colour"], "like"), ["like"]);
  });
});
