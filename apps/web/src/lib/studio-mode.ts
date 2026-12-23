// Which path a /shoot action takes. Pure and framework-free (unit-tested with `node --test`).
//
// The mode is chosen explicitly by the UI ("live" by default, "demo" only via an explicit entry point). A missing or
// expired token never turns a live action into a demo one: it is an auth error the UI must show.

import type { SessionStatus } from "./session.ts";

export type StudioMode = "live" | "demo";
export type StudioPath = "live" | "demo";

export class StudioAuthError extends Error {
  status: Exclude<SessionStatus, "authenticated">;
  constructor(status: Exclude<SessionStatus, "authenticated">) {
    super(status === "expired" ? "Your session expired. Sign in again." : "Sign in to create a photoshoot.");
    this.name = "StudioAuthError";
    this.status = status;
  }
}

export class StudioModeError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "StudioModeError";
  }
}

export const DEMO_ID_PREFIX = "mock-";
export const isDemoId = (id: string) => id.startsWith(DEMO_ID_PREFIX);

/** Mode from the URL: only an explicit ?demo=1 selects demo. */
export const modeFromSearch = (params: { get(name: string): string | null }): StudioMode =>
  params.get("demo") === "1" ? "demo" : "live";

/** Garment upload. */
export function uploadPath(mode: StudioMode, status: SessionStatus): StudioPath {
  if (mode === "demo") return "demo";
  if (status !== "authenticated") throw new StudioAuthError(status);
  return "live";
}

/** Shoot creation. A real (server) garment can only make a real shoot, and a demo garment only a demo shoot. */
export function shootPath(mode: StudioMode, status: SessionStatus, apparelId: string): StudioPath {
  const demoGarment = isDemoId(apparelId);
  if (mode === "demo") {
    if (!demoGarment) throw new StudioModeError("A real garment cannot be used in the demo.");
    return "demo";
  }
  if (demoGarment) throw new StudioModeError("This garment was only uploaded for the demo. Upload it again.");
  if (status !== "authenticated") throw new StudioAuthError(status);
  return "live";
}

/** Reading a shoot: demo ids are local, every other id goes to the server (which enforces auth). */
export const readPath = (shootId: string): StudioPath => (isDemoId(shootId) ? "demo" : "live");
