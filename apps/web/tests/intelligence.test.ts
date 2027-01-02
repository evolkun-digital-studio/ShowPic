import assert from "node:assert/strict";
import test from "node:test";
import { intelligenceJson, parseObservationImport, intelligenceSwitches } from "../src/lib/intelligence.ts";

test("source import rejects empty or oversized batches and accepts both documented shapes", () => {
  assert.throws(() => parseObservationImport("[]"));
  assert.throws(() => parseObservationImport(JSON.stringify(Array(201).fill({}))));
  assert.deepEqual(parseObservationImport('[{"external_id":"a"}]'), { records: [{ external_id: "a" }] });
  assert.deepEqual(parseObservationImport('{"records":[{}]}'), { records: [{}] });
});

test("admin API errors are visible and unavailable automation cannot be switched on", async () => {
  await assert.rejects(intelligenceJson(new Response(JSON.stringify({ error: { message: "Source permission required" } }), { status: 422 })), /Source permission/);
  await assert.rejects(intelligenceJson(new Response("", { status: 503 })), /503/);
  assert.equal(intelligenceSwitches.find(([key]) => key === "automatic_deployment")?.[2], false);
  assert.equal(intelligenceSwitches.find(([key]) => key === "online_learning")?.[2], true);
});
