import { API_URL, api } from "@/lib/api";
import { session } from "@/lib/session";

export async function getCredits(): Promise<number> {
  if (session.getStatus() !== "authenticated") return 0;
  return (await api.credits()).balance;
}

/** CMS images uploaded in /admin/homepage: {slot: version}. Empty when none or the API is unreachable. */
export async function getSiteImages(): Promise<Record<string, number>> {
  try {
    const res = await fetch(`${API_URL}/v1/homepage/images`);
    return res.ok ? await res.json() : {};
  } catch {
    return {};
  }
}

export const siteImageUrl = (slot: string, version: number | string) =>
  `${API_URL}/v1/homepage/images/${slot}?v=${version}`;

// ---- Saved looks ----
// TODO(back end): there is no saved-looks endpoint yet, so saves live in this browser (localStorage).
export type SavedLook = { shootId: string; imageId: string; url: string; title: string; savedAt: number; preview?: boolean; workspaceId?: string };
const SAVED_KEY = "showpic_saved_looks";

export function getSavedLooks(): SavedLook[] {
  try {
    return JSON.parse(window.localStorage.getItem(SAVED_KEY) || "[]");
  } catch {
    return [];
  }
}

/** Adds the look, or removes it if already saved. Returns true when it is now saved. */
export function toggleSavedLook(look: Omit<SavedLook, "savedAt">): boolean {
  const all = getSavedLooks();
  const saved = all.some((l) => l.imageId === look.imageId);
  const next = saved ? all.filter((l) => l.imageId !== look.imageId) : [{ ...look, savedAt: Date.now() }, ...all];
  window.localStorage.setItem(SAVED_KEY, JSON.stringify(next));
  return !saved;
}
