"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { use, useEffect, useState } from "react";
import { Badge, Button, Card, ErrorNote, PageHeader, Spinner, statusTone } from "@/components/ui";
import { api, type LookOptions, type Output, type RedoReason, type Shoot } from "@/lib/api";

const REASONS: { value: RedoReason; label: string }[] = [
  { value: "colour", label: "Colour is wrong" },
  { value: "logo", label: "Logo or text wrong" },
  { value: "print", label: "Print or pattern wrong" },
  { value: "fit", label: "Fit or length changed" },
  { value: "face", label: "Model looks different" },
  { value: "pose", label: "Bad pose or hands" },
  { value: "background", label: "Background" },
  { value: "other", label: "Something else" },
];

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

/** A kept image whose metadata-free copy is still being made ("none" = queued for the worker). */
const cleaning = (o: Output) => o.kept && (o.clean_status === "none" || o.clean_status === "cleaning");

const busy = (s?: Shoot) =>
  !!s &&
  (["queued", "processing"].includes(s.status) ||
    s.outputs.some((o) => ["pending", "generating"].includes(o.status) || cleaning(o)));

/** Live updates via server-sent events; TanStack polling every 3 s is the fallback. */
function useShootEvents(id: string, active: boolean) {
  const qc = useQueryClient();
  const [live, setLive] = useState(false);
  useEffect(() => {
    if (!active || typeof EventSource === "undefined") return;
    const es = new EventSource(api.eventsUrl(id));
    es.addEventListener("ready", () => setLive(true));
    es.addEventListener("update", () => qc.invalidateQueries({ queryKey: ["shoot", id] }));
    es.onerror = () => setLive(false);
    return () => es.close();
  }, [id, active, qc]);
  return live;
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
  const lookOptions = useQuery({ queryKey: ["look-options"], queryFn: api.lookOptions, staleTime: Infinity });
  const live = useShootEvents(id, busy(s));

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
              {busy(s) && <span className="text-xs text-ink-mute">{live ? "live" : "refreshing every 3 s"}</span>}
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

function OutputCard({ shoot, output: o, onChange }: { shoot: Shoot; output: Output; onChange: () => void }) {
  const [askReason, setAskReason] = useState(false);
  const keep = useMutation({ mutationFn: () => api.keep(shoot.id, o.id), onSuccess: onChange });
  // refresh either way: a download that had to clean (or failed to) changes clean_status
  const download = useMutation({ mutationFn: () => api.downloadOutput(o), onSettled: onChange });
  const redo = useMutation({
    mutationFn: (r: RedoReason) => api.redo(shoot.id, o.id, r),
    onSuccess: () => {
      setAskReason(false);
      onChange();
    },
  });
  const generating = ["pending", "generating"].includes(o.status);
  const canAct = !shoot.finalized && !o.kept && ["ready", "needs_review", "failed"].includes(o.status);

  return (
    <Card className={`overflow-hidden ${o.kept ? "ring-2 ring-ink" : ""}`}>
      <div className="relative aspect-[2/3] visual-card">
        {o.image_url && !generating && (
          <a href={o.image_url} target="_blank" rel="noreferrer">
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img src={o.image_url} alt={`Output ${o.position + 1}`} className="h-full w-full object-cover" />
          </a>
        )}
        {generating && (
          <div className="absolute inset-0 flex animate-pulse items-center justify-center text-sm text-ink-mute">
            Generating…
          </div>
        )}
        {o.kept && <span className="absolute left-2 top-2 rounded-full bg-ink px-2 py-0.5 text-xs text-white">Kept</span>}
        {o.recommended && !o.kept && (
          <span className="absolute right-2 top-2 rounded-full bg-amber-500 px-2 py-0.5 text-xs font-medium text-white">
            ★ Best shot
          </span>
        )}
      </div>
      <div className="space-y-3 p-3">
        <div className="flex flex-wrap items-center gap-1.5">
          <Badge tone={statusTone(o.status)}>{o.status === "needs_review" ? "check closely" : o.status}</Badge>
          {o.qa_score !== null && (
            <span className="text-xs text-ink-mute" title={`Colour difference (ΔE): ${o.qa_details.delta_e ?? "n/a"}`}>
              accuracy {Math.round(o.qa_score * 100)}%
            </span>
          )}
        </div>
        {o.status === "failed" && o.qa_details.error && <p className="text-xs text-red-700">{o.qa_details.error}</p>}
        {o.kept && <DownloadRow output={o} pending={download.isPending} onDownload={() => download.mutate()} />}
        {o.status !== "failed" && o.qa_details.low_confidence && (
          <p className="text-xs text-amber-700">
            Low accuracy score - compare colour and logo with your product before keeping.
          </p>
        )}
        {askReason ? (
          <div className="space-y-1">
            <p className="text-xs font-medium">What&apos;s wrong?</p>
            {REASONS.map((r) => (
              <button
                key={r.value}
                onClick={() => redo.mutate(r.value)}
                disabled={redo.isPending}
                className="block min-h-[44px] w-full rounded px-2 py-2 text-left text-sm text-ink-soft hover:bg-paper hover:text-ink lg:min-h-0 lg:py-1 lg:text-xs"
              >
                {r.label}
              </button>
            ))}
            <button onClick={() => setAskReason(false)} className="min-h-[44px] px-2 text-sm text-ink-mute underline lg:min-h-0 lg:px-0 lg:text-xs">
              cancel
            </button>
          </div>
        ) : (
          canAct && (
            <div className="flex flex-wrap gap-2">
              {o.status !== "failed" && (
                <Button className="min-w-[4.5rem] flex-1 px-2" loading={keep.isPending} onClick={() => keep.mutate()}>
                  Keep
                </Button>
              )}
              <Button
                variant="secondary"
                className="min-w-[4.5rem] flex-1 whitespace-nowrap px-2"
                disabled={o.redos_left === 0}
                title={o.redos_left === 0 ? "No free redos left" : `${o.redos_left} free redos left`}
                onClick={() => setAskReason(true)}
              >
                Redo ({o.redos_left})
              </Button>
            </div>
          )
        )}
        <ErrorNote error={keep.error || redo.error || download.error} />
      </div>
    </Card>
  );
}

/** Kept image: Download (metadata-free copy only) plus the cleaning status. */
function DownloadRow({ output: o, pending, onDownload }: { output: Output; pending: boolean; onDownload: () => void }) {
  const failed = o.clean_status === "failed";
  return (
    <div className="space-y-1.5">
      <Button variant={failed ? "danger" : "primary"} className="w-full px-2" loading={pending} onClick={onDownload}>
        {failed ? "Retry download" : "Download"}
      </Button>
      <p className="flex items-center gap-1.5 text-xs" aria-live="polite">
        {cleaning(o) && (
          <span className="flex items-center gap-1.5 text-ink-mute">
            <Spinner /> Removing metadata...
          </span>
        )}
        {o.clean_status === "clean" && <span className="text-emerald-700">Metadata removed</span>}
        {failed && <span className="text-red-700">Cleaning failed - retry</span>}
      </p>
    </div>
  );
}
