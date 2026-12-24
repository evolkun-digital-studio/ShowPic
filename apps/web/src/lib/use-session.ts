"use client";
import { useSyncExternalStore } from "react";
import { session, type SessionStatus } from "./session";

/** Live session status. "loading" only during server rendering / hydration, so the first client render never
 * guesses from localStorage differently than the server did. Every 401 anywhere in the app updates it. */
export function useSession(): SessionStatus | "loading" {
  return useSyncExternalStore(session.subscribe, session.getStatus, () => "loading" as const);
}

export { loginHref, safeNext } from "./session";
