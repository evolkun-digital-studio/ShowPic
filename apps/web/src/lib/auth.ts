"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { api, tokenStore } from "./api";

/** Client-side guard. In production, move to Supabase Auth with httpOnly cookies + middleware. */
export function useRequireAuth() {
  const router = useRouter();
  const [hasToken, setHasToken] = useState<boolean | null>(null);
  useEffect(() => {
    const t = !!tokenStore.get();
    setHasToken(t);
    if (!t) router.replace("/login");
  }, [router]);
  const me = useQuery({ queryKey: ["me"], queryFn: api.me, enabled: hasToken === true });
  useEffect(() => {
    if (me.isError) router.replace("/login");
  }, [me.isError, router]);
  return me;
}

export function useLogout() {
  const router = useRouter();
  const qc = useQueryClient();
  return () => {
    tokenStore.clear();
    qc.clear();
    router.replace("/login");
  };
}
