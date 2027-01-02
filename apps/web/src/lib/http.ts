// Authenticated fetch used by every API call (JSON client, downloads, the SSE stream). Framework-free so the 401
// behaviour is unit-tested with `node --test`.

import { secondsLeft, type SessionStore } from "./session.ts";

/** A new access token for the one the server rejected; null when the login has ended; throws when it cannot tell
 * (offline, server error), which must not sign anybody out. */
export type Refresh = (rejected: string) => Promise<string | null>;

/** Attach the current bearer token. A 401 first tries to renew the token and repeats the request once; only when that
 * is refused is the session expired (and only for the token actually sent). Never redirects: the UI reacts to the
 * session state change, so concurrent 401s cannot race each other into several redirects. */
export async function authFetch(
  store: SessionStore,
  url: string,
  init: RequestInit = {},
  fetchImpl: typeof fetch = fetch,
  refresh?: Refresh,
): Promise<Response> {
  const send = (token: string | null) => {
    const headers = new Headers(init.headers);
    if (token) headers.set("Authorization", `Bearer ${token}`);
    return fetchImpl(url, { ...init, headers });
  };
  const token = store.getToken();
  const res = await send(token);
  if (res.status !== 401) return res;
  if (token && refresh) {
    let fresh: string | null;
    try { fresh = await refresh(token); } catch { return res; }
    if (fresh) {
      const again = await send(fresh);
      if (again.status === 401) store.expire(fresh);
      return again;
    }
  }
  store.expire(token);
  return res;
}

type Lock = <T>(work: () => Promise<T>) => Promise<T>;

/** One renewal at a time: many requests (and, through `lock`, many tabs) that fail together share its result. */
export function createRefresh(store: SessionStore, url: string, fetchImpl: typeof fetch = fetch, lock: Lock = (work) => work()): Refresh {
  let running: Promise<string | null> | null = null;
  async function renew(rejected: string): Promise<string | null> {
    const current = store.getToken();
    if (current !== rejected) return current; // somebody else renewed it, or signed out, while we waited
    // The refresh token is an HttpOnly cookie. The header proves that this is our own page (CSRF).
    const res = await fetchImpl(url, { method: "POST", credentials: "same-origin", headers: { "X-Requested-With": "drapecam" } });
    if (res.status === 401 || res.status === 403) return null;
    if (!res.ok) throw new Error(`Could not renew the session (${res.status})`);
    const { access_token } = (await res.json()) as { access_token: string };
    if (store.getToken() !== rejected) return store.getToken(); // signed out meanwhile
    store.signIn(access_token);
    return access_token;
  }
  return (rejected) => (running ??= lock(() => renew(rejected)).finally(() => { running = null; }));
}

/** For requests that cannot be repeated after a 401, like EventSource: renews a token that is about to end. */
export async function freshToken(store: SessionStore, refresh: Refresh, margin = 60): Promise<string | null> {
  const token = store.getToken();
  if (!token || secondsLeft(token) > margin) return token;
  return refresh(token).catch(() => token);
}
