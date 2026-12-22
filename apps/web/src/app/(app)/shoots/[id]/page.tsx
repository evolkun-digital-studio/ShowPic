"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { use, useEffect, useRef } from "react";
import { Badge, Button, ErrorNote, PageHeader, statusTone } from "@/components/ui";
import { api, type LookOptions, type Shoot } from "@/lib/api";

import {OutputCard,busy,useShootEvents} from "@/components/OutputCard";
import { FALLBACK_POLL_MS } from "@/lib/shoot-events";
/** Human labels for the shoot's chosen look; defaults ("auto"/"any") are left out. */
function lookBadges(look: Shoot["look"], options?: LookOptions): string[] {
  const label = (field: Exclude<keyof LookOptions, "max_extras">, value: string) =>
    options?.[field].find((o) => o.value === value)?.label ?? value.replace(/_/g, " ");
  const out: string[] = [];
  if (look.style && look.style !== "auto") out.push(label("style", look.style));
  for (const f of ["region", "gender", "age", "skin_tone", "body_type", "hair"] as const) {
    const v = look[f];
    if (v && v !== "any") out.push(f === "skin_tone" ? `${label(f, v)} skin` : f === "age" ? `age ${label(f, v)}` : label(f, v));
  }
  for (const e of look.extras ?? []) out.push(label("extras", e));
  if (look.vary_model) out.push("different person each image");
  return out;
}

const REF_GROUPS = [
  ["model", "Model look"],
  ["outfit", "Outfit styling"],
  ["pose", "Pose & scene"],
] as const;

/** Reference mode: the shoot's reference photos grouped by role, plus the brand's note. */
function References({ shoot }: { shoot: Shoot }) {
  const refs = shoot.references ?? [];
  if (shoot.prompt_mode !== "reference" || !refs.length) return null;
  return (
    <div className="-mt-2 mb-6 flex flex-wrap gap-4 sm:gap-6">
      {REF_GROUPS.map(([role, title]) => {
        const mine = refs.filter((r) => r.role === role);
        if (!mine.length) return null;
        return (
          <div key={role}>
            <p className="mb-1.5 text-xs font-medium uppercase tracking-wide text-ink-mute">
              {title}
              {role === "model" && (
                <span className="ml-1 normal-case tracking-normal">
                  ({shoot.model_ref_mode === "same_person" ? "this exact person" : "similar look, new face"})
                </span>
              )}
            </p>
            <div className="flex gap-1.5">
              {mine.map((r) =>
                r.url ? (
                  <a key={r.key} href={r.url} target="_blank" rel="noreferrer">
                    {/* eslint-disable-next-line @next/next/no-img-element */}
                    <img src={r.url} alt={`${title} reference`} className="h-16 w-12 rounded-md border border-line object-cover" />
                  </a>
                ) : null,
              )}
            </div>
          </div>
        );
      })}
      {shoot.custom_prompt && (
        <p className="min-w-0 self-end break-words text-sm text-ink-soft">
          <span className="font-medium text-ink">Note: </span>
          {shoot.custom_prompt}
        </p>
      )}
    </div>
  );
}

const MODE_SUBTITLE: Record<Shoot["prompt_mode"], string> = {
  realistic: "realistic prompt",
  custom: "custom prompt",
  reference: "reference prompt",
};

export default function ShootPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const qc = useQueryClient();
  const liveRef = useRef(false);
  const shoot = useQuery({
    queryKey: ["shoot", id],
    queryFn: () => api.shoot(id),
    // SSE patches this cache; slow polling only while the stream is down
    refetchInterval: (q) => (!liveRef.current && busy(q.state.data) ? FALLBACK_POLL_MS : false),
  });
  const s = shoot.data;
  const live = useShootEvents(id, !s || busy(s));
  useEffect(() => {
    liveRef.current = live;
  }, [live]);
  const lookOptions = useQuery({ queryKey: ["look-options"], queryFn: api.lookOptions, staleTime: Infinity });

  const refresh = () => {
    qc.invalidateQueries({ queryKey: ["shoot", id] });
    qc.invalidateQueries({ queryKey: ["credits"] });
  };
  const finalize = useMutation({ mutationFn: () => api.finalize(id), onSuccess: refresh });
  // the server cleans any missing copies first, so this can take a few seconds
  const zip = useMutation({ mutationFn: () => api.downloadKeptZip(id), onSettled: refresh });

  if (!s) return null;
  const kept = s.outputs.filter((o) => o.kept).length;
  const perImage = s.num_images ? s.credits_held / s.num_images : 1;

  return (
    <>
      <PageHeader
        title={s.preset_name ?? "Shoot"}
        subtitle={`${new Date(s.created_at).toLocaleString()} · ${MODE_SUBTITLE[s.prompt_mode] ?? s.prompt_mode} · ${kept} of ${s.num_images} kept`}
        action={
          <div className="flex flex-col gap-3 sm:flex-row sm:items-center">
            {/* Phones: status on its own line; from sm these join the button row (display: contents) */}
            <div className="flex flex-wrap items-center gap-3 sm:contents">
              <Badge tone={statusTone(s.status)}>{s.status}</Badge>
              {busy(s) && <span className="text-xs text-ink-mute">{live ? "live" : "reconnecting · slow fallback"}</span>}
              {s.finalized && (
                <span className="flex sm:order-last">
                  <Badge>finalised</Badge>
                </span>
              )}
            </div>
            {kept > 0 && (
              <Button variant="secondary" loading={zip.isPending} onClick={() => zip.mutate()}>
                Download all kept ({kept})
              </Button>
            )}
            {!s.finalized && s.status !== "failed" && (
              <Button variant="secondary" loading={finalize.isPending} disabled={busy(s)} onClick={() => finalize.mutate()}>
                Finish and return {Math.max(0, s.num_images - kept) * perImage} unused credits
              </Button>
            )}
          </div>
        }
      />
      {lookBadges(s.look ?? {}, lookOptions.data).length > 0 && (
        <div className="-mt-4 mb-6 flex flex-wrap gap-1.5">
          {lookBadges(s.look ?? {}, lookOptions.data).map((b) => (
            <Badge key={b}>{b}</Badge>
          ))}
        </div>
      )}
      <References shoot={s} />
      {s.prompt_mode === "custom" && s.custom_prompt && (
        <p className="mb-6 break-words rounded-lg border border-line bg-white px-4 py-3 text-sm text-ink-soft">
          <span className="font-medium text-ink">Your prompt: </span>
          {s.custom_prompt}
        </p>
      )}
      {s.error && <ErrorNote error={new Error(s.error)} />}
      <ErrorNote error={finalize.error || zip.error} />
      <div className="grid gap-4 min-[400px]:grid-cols-2 sm:gap-5 lg:grid-cols-4">
        {s.outputs.map((o) => (
          <OutputCard key={o.id} shoot={s} output={o} onChange={refresh} />
        ))}
      </div>
    </>
  );
}
