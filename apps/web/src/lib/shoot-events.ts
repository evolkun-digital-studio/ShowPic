"use client";
import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { streamShootEvents, type Shoot, type ShootEvent } from "@/lib/api";

/** Slow reconciliation poll, used only while the live stream is down (or for demo shoots that have no stream). */
export const FALLBACK_POLL_MS = 10_000;

/** Applies one server event to the cached shoot. Returns true when the cache cannot be patched and needs a refetch
 * (the server's DB state is the source of truth; events are only a fast path). */
export function applyShootEvent(old: Shoot | undefined, event: ShootEvent): { next: Shoot | undefined; refetch: boolean } {
  if (event.type === "snapshot") return { next: event.shoot, refetch: false };
  if (!old) return { next: old, refetch: true };
  if (event.type === "shoot") {
    const terminal = event.status === "done" || event.status === "failed";
    // A terminal status is followed by one authoritative read: credits, finalisation and errors settle there.
    return { next: { ...old, status: event.status, error: event.error ?? old.error }, refetch: terminal };
  }
  if (event.type === "output") {
    if (!old.outputs.some((o) => o.id === event.output_id)) return { next: old, refetch: true };
    return {
      next: { ...old, outputs: old.outputs.map((o) => (o.id === event.output_id ? { ...o, ...event.output } : o)) },
      refetch: false,
    };
  }
  return { next: old, refetch: true };
}

/** Live shoot updates over authenticated fetch-SSE. Each (re)connect starts with a full snapshot, so missed events
 * are reconciled; events patch the ["shoot", id] cache in place instead of refetching the whole shoot. Returns
 * whether the stream is currently healthy; callers poll slowly (FALLBACK_POLL_MS) only while it is not. */
export function useShootEvents(id: string | null, active: boolean) {
  const qc = useQueryClient();
  const [live, setLive] = useState(false);
  useEffect(() => {
    if (!id || !active || typeof ReadableStream === "undefined") return;
    const controller = new AbortController();
    let stopped = false;
    const onEvent = (event: ShootEvent) => {
      let refetch = false;
      qc.setQueryData<Shoot>(["shoot", id], (old) => {
        const result = applyShootEvent(old, event);
        refetch = result.refetch;
        return result.next;
      });
      if (refetch) void qc.invalidateQueries({ queryKey: ["shoot", id] });
    };
    const connect = async () => {
      let backoff = 1000;
      while (!stopped) {
        try {
          await streamShootEvents(id, controller.signal, onEvent, () => {
            setLive(true);
            backoff = 1000;
          });
        } catch {
          if (controller.signal.aborted) return;
        }
        if (stopped) return;
        setLive(false);
        void qc.invalidateQueries({ queryKey: ["shoot", id] }); // reconcile while reconnecting
        await new Promise((resolve) => setTimeout(resolve, backoff));
        backoff = Math.min(15_000, backoff * 2);
      }
    };
    void connect();
    return () => {
      stopped = true;
      controller.abort();
      setLive(false);
    };
  }, [id, active, qc]);
  return live;
}
