/** Admin requests use the server-held admin cookie, never the website user's token. */
export async function adminFetch(path: string, init?: RequestInit): Promise<Response> {
  const response = await fetch(`/internal/admin/backend${path}`, { ...init, credentials: "same-origin", cache: "no-store" });
  if (response.status === 401 || response.status === 403) {
    const next = window.location.pathname + window.location.search;
    // This helper runs outside React components; a full navigation clears stale admin page state.
    // eslint-disable-next-line @next/next/no-location-assign-relative-destination
    window.location.assign(`/admin/login?next=${encodeURIComponent(next)}`);
  }
  return response;
}
