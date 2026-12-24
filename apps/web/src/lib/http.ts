// Authenticated fetch used by every API call (JSON client, downloads, the SSE stream). Framework-free so the 401
// behaviour is unit-tested with `node --test`.

import type { SessionStore } from "./session.ts";

/** Attach the current bearer token; on 401 expire the session (only for the token actually sent). Never redirects:
 * the UI reacts to the session state change, so concurrent 401s cannot race each other into several redirects. */
export async function authFetch(
  store: SessionStore,
  url: string,
  init: RequestInit = {},
  fetchImpl: typeof fetch = fetch,
): Promise<Response> {
  const headers = new Headers(init.headers);
  const token = store.getToken();
  if (token) headers.set("Authorization", `Bearer ${token}`);
  const res = await fetchImpl(url, { ...init, headers });
  if (res.status === 401) store.expire(token);
  return res;
}
