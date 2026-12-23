import { useEffect, useState, useSyncExternalStore } from "react";
import { AppState, Platform } from "react-native";
import { focusManager, QueryClient, useQuery } from "@tanstack/react-query";
import { api, ApiError, tokenStore, type Shoot } from "./api";

export const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 15_000,
      // Don't hammer the API on client errors (bad id, signed out); retry network blips twice.
      retry: (count, err) => !(err instanceof ApiError && err.status >= 400 && err.status < 500) && count < 2,
    },
  },
});

// Refetch stale queries when the app comes back to the foreground, like the web does on tab focus.
if (Platform.OS !== "web") {
  AppState.addEventListener("change", (s) => focusManager.setFocused(s === "active"));
}

/** The session token, read from the keychain once at start. */
export function useToken() {
  const token = useSyncExternalStore(tokenStore.subscribe, tokenStore.get, tokenStore.get);
  const [ready, setReady] = useState(tokenStore.isLoaded());
  useEffect(() => {
    if (!ready) void tokenStore.load().then(() => setReady(true));
  }, [ready]);
  return { token, ready };
}

export async function signIn(token: string) {
  queryClient.clear();
  await tokenStore.set(token);
}

export async function signOut() {
  await tokenStore.clear();
  queryClient.clear();
}

const anyBusy = (s?: Shoot) =>
  !!s && (["queued", "processing"].includes(s.status) || s.outputs.some((o) => ["pending", "generating"].includes(o.status)));
export const shootBusy = anyBusy;

export const useMe = () => useQuery({ queryKey: ["me"], queryFn: api.me, staleTime: 5 * 60_000 });
export const useCredits = (poll = false) =>
  useQuery({ queryKey: ["credits"], queryFn: api.credits, refetchInterval: poll ? 15_000 : false });
export const usePresets = () => useQuery({ queryKey: ["presets"], queryFn: api.presets, staleTime: 10 * 60_000 });
export const useBrandModels = () => useQuery({ queryKey: ["brand-models"], queryFn: api.brandModels });
export const useLookOptions = () => useQuery({ queryKey: ["look-options"], queryFn: api.lookOptions, staleTime: Infinity });

export const useShoots = () =>
  useQuery({
    queryKey: ["shoots"],
    queryFn: api.shoots,
    refetchInterval: (q) => (q.state.data?.some((s) => ["queued", "processing"].includes(s.status)) ? 3000 : false),
  });

export const useGarments = () =>
  useQuery({
    queryKey: ["garments"],
    queryFn: api.garments,
    refetchInterval: (q) => (q.state.data?.some((g) => g.status === "analysing") ? 2000 : false),
  });

export const useGarment = (id: string) =>
  useQuery({
    queryKey: ["garment", id],
    queryFn: () => api.garment(id),
    refetchInterval: (q) => (q.state.data?.status === "analysing" ? 1500 : false),
  });

export const useShoot = (id: string) =>
  useQuery({
    queryKey: ["shoot", id],
    queryFn: () => api.shoot(id),
    refetchInterval: (q) => (anyBusy(q.state.data) ? 3000 : false),
  });
