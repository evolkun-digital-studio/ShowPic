/** The admin "Self-learning" switch, without React so it can be tested: what is shown, and how a save behaves. */

export type LearningStatus = "off" | "collecting" | "training" | "active" | "unavailable";

export type SelfLearning = {
  /** null = the saved setting can't be read. New shoots then use standard generation. */
  enabled: boolean | null;
  revision: number | null;
  updated_at: string | null;
  status: LearningStatus;
  status_reason: string;
};

export const STATUS_LABEL: Record<LearningStatus, string> = {
  off: "Off",
  collecting: "Collecting feedback",
  training: "Training",
  active: "Active",
  unavailable: "Unavailable",
};

const PATH = "/settings/self-learning";
const LOAD_FAILED = "Could not load the saved setting. Please try again.";
const SAVE_FAILED = "Could not save the change.";

type Fetcher = (path: string, init?: RequestInit) => Promise<Response>;

export async function loadSelfLearning(fetcher: Fetcher): Promise<SelfLearning> {
  const response = await fetcher(PATH);
  if (!response.ok) throw new Error(LOAD_FAILED);
  return (await response.json()) as SelfLearning;
}

/** Saves, or explains why not. After a failure the state is read again from the server, so the switch always shows
 *  what is stored; `state` is null when that read fails too. */
export async function saveSelfLearning(
  fetcher: Fetcher, enabled: boolean, expectedRevision: number,
): Promise<{ state: SelfLearning | null; error: string | null }> {
  let error = SAVE_FAILED;
  try {
    const response = await fetcher(PATH, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ enabled, expected_revision: expectedRevision }),
    });
    if (response.ok) return { state: (await response.json()) as SelfLearning, error: null };
    const body = (await response.json().catch(() => null)) as { error?: { message?: string } } | null;
    error = body?.error?.message ?? SAVE_FAILED;
  } catch { /* network failure: reported below */ }
  try {
    return { state: await loadSelfLearning(fetcher), error };
  } catch {
    return { state: null, error };
  }
}

export function changedAt(iso: string | null, locale?: string): string {
  if (!iso) return "Never changed";
  const date = new Date(iso);
  return Number.isNaN(date.getTime())
    ? "Unknown"
    : date.toLocaleString(locale, { dateStyle: "medium", timeStyle: "short" });
}

/** What many customers report. Counts only: the server names no workspace and sends no customer text. */
export type Weakness = {
  id: string; garment_category: string; issue: string; correction: string;
  images: number; workspaces: number; rated_images: number; enabled: boolean;
};
export type Insights = {
  weaknesses: Weakness[];
  effectiveness: { issue: string; workspaces: number; answers: Record<string, number>; measured: Record<string, number> }[];
  minimum: { workspaces: number; images: number; share: number };
};

/** null = not available (for example before the database migration). */
export async function loadInsights(fetcher: Fetcher): Promise<Insights | null> {
  try {
    const response = await fetcher(`${PATH}/insights`);
    return response.ok ? ((await response.json()) as Insights) : null;
  } catch {
    return null;
  }
}

export async function setWeakness(fetcher: Fetcher, id: string, enabled: boolean): Promise<Weakness> {
  const response = await fetcher(`${PATH}/weaknesses/${id}`, {
    method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ enabled }),
  });
  if (!response.ok) throw new Error(SAVE_FAILED);
  return (await response.json()) as Weakness;
}
