"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { use } from "react";
import Link from "next/link";
import { FramedImage, LoadingCards, ReferenceImage, useLibrary, WorkspaceError, WorkspaceHeading, WorkspaceSection } from "@/components/workspace/Workspace";
import { outputActionAllowed, shootHref } from "@/lib/workspace";
import { useGarment } from "@/components/workspace/GarmentDetail";
import { Badge, Button, ErrorNote, statusTone } from "@/components/ui";
import { api, type LookOptions, type Shoot } from "@/lib/api";

import {OutputCard,busy,useShootEvents} from "@/components/OutputCard";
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
                    <img src={r.url} alt={`${title} reference`} className="h-16 w-12 rounded-md border border-line object-contain" />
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

export default function ShootPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const qc = useQueryClient();
  const shoot = useQuery({
    queryKey: ["shoot", id],
    queryFn: () => api.shoot(id),
    refetchInterval: (q) => (busy(q.state.data) ? 3000 : false),
  });
  const s = shoot.data;
  const referenceId = typeof s?.params.style_id === "string" && s.params.style_id !== "none" ? s.params.style_id : null;
  const locked = s?.params.reference_locked === true;
  const library = useLibrary(!!referenceId);
  const garment = useGarment(locked ? s?.Apparel_id : null);
  const reference = library.data?.find((entry) => entry.id === referenceId);
  const lookOptions = useQuery({ queryKey: ["look-options"], queryFn: api.lookOptions, staleTime: Infinity, enabled: !!s && !locked });
  const live = useShootEvents(id, busy(s));

  const refresh = () => {
    qc.invalidateQueries({ queryKey: ["shoot", id] });
    qc.invalidateQueries({ queryKey: ["credits"] });
    qc.invalidateQueries({ queryKey: ["shoots"] });
  };
  const finalize = useMutation({ mutationFn: () => api.finalize(id), onSuccess: refresh });
  // the server cleans any missing copies first, so this can take a few seconds
  const zip = useMutation({ mutationFn: () => api.downloadKeptZip(id), onSettled: refresh });

  // A failed poll keeps the last known state on screen; polling goes on until the connection is back.
  if (shoot.isError && !s) return <WorkspaceError retry={shoot.refetch}>{shoot.error.message}</WorkspaceError>;
  if (!s) return <LoadingCards label="Loading photoshoot" />;
  const historicalLook = locked ? [] : lookBadges(s.look ?? {}, lookOptions.data);
  const kept = s.outputs.filter((o) => o.kept).length;
  const zipAllowed = kept > 0 && s.outputs.filter((o) => o.kept).every((o) => outputActionAllowed(o.accepted, o.status, o.qa_details.quality_report, locked, o.qa_override));
  const perImage = s.num_images ? s.credits_held / s.num_images : 1;

  return (
    <>
      <Link href="/shoots" className="dc-textlink dc-crumb">&larr; Photoshoots</Link>
      <WorkspaceHeading
        title={locked ? garment.data?.name ?? "Reference photoshoot" : s.preset_name ?? "Photoshoot"}
        titleClassName={locked ? "!text-[clamp(1.5rem,2.5vw,2rem)]" : undefined}
        description={new Date(s.created_at).toLocaleString() + " \u00b7 " + kept + " of " + s.num_images + " kept"}
        action={
          <div className="flex flex-wrap items-center gap-2">
            <div className="flex flex-wrap items-center gap-2">
              <span role="status"><Badge tone={statusTone(s.status)}>{{ queued: "Queued", processing: "Generating", done: "Generation complete", failed: "Generation failed" }[s.status]}</Badge></span>
              {busy(s) && <span className="text-xs text-ink-mute">{shoot.isError ? "Connection interrupted. Retrying…" : live ? "live" : "refreshing every 3 s"}</span>}
              {s.finalized && (
                <span className="flex sm:order-last">
                  <Badge>finalised</Badge>
                </span>
              )}
            </div>
            {s.status === "failed" && locked && (
              <Link className="dc-primary" href={shootHref(s.Apparel_id ?? undefined, referenceId ?? undefined)}>Try again</Link>
            )}
            {zipAllowed && (
              <Button className="dc-primary !min-h-11 !px-3" loading={zip.isPending} onClick={() => zip.mutate()}>
                Download all kept ({kept})
              </Button>
            )}
            {!s.finalized && s.status !== "failed" && (
              <Button variant="secondary" className="!min-h-11 !rounded-lg !px-3" loading={finalize.isPending} disabled={busy(s)} onClick={() => finalize.mutate()}>
                Finish and return {Math.max(0, s.num_images - kept) * perImage} unused credits
              </Button>
            )}
          </div>
        }
      />
      {historicalLook.length > 0 && (
        <div className="-mt-4 mb-6 flex flex-wrap gap-1.5">
          {historicalLook.map((b) => (
            <Badge key={b}>{b}</Badge>
          ))}
        </div>
      )}
      {locked && <WorkspaceSection title="Shoot inputs">
        <div className="dc-inputs">
          <div className="dc-card content-surface"><FramedImage src={garment.data?.image_url ?? s.source_url} alt={garment.data?.name ?? "Uploaded garment"} /><div className="dc-card-body"><h3>Garment</h3>{garment.data && <p>{garment.data.name}</p>}</div></div>
          <div className="dc-card content-surface">
            {reference ? <ReferenceImage entry={reference} /> : <div className="dc-frame"><span className="dc-missing">{library.isPending ? "Loading reference\u2026" : "Reference unavailable"}</span></div>}
            <div className="dc-card-body"><h3>Model reference</h3>{reference && <p>{reference.name}</p>}</div>
          </div>
        </div>
      </WorkspaceSection>}
      <References shoot={s} />
      {s.prompt_mode === "custom" && s.custom_prompt && (
        <p className="mb-6 break-words dc-card content-surface px-4 py-3 text-sm">
          <span className="font-medium text-ink">Your prompt: </span>
          {s.custom_prompt}
        </p>
      )}
      {s.error && <ErrorNote error={new Error(s.error)} />}
      <ErrorNote error={finalize.error || zip.error} />
      <WorkspaceSection title="Photos">
        <div className="dc-output-grid">
          {s.outputs.map((o) => <OutputCard key={o.id} shoot={s} output={o} onChange={refresh} reference={locked ? reference : undefined} />)}
        </div>
      </WorkspaceSection>
    </>
  );
}
