// Run: npm test   (node --test, native TypeScript type stripping; no extra dependencies)
// Regression: an expired/missing token silently turned /shoot into demo mode and showed MOCK_RESULTS as if they
// were generated from the user's real garment.
import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { createSessionStore, EXPIRED_KEY, loginHref, safeNext, TOKEN_KEY } from "../src/lib/session.ts";
import { authFetch } from "../src/lib/http.ts";
import {
  modeFromSearch, readPath, shootPath, StudioAuthError, StudioModeError, uploadPath,
} from "../src/lib/studio-mode.ts";

/** One browser origin's localStorage. */
function memoryStorage(init: Record<string, string> = {}) {
  const m = new Map(Object.entries(init));
  return {
    getItem: (k: string) => m.get(k) ?? null,
    setItem: (k: string, v: string) => void m.set(k, v),
    removeItem: (k: string) => void m.delete(k),
    raw: m,
  };
}

function fakeFetch(statusFor: (auth: string | null) => number) {
  const calls: (string | null)[] = [];
  const impl = (async (_url: string, init?: RequestInit) => {
    const auth = new Headers(init?.headers).get("Authorization");
    calls.push(auth);
    return new Response("{}", { status: statusFor(auth) });
  }) as typeof fetch;
  return { impl, calls };
}

const searchOf = (q: string) => new URLSearchParams(q);

describe("authenticated", () => {
  it("valid token -> real API with bearer header, live paths", async () => {
    const storage = memoryStorage({ [TOKEN_KEY]: "good" });
    const store = createSessionStore(() => storage);
    const { impl, calls } = fakeFetch(() => 200);
    const res = await authFetch(store, "/api/v1/credits", {}, impl);
    assert.equal(res.status, 200);
    assert.deepEqual(calls, ["Bearer good"]);
    assert.equal(store.getStatus(), "authenticated");
    assert.equal(uploadPath("live", store.getStatus()), "live");
    assert.equal(shootPath("live", store.getStatus(), "8ded3e8c-a548-4c1b-aa97-fea759a226fc"), "live");
  });
});

describe("no token", () => {
  it("requires authentication instead of entering demo", () => {
    const store = createSessionStore(() => memoryStorage());
    assert.equal(store.getStatus(), "unauthenticated");
    assert.throws(() => uploadPath("live", store.getStatus()), (e) => e instanceof StudioAuthError && e.status === "unauthenticated");
  });

  it("different browser origin (empty storage) is unauthenticated, not demo, even if another origin has a token", () => {
    const localhost = createSessionStore(() => memoryStorage({ [TOKEN_KEY]: "t" }));
    const otherOrigin = createSessionStore(() => memoryStorage());
    assert.equal(localhost.getStatus(), "authenticated");
    assert.equal(otherOrigin.getStatus(), "unauthenticated");
    assert.throws(() => uploadPath(modeFromSearch(searchOf("")), otherOrigin.getStatus()), StudioAuthError);
  });

  it("server-side (no window storage) is unauthenticated", () => {
    assert.equal(createSessionStore(() => null).getStatus(), "unauthenticated");
  });
});

describe("expired token", () => {
  it("401 clears the token and enters the session-expired state", async () => {
    const storage = memoryStorage({ [TOKEN_KEY]: "old" });
    const store = createSessionStore(() => storage);
    const { impl } = fakeFetch(() => 401);
    const res = await authFetch(store, "/api/v1/credits", {}, impl);
    assert.equal(res.status, 401);
    assert.equal(storage.getItem(TOKEN_KEY), null);
    assert.equal(storage.getItem(EXPIRED_KEY), "1");
    assert.equal(store.getStatus(), "expired");
    assert.throws(() => uploadPath("live", store.getStatus()), (e) => e instanceof StudioAuthError && e.status === "expired");
  });

  it("background credits 401 notifies subscribers (ShootFlow re-renders) and blocks the next upload", async () => {
    const storage = memoryStorage({ [TOKEN_KEY]: "old" });
    const store = createSessionStore(() => storage);
    const seen: string[] = [];
    store.getStatus();
    store.subscribe(() => seen.push(store.getStatus())); // what useSyncExternalStore does
    await authFetch(store, "/api/v1/credits", {}, fakeFetch(() => 401).impl);
    assert.deepEqual(seen, ["expired"]);
    // the stale "signed in" UI cannot fall through to the demo: the live upload is refused
    assert.throws(() => uploadPath("live", store.getStatus()), StudioAuthError);
  });

  it("multiple simultaneous 401s cause one transition and one notification", async () => {
    const storage = memoryStorage({ [TOKEN_KEY]: "old" });
    const store = createSessionStore(() => storage);
    let notified = 0;
    store.getStatus();
    store.subscribe(() => notified++);
    const { impl } = fakeFetch(() => 401);
    await Promise.all(Array.from({ length: 5 }, () => authFetch(store, "/api/x", {}, impl)));
    assert.equal(notified, 1);
    assert.equal(store.getStatus(), "expired");
  });

  it("a late 401 for an old token does not sign out a user who has logged in again", async () => {
    const storage = memoryStorage({ [TOKEN_KEY]: "old" });
    const store = createSessionStore(() => storage);
    let release!: () => void;
    const gate = new Promise<void>((r) => (release = r));
    const slow = (async () => {
      await gate;
      return new Response("{}", { status: 401 });
    }) as typeof fetch;
    const pending = authFetch(store, "/api/x", {}, slow); // sent with "old"
    store.signIn("new");
    release();
    await pending;
    assert.equal(store.getStatus(), "authenticated");
    assert.equal(storage.getItem(TOKEN_KEY), "new");
  });

  it("a 401 for a request sent without a token does not invent an expiry", async () => {
    const store = createSessionStore(() => memoryStorage());
    await authFetch(store, "/api/x", {}, fakeFetch(() => 401).impl);
    assert.equal(store.getStatus(), "unauthenticated");
  });

  it("page refresh after expiration still shows the session-expired state", async () => {
    const storage = memoryStorage({ [TOKEN_KEY]: "old" });
    await authFetch(createSessionStore(() => storage), "/api/x", {}, fakeFetch(() => 401).impl);
    const afterReload = createSessionStore(() => storage); // new page load, same origin storage
    assert.equal(afterReload.getStatus(), "expired");
    afterReload.signIn("fresh");
    assert.equal(createSessionStore(() => storage).getStatus(), "authenticated");
    assert.equal(storage.getItem(EXPIRED_KEY), null);
  });

  it("sign-out is unauthenticated, not expired", () => {
    const store = createSessionStore(() => memoryStorage({ [TOKEN_KEY]: "t" }));
    store.signOut();
    assert.equal(store.getStatus(), "unauthenticated");
  });

  it("another tab's change is picked up by sync()", () => {
    const storage = memoryStorage({ [TOKEN_KEY]: "t" });
    const store = createSessionStore(() => storage);
    assert.equal(store.getStatus(), "authenticated");
    storage.removeItem(TOKEN_KEY);
    storage.setItem(EXPIRED_KEY, "1");
    store.sync();
    assert.equal(store.getStatus(), "expired");
  });
});

describe("demo is explicit", () => {
  it("only ?demo=1 selects demo", () => {
    assert.equal(modeFromSearch(searchOf("demo=1")), "demo");
    assert.equal(modeFromSearch(searchOf("")), "live");
    assert.equal(modeFromSearch(searchOf("demo=true")), "live");
    assert.equal(modeFromSearch(searchOf("shoot=mock-abc")), "live");
  });

  it("explicit demo -> mock flow, whatever the session", () => {
    for (const status of ["authenticated", "unauthenticated", "expired"] as const) {
      assert.equal(uploadPath("demo", status), "demo");
      assert.equal(shootPath("demo", status, "mock-apparel-x1"), "demo");
    }
    assert.equal(readPath("mock-abc"), "demo");
  });

  it("a real garment can never become a mock shoot", () => {
    const real = "b0057ed7-b1b8-4eee-aea8-228e208f15e8";
    assert.throws(() => shootPath("demo", "authenticated", real), StudioModeError);
    for (const status of ["unauthenticated", "expired"] as const) {
      assert.throws(() => shootPath("live", status, real), StudioAuthError); // auth error, not "demo"
    }
    assert.equal(shootPath("live", "authenticated", real), "live");
  });

  it("a demo garment cannot be sent to the real back end", () => {
    assert.throws(() => shootPath("live", "authenticated", "mock-apparel-x1"), StudioModeError);
  });

  it("no input combination maps live mode to the demo path", () => {
    for (const status of ["authenticated", "unauthenticated", "expired"] as const) {
      for (const id of ["mock-apparel-1", "b0057ed7-b1b8-4eee-aea8-228e208f15e8"]) {
        let path: string | null = null;
        try {
          path = shootPath("live", status, id);
        } catch {
          /* refused */
        }
        assert.notEqual(path, "demo");
      }
      try {
        assert.notEqual(uploadPath("live", status), "demo");
      } catch (e) {
        assert.ok(e instanceof StudioAuthError);
      }
    }
  });
});

describe("login links", () => {
  it("returns to the page after login, without open redirects", () => {
    assert.equal(loginHref("/shoot", true), "/login?next=%2Fshoot&expired=1");
    assert.equal(safeNext("/shoot?shoot=abc"), "/shoot?shoot=abc");
    assert.equal(safeNext("https://evil.example"), "/");
    assert.equal(safeNext("//evil.example"), "/");
    assert.equal(safeNext("/\\evil.example"), "/");
    assert.equal(safeNext(null), "/");
  });
});
