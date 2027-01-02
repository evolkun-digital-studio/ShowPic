"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { useEffect } from "react";
import { api } from "./api";
import { session } from "./session";
import { loginHref, useSession } from "./use-session";

/** Client-side guard. Follows the shared session store, so a 401 anywhere (even a background poll) sends the user to
 * sign in, with the "session expired" notice when the server rejected the token. */
export function useRequireAuth() {
  const router = useRouter();
  const status = useSession();
  useEffect(() => {
    if (status === "unauthenticated" || status === "expired") {
      router.replace(loginHref(window.location.pathname + window.location.search, status === "expired"));
    }
  }, [status, router]);
  const me = useQuery({ queryKey: ["me"], queryFn: api.me, enabled: status === "authenticated" });
  return me;
}

export function useLogout() {
  const router = useRouter();
  const qc = useQueryClient();
  return async () => {
    // Ending it here must work offline too; the server is told if it can be reached
    await Promise.race([api.logout().catch(() => undefined), new Promise((done) => setTimeout(done, 2_000))]);
    session.signOut();
    qc.clear();
    router.replace("/login");
  };
}
