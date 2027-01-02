import assert from "node:assert/strict";
import { test } from "node:test";
import { authFetch, createRefresh, freshToken } from "../src/lib/http.ts";
import { createSessionStore, loginOf, secondsLeft, TOKEN_KEY } from "../src/lib/session.ts";

const jwt = (claims: object) => `x.${Buffer.from(JSON.stringify(claims)).toString("base64url")}.y`;

function setup(start: string, answers: { refresh: () => Response; valid: string[] }) {
  const kv = new Map([[TOKEN_KEY, start]]);
  const store = createSessionStore(() => ({ getItem: (k) => kv.get(k) ?? null, setItem: (k, v) => void kv.set(k, v), removeItem: (k) => void kv.delete(k) }));
  const calls: string[] = [];
  const impl = (async (url: string, init?: RequestInit) => {
    if (url === "/refresh") { calls.push("refresh"); assert.equal(new Headers(init?.headers).get("X-Requested-With"), "drapecam"); await new Promise((r) => setTimeout(r, 5)); return answers.refresh(); }
    const token = new Headers(init?.headers).get("Authorization")?.slice(7) ?? "";
    calls.push(token);
    return new Response("{}", { status: answers.valid.includes(token) ? 200 : 401 });
  }) as typeof fetch;
  return { store, calls, impl, refresh: createRefresh(store, "/refresh", impl) };
}

test("requests that fail together renew the token once and are repeated", async () => {
  const s = setup("old", { refresh: () => Response.json({ access_token: "new" }), valid: ["new"] });
  const results = await Promise.all([1, 2, 3].map(() => authFetch(s.store, "/data", {}, s.impl, s.refresh)));
  assert.deepEqual(results.map((r) => r.status), [200, 200, 200]);
  assert.equal(s.calls.filter((c) => c === "refresh").length, 1);
  assert.equal(s.store.getToken(), "new");
  assert.equal(s.store.getStatus(), "authenticated");
});

test("a refused renewal ends the session", async () => {
  const s = setup("old", { refresh: () => new Response("{}", { status: 401 }), valid: [] });
  assert.equal((await authFetch(s.store, "/data", {}, s.impl, s.refresh)).status, 401);
  assert.equal(s.store.getStatus(), "expired");
});

test("a server error while renewing signs nobody out", async () => {
  const s = setup("old", { refresh: () => new Response("{}", { status: 503 }), valid: [] });
  assert.equal((await authFetch(s.store, "/data", {}, s.impl, s.refresh)).status, 401);
  assert.equal(s.store.getStatus(), "authenticated");
});

test("signing out during a renewal wins", async () => {
  const s = setup("old", { refresh: () => Response.json({ access_token: "new" }), valid: ["new"] });
  const pending = authFetch(s.store, "/data", {}, s.impl, s.refresh);
  await new Promise((r) => setTimeout(r, 1));
  s.store.signOut();
  await pending;
  assert.equal(s.store.getToken(), null);
});

test("a token that is about to end is renewed before it is used in an address", async () => {
  const now = Date.now() / 1000;
  const old = jwt({ exp: now + 20, sid: "s1" });
  const fresh = jwt({ exp: now + 900, sid: "s1" });
  const s = setup(old, { refresh: () => Response.json({ access_token: fresh }), valid: [] });
  assert.equal(await freshToken(s.store, s.refresh), fresh);
  assert.equal(await freshToken(s.store, s.refresh), fresh);
  assert.equal(s.calls.length, 1);
  assert.equal(loginOf(old), loginOf(fresh)); // one login, so nothing that depends on it starts over
  assert.equal(loginOf("opaque"), "opaque");
  assert.ok(secondsLeft(fresh) > 800 && secondsLeft("opaque") === Infinity);
});
