import { adminFetch } from "./admin-client";

export async function adminBlog<T>(path = "", method = "GET", body?: unknown, signal?: AbortSignal): Promise<T> {
  const form = body instanceof FormData;
  const response = await adminFetch(`/blogs${path}`, {
    method, signal, headers: body === undefined || form ? undefined : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : form ? body : JSON.stringify(body),
  });
  const result = await response.json().catch(() => null);
  if (!response.ok) {
    const detail = Array.isArray(result?.detail) ? result.detail[0] : null;
    throw new Error(result?.error?.message || (detail ? `${detail.loc.at(-1)}: ${detail.msg}` : "Could not complete the request."));
  }
  return result as T;
}
