/** Admin requests use the server-held admin cookie, never the website user's token. */

export type AdminProblem = { code?: string; message?: string; details?: unknown };
export class AdminError extends Error {
  constructor(public status: number, public code: string, message: string) { super(message); }
}

/** Set by AdminAccess: asks for an authenticator code. Resolves to false when the person cancels. */
let confirmIdentity: (() => Promise<boolean>) | null = null;
let accessChanged: (() => void) | null = null;
export function connectAccess(handlers: { confirm: () => Promise<boolean>; changed: () => void } | null) {
  confirmIdentity = handlers?.confirm ?? null;
  accessChanged = handlers?.changed ?? null;
}

const problem = async (response: Response): Promise<AdminProblem> =>
  ((await response.clone().json().catch(() => null)) as { error?: AdminProblem } | null)?.error ?? {};

export async function adminFetch(path: string, init?: RequestInit): Promise<Response> {
  const send = () => fetch(`/internal/admin/backend${path}`, { ...init, credentials: "same-origin", cache: "no-store" });
  let response = await send();
  if (response.status === 403) {
    const { code } = await problem(response);
    if (code === "step_up_required" && confirmIdentity && await confirmIdentity()) response = await send();
    else if (code === "permission_denied") accessChanged?.(); // rights may have changed while the page was open
  }
  if (response.status === 401) {
    const next = window.location.pathname + window.location.search;
    // This helper runs outside React components; a full navigation clears stale admin page state.
    // eslint-disable-next-line @next/next/no-location-assign-relative-destination
    window.location.assign(`/admin/login?next=${encodeURIComponent(next)}`);
  }
  return response;
}

async function read<T>(response: Response): Promise<T> {
  if (response.ok) return response.status === 204 ? (undefined as T) : response.json();
  const { code, message } = await problem(response);
  const invalid = response.status === 422 && code === "validation_error";
  throw new AdminError(response.status, code ?? "unknown", invalid ? "Some details were not accepted. Check them and try again." : message ?? `Request failed (${response.status})`);
}

const body = (data: unknown): RequestInit => (data === undefined ? {} : { headers: { "Content-Type": "application/json" }, body: JSON.stringify(data) });

export const adminApi = async <T>(path: string, method = "GET", data?: unknown): Promise<T> => read<T>(await adminFetch(path, { method, ...body(data) }));

/** Login steps and the administrator's own security; see /internal/admin/session/[step]. */
export const adminSession = async <T>(step: string, data?: unknown): Promise<T> =>
  read<T>(await fetch(`/internal/admin/session/${step}`, { method: step === "sessions" ? "GET" : "POST", cache: "no-store", ...body(data) }));

export const query = (values: Record<string, string | number | boolean | undefined | null>): string => {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(values)) if (value !== undefined && value !== null && value !== "") params.set(key, String(value));
  return params.size ? `?${params}` : "";
};

export async function adminDownload(path: string): Promise<void> {
  const response = await adminFetch(path);
  if (!response.ok) await read(response);
  const url = URL.createObjectURL(await response.blob());
  const name = /filename="([^"]+)"/.exec(response.headers.get("Content-Disposition") ?? "")?.[1] ?? "export.csv";
  Object.assign(document.createElement("a"), { href: url, download: name }).click();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}
