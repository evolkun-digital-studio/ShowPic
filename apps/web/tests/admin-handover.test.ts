import assert from "node:assert/strict";
import { test } from "node:test";
import { endOtherAdmin } from "../src/lib/admin-handover.ts";

async function calls(admin: { status: number; user_id?: string }, me: () => Promise<{ user_id: string }>) {
  const made: string[] = [];
  await endOtherAdmin(me, (async (_url: string, init?: RequestInit) => {
    made.push(init?.method ?? "GET");
    return Response.json({ user_id: admin.user_id }, { status: init?.method ? 200 : admin.status });
  }) as typeof fetch);
  return made;
}

test("logging in as somebody else ends the administrator session in this browser", async () => {
  assert.deepEqual(await calls({ status: 200, user_id: "admin" }, async () => ({ user_id: "customer" })), ["GET", "DELETE"]);
});
test("an administrator who uses the customer side with the same account stays logged in", async () => {
  assert.deepEqual(await calls({ status: 200, user_id: "a" }, async () => ({ user_id: "a" })), ["GET"]);
});
test("nothing happens without an administrator, and an unclear answer ends the session", async () => {
  assert.deepEqual(await calls({ status: 401 }, async () => ({ user_id: "c" })), ["GET"]);
  assert.deepEqual(await calls({ status: 200, user_id: "a" }, async () => { throw new Error("offline"); }), ["GET", "DELETE"]);
  await endOtherAdmin(async () => ({ user_id: "c" }), (async () => { throw new Error("offline"); }) as typeof fetch);
});
