"use client";
import Link from "next/link";
import { TOOLS, toolPath } from "@/config/studio";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { Badge, Button, ErrorNote, Spinner, statusTone } from "@/components/ui";
import { ImageLightbox, ProtectedImage } from "@/components/ProtectedImage";
import { api, type Output, type RedoReason, type Shoot } from "@/lib/api";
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

/** A kept image whose metadata-free copy is still being made ("none" = queued for the worker). */
const cleaning = (o: Output) => o.kept && (o.clean_status === "none" || o.clean_status === "cleaning");

export const busy = (s?: Shoot) =>
  !!s &&
  (["queued", "processing"].includes(s.status) ||
    s.outputs.some((o) => ["pending", "generating"].includes(o.status) || cleaning(o)));

/** Live updates via server-sent events; TanStack polling every 3 s is the fallback. */
export function useShootEvents(id: string, active: boolean) {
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

export function OutputCard({ shoot, output, onChange, hideMobileImage = false }: { shoot: Shoot; output: Output; onChange: () => void; hideMobileImage?: boolean }) {
  const [split, setSplit] = useState(50);
  const [askReason, setAskReason] = useState(false);
  const [open, setOpen] = useState(false);
  const keep = useMutation({ mutationFn: () => api.keep(shoot.id, output.id), onSuccess: onChange });
  // Keep answers with the clean display copy: swap to it at once instead of waiting for the refetch
  const o = keep.data && keep.data.id === output.id && !output.kept ? { ...output, ...keep.data } : output;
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
    <div className={hideMobileImage ? undefined : `ui-card card-glow no-glow rounded-[24px] overflow-hidden ${o.kept ? "ring-2 ring-ink" : ""}`}>
      <div
        className={`relative aspect-[2/3] visual-card ${hideMobileImage ? "max-md:hidden" : ""}`}
        style={
          shoot.tool === "remove_background"
            ? { background: "repeating-conic-gradient(#e2e8f0 0 25%, white 0 50%) 0 / 20px 20px" }
            : undefined
        }
      >
        {o.image_url && !generating && (
          <ProtectedImage
            src={o.image_url}
            alt={`Output ${o.position + 1}${o.preview ? " (preview)" : ""}`}
            preview={o.preview}
            fit="contain"
            fill
            onOpen={() => setOpen(true)}
            onRefresh={onChange}
          >
            {shoot.tool === "enhance_image" && shoot.source_url && (
              <>
                {/* The "before" is the user's own photo (or the preview of an earlier result): not watermarked */}
                {/* eslint-disable-next-line @next/next/no-img-element */}
                <img
                  src={shoot.source_url}
                  alt="Before enhancement"
                  draggable={false}
                  className="pointer-events-none absolute inset-0 h-full w-full object-contain"
                  style={{ clipPath: "inset(0 " + (100 - split) + "% 0 0)" }}
                />
                <div
                  className="pointer-events-none absolute inset-y-0 border-l-2 border-white"
                  style={{ left: split + "%" }}
                />
                <input
                  aria-label="Before and after"
                  type="range"
                  value={split}
                  onChange={(e) => setSplit(+e.target.value)}
                  className="absolute bottom-3 left-0 w-full"
                />
              </>
            )}
          </ProtectedImage>
        )}
        {open && o.image_url && (
          <ImageLightbox
            src={o.image_url}
            alt={`Output ${o.position + 1}`}
            preview={o.preview}
            onClose={() => setOpen(false)}
          />
        )}
        {generating && (
          <div className="absolute inset-0 flex animate-pulse items-center justify-center text-sm text-ink-mute">
            Generating…
          </div>
        )}
        {o.kept && (
          <span className="absolute left-2 top-2 rounded-full bg-ink px-2 py-0.5 text-xs text-white">Kept</span>
        )}
        {o.recommended && !o.kept && (
          <span className="absolute right-2 top-2 rounded-full bg-amber-500 px-2 py-0.5 text-xs font-medium text-white">
            ★ Best shot
          </span>
        )}
      </div>
      <div className={hideMobileImage ? "space-y-3" : "space-y-3 p-3"}>
        {hideMobileImage && o.recommended && !o.kept && <span className="rounded-full bg-amber-500 px-2 py-0.5 text-xs font-medium text-white md:hidden">★ Best shot</span>}
        {hideMobileImage && o.kept && <span className="rounded-full bg-ink px-2 py-0.5 text-xs text-white md:hidden">Kept</span>}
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
                type="button"
                onClick={() => redo.mutate(r.value)}
                disabled={redo.isPending}
                className="block min-h-[44px] w-full rounded px-2 py-2 text-left text-sm text-ink-soft hover:bg-paper hover:text-ink lg:min-h-0 lg:py-1 lg:text-xs"
              >
                {r.label}
              </button>
            ))}
            <button
              type="button"
              onClick={() => setAskReason(false)}
              className="min-h-[44px] px-2 text-sm text-ink-mute underline lg:min-h-0 lg:px-0 lg:text-xs"
            >
              cancel
            </button>
          </div>
        ) : (
          canAct && (
            <div className="flex flex-wrap gap-2">
              {o.status !== "failed" && (
                <Button type="button" className="min-w-[4.5rem] flex-1 px-2" loading={keep.isPending} onClick={() => keep.mutate()}>
                  Keep
                </Button>
              )}
              <Button
                type="button"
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
        {o.image_url && ["ready", "needs_review"].includes(o.status) && (
          <details className="text-sm">
            <summary className="cursor-pointer font-medium">Use this image in another tool</summary>
            {TOOLS.slice(2, 9).map((t) => (
              <Link className="block py-2 hover:underline" key={t.id} href={toolPath(t.id) + "?source=" + o.id}>
                {t.label}
              </Link>
            ))}
          </details>
        )}
        <ErrorNote error={keep.error || redo.error || download.error} />
      </div>
    </div>
  );
}

/** Kept image: Download (metadata-free copy only) plus the cleaning status. */
function DownloadRow({ output: o, pending, onDownload }: { output: Output; pending: boolean; onDownload: () => void }) {
  const failed = o.clean_status === "failed";
  return (
    <div className="space-y-1.5">
      <Button type="button" variant={failed ? "danger" : "primary"} className="w-full px-2" loading={pending} onClick={onDownload}>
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
