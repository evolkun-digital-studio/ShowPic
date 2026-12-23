// Waiting for garment analysis, with a deadline. Framework-free (unit-tested with `node --test`).
//
// Server states: analysing -> ready | rejected. A rejected garment whose issues include "analysis_failed" could not
// be analysed (retryable via /reanalyse); any other rejection is about the photo itself. The client never waits
// forever: after `timeoutMs` it reports "timed_out" and the UI offers to keep checking.

export type GarmentSnapshot = { status: string; issues?: string[]; warnings?: string[] };
export type GarmentWaitResult = {
  status: "ready" | "rejected" | "analysis_failed" | "timed_out";
  issues: string[];
  warnings: string[];
};

export const ANALYSIS_TIMEOUT_MS = 3 * 60 * 1000;

export function classifyGarment(g: GarmentSnapshot): GarmentWaitResult | null {
  const issues = g.issues ?? [];
  const warnings = g.warnings ?? [];
  if (g.status === "ready") return { status: "ready", issues, warnings };
  if (g.status === "rejected") {
    // "analysis_unavailable": the same condition as stored by feat/ui builds before the lifecycle was unified
    const couldNotFinish = issues.includes("analysis_failed") || issues.includes("analysis_unavailable");
    return { status: couldNotFinish ? "analysis_failed" : "rejected", issues, warnings };
  }
  return null; // still uploaded/analysing
}

export async function waitForGarment(
  fetchSnapshot: () => Promise<GarmentSnapshot>,
  opts: {
    timeoutMs?: number;
    intervalMs?: number;
    signal?: AbortSignal;
    now?: () => number;
    sleep?: (ms: number) => Promise<void>;
  } = {},
): Promise<GarmentWaitResult> {
  const { timeoutMs = ANALYSIS_TIMEOUT_MS, intervalMs = 1200, signal } = opts;
  const now = opts.now ?? Date.now;
  const sleep = opts.sleep ?? ((ms: number) => new Promise<void>((r) => setTimeout(r, ms)));
  const deadline = now() + timeoutMs;
  for (;;) {
    if (signal?.aborted) throw new DOMException("Aborted", "AbortError");
    const done = classifyGarment(await fetchSnapshot());
    if (done) return done;
    if (now() + intervalMs > deadline) return { status: "timed_out", issues: [], warnings: [] };
    await sleep(intervalMs);
  }
}
