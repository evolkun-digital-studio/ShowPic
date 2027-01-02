// The single source of truth for browser authentication. Framework-free (no React, no "@/" imports) so it can be
// unit-tested with `node --test`.
//
// Three states, never inferred from each other:
//   authenticated   - a token is stored
//   unauthenticated - no token and no record of one expiring (never signed in, signed out, or another browser origin)
//   expired         - the server rejected the stored token (401); the user must sign in again
// Demo mode is NOT a session state: it is an explicit choice made in the UI (see studio-mode.ts).

export const TOKEN_KEY = "studio_token";
export const EXPIRED_KEY = "studio_session_expired"; // survives a reload so the "session expired" message does too

export type SessionStatus = "authenticated" | "unauthenticated" | "expired";

type KV = Pick<Storage, "getItem" | "setItem" | "removeItem">;

export type SessionStore = {
  getToken(): string | null;
  getStatus(): SessionStatus;
  /** After a successful login/signup. Clears any "expired" marker. */
  signIn(token: string): void;
  /** User-initiated sign-out: unauthenticated, not expired. */
  signOut(): void;
  /** The server rejected `rejectedToken` (HTTP 401). Only the token that was actually sent can expire the session,
   * so a late 401 for an old token cannot sign out a user who has since logged in again. Idempotent: many
   * simultaneous 401s produce one transition and one notification. Returns true if this call changed the state. */
  expire(rejectedToken: string | null): boolean;
  subscribe(listener: () => void): () => void;
  /** Re-read storage (another tab signed in/out). */
  sync(): void;
};

export function createSessionStore(storage: () => KV | null): SessionStore {
  const listeners = new Set<() => void>();
  let status: SessionStatus | null = null;

  const read = (): SessionStatus => {
    const kv = storage();
    if (!kv) return "unauthenticated";
    if (kv.getItem(TOKEN_KEY)) return "authenticated";
    return kv.getItem(EXPIRED_KEY) ? "expired" : "unauthenticated";
  };
  const set = (next: SessionStatus) => {
    if (status === next) return false;
    status = next;
    listeners.forEach((l) => l());
    return true;
  };

  return {
    getToken: () => storage()?.getItem(TOKEN_KEY) ?? null,
    getStatus: () => (status ??= read()),
    signIn(token) {
      const kv = storage();
      kv?.setItem(TOKEN_KEY, token);
      kv?.removeItem(EXPIRED_KEY);
      set("authenticated");
    },
    signOut() {
      const kv = storage();
      kv?.removeItem(TOKEN_KEY);
      kv?.removeItem(EXPIRED_KEY);
      set("unauthenticated");
    },
    expire(rejectedToken) {
      const kv = storage();
      const current = kv?.getItem(TOKEN_KEY) ?? null;
      if (!rejectedToken || current !== rejectedToken) return false; // no token was sent, or a newer one exists
      kv?.removeItem(TOKEN_KEY);
      kv?.setItem(EXPIRED_KEY, "1");
      return set("expired");
    },
    subscribe(listener) {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    sync() {
      set(read());
    },
  };
}

/** What stays the same while a login lasts. The token itself is replaced every few minutes. */
export function loginOf(token: string | null): string | null {
  return token && ((claim(token, "sid") as string | undefined) ?? token);
}

/** Seconds until the token expires; Infinity when it does not say. */
export function secondsLeft(token: string, now = Date.now()): number {
  const exp = claim(token, "exp");
  return typeof exp === "number" ? exp - now / 1000 : Infinity;
}

function claim(token: string, name: string): unknown {
  try {
    return JSON.parse(atob(token.split(".")[1].replace(/-/g, "+").replace(/_/g, "/")))[name];
  } catch {
    return undefined;
  }
}

/** `/login?next=…` for a page; `expired` adds the "session expired" notice. */
export function loginHref(next: string, expired = false): string {
  const q = new URLSearchParams({ next });
  if (expired) q.set("expired", "1");
  return `/login?${q.toString()}`;
}

/** Only same-site paths are honoured after login (no open redirect). */
export function safeNext(next: string | null | undefined, fallback = "/"): string {
  return next && next.startsWith("/") && !next.startsWith("//") && !next.startsWith("/\\") ? next : fallback;
}

const browserStorage = (): KV | null => (typeof window === "undefined" ? null : window.localStorage);

/** The app-wide store. */
export const session = createSessionStore(browserStorage);

if (typeof window !== "undefined") {
  // Another tab logged in, out, or expired the session: follow it.
  window.addEventListener("storage", (e) => {
    if (e.key === null || e.key === TOKEN_KEY || e.key === EXPIRED_KEY) session.sync();
  });
}
