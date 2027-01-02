"use client";
import Link from "next/link";
import { Bookmark, Maximize2 } from "lucide-react";
import { outputActionAllowed, verification, WORKSPACE_TOOLS } from "@/lib/workspace";
import { getSavedLooks, toggleSavedLook } from "@/lib/studio-api";
import { TOOLS, toolPath, toolSlug } from "@/config/studio";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { ImageFeedback, type SaveDraft } from "@/components/ImageFeedback";
import { Badge, Button, ErrorNote, Spinner, statusTone } from "@/components/ui";
import { ImageLightbox, PreviewCaption, ProtectedImage } from "@/components/ProtectedImage";
import { GenerationLoading } from "@/components/GenerationLoading";
import { ReferenceImage } from "@/components/workspace/Workspace";
import { api, type Me, type Output, type RedoReason, type Shoot, type StyleLibraryEntry } from "@/lib/api";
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
    let es: EventSource | undefined;
    let left = false;
    let again: ReturnType<typeof setTimeout> | undefined;
    const open = () => void api.eventsUrl(id).then((url) => {
      if (left) return;
      es = new EventSource(url);
      es.addEventListener("ready", () => setLive(true));
      es.addEventListener("update", () => qc.invalidateQueries({ queryKey: ["shoot", id] }));
      es.onerror = () => {
        setLive(false);
        es?.close(); // its own retry would repeat the old token, which ends after a few minutes
        clearTimeout(again);
        again = setTimeout(open, 5_000);
      };
    });
    open();
    return () => { left = true; clearTimeout(again); es?.close(); };
  }, [id, active, qc]);
  return live;
}

export function OutputCard({ shoot, output, onChange, reference }: { shoot: Shoot; output: Output; onChange: () => void; reference?: StyleLibraryEntry }) {
  const [split, setSplit] = useState(50);
  const [askReason, setAskReason] = useState(false);
  const [open, setOpen] = useState(false);
  const [saved, setSaved] = useState(false);
  const [saveError, setSaveError] = useState(false);
  const [feedback, setFeedback] = useState(false);
  const saveDraft = useRef<SaveDraft | null>(null);
  const qc = useQueryClient();
  const account = qc.getQueryData<Me>(["me"]);
  useEffect(() => setSaved(getSavedLooks().some((look) => look.imageId === output.id)), [output.id]);
  const keep = useMutation({ mutationFn: () => api.keep(shoot.id, output.id), onSuccess: onChange });
  // Keep answers with the clean display copy: swap to it at once instead of waiting for the refetch
  const o = keep.data && keep.data.id === output.id && !output.kept ? { ...output, ...keep.data } : output;
  // refresh either way: a download that had to clean (or failed to) changes clean_status
  const download = useMutation({
    mutationFn: async () => api.downloadOutput(o.kept ? o : await keep.mutateAsync()),
    onSettled: onChange,
  });
  const redo = useMutation({
    mutationFn: async (r: RedoReason) => {
      // Text the customer typed but did not save counts too: it would be ignored otherwise
      if (saveDraft.current && !(await saveDraft.current())) throw new Error("Your feedback could not be saved, so nothing was regenerated.");
      return api.redo(shoot.id, o.id, r);
    },
    onSuccess: (next) => {
      setAskReason(false);
      // Show the new attempt at once instead of flashing the old image until the refetch
      qc.setQueryData<Shoot>(["shoot", shoot.id], (s) => s && { ...s, outputs: s.outputs.map((item) => (item.id === next.id ? next : item)) });
      onChange();
    },
  });
  const accepted = outputActionAllowed(o.accepted, o.status, o.qa_details.quality_report, shoot.params.reference_locked === true, o.qa_override);
  const qa = verification(o.accepted, o.status, o.qa_details.quality_report);
  const generating = ["pending", "generating"].includes(o.status);
  // The loading screen stays until the finished image is decoded, then fades out over it.
  const [awaiting, setAwaiting] = useState(generating);
  if (generating && !awaiting) setAwaiting(true);
  const covered = generating || redo.isPending || (awaiting && !!o.image_url);
  // Every poll signs a new link to the same image: keep one per version so finished photos do not reload.
  const version = [o.status, o.preview, o.redo_count].join();
  const [link, setLink] = useState({ version, url: o.image_url });
  if (link.version !== version || (!link.url && o.image_url)) setLink({ version, url: o.image_url });
  const renewLink = async () => {
    const fresh = await qc.fetchQuery({ queryKey: ["shoot", shoot.id], queryFn: () => api.shoot(shoot.id) });
    setLink({ version, url: fresh.outputs.find((item) => item.id === o.id)?.image_url ?? null });
  };
  const canAct = !shoot.finalized && !o.kept && ["ready", "needs_review", "failed"].includes(o.status);
  const canShowRedo = shoot.tool !== "colour_changer";

  return (
    <article id={"output-" + o.id} className="dc-card content-surface">
      <div
        className="dc-output-image relative aspect-[4/5]"
        style={
          shoot.tool === "remove_background"
            ? { background: "repeating-conic-gradient(#e2e8f0 0 25%, white 0 50%) 0 / 20px 20px" }
            : undefined
        }
      >
        {link.url && !generating && (
          <ProtectedImage
            src={link.url}
            alt={`Output ${o.position + 1}${o.preview ? " (preview)" : ""}`}
            preview={o.preview}
            fit="contain"
            fill
            onRefresh={renewLink}
            onSettled={() => setAwaiting(false)}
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
            comparison={reference && <ReferenceImage entry={reference} />}
          />
        )}
        {!o.image_url && !generating && (
          <p className="absolute inset-0 grid place-items-center p-4 text-center text-sm text-ink-mute">
            {o.status === "failed" ? "This photo could not be generated" : "Preview unavailable"}
          </p>
        )}
        <GenerationLoading
          active={covered}
          reference={reference}
          src={shoot.params.reference_locked === true ? null : shoot.source_url}
          message={o.status === "generating" && !WORKSPACE_TOOLS.includes(shoot.tool) ? "Generating your photoshoot…" : undefined}
        />
        {o.kept && (
          <span className="absolute left-2 top-2 rounded-full bg-ink px-2 py-0.5 text-xs text-white">Kept</span>
        )}
        {o.image_url && !covered && (
          <button type="button" className="dc-icon absolute right-2 top-2 bg-white" onClick={() => setOpen(true)} aria-label={"Preview photo " + (o.position + 1)}><Maximize2 size={17} aria-hidden /></button>
        )}
      </div>
      <div className="space-y-3 p-3">
        {o.preview && o.image_url && !generating && <PreviewCaption />}
        <div className="flex flex-wrap items-center gap-1.5">
          <Badge tone={statusTone(o.status)}>{o.status === "needs_review" ? "check closely" : o.status}</Badge>
          <Badge tone={qa === "Verified" ? statusTone("ready") : undefined}>{qa}</Badge>
        </div>
        {o.status === "failed" && o.qa_details.error && <p className="text-xs text-red-700">{o.qa_details.error}</p>}
        {o.qa_override && <p className="text-xs text-amber-700">Available in testing mode. Some quality checks could not run.</p>}
        {o.kept && accepted && o.download_url && <DownloadRow output={o} pending={download.isPending} onDownload={() => download.mutate()} />}
        {o.blocked_reason && <p className="text-xs text-red-700">{o.blocked_reason}</p>}
        {o.status !== "failed" && o.qa_details.low_confidence && (
          <p className="text-xs text-amber-700">
            Low accuracy score - compare colour and logo with your product before keeping.
          </p>
        )}
        {askReason && canShowRedo ? (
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
            <button
              onClick={() => setAskReason(false)}
              className="min-h-[44px] px-2 text-sm text-ink-mute underline lg:min-h-0 lg:px-0 lg:text-xs"
            >
              cancel
            </button>
          </div>
        ) : (
          canAct && (accepted || canShowRedo) && (
            <div className="flex flex-wrap gap-2">
              {accepted && (
                <>
                  <Button variant="secondary" className="min-w-[4.5rem] flex-1 px-2" loading={keep.isPending && !download.isPending} disabled={keep.isPending || download.isPending} onClick={() => keep.mutate()}>
                    Keep
                  </Button>
                  <Button className="dc-primary flex-1 whitespace-nowrap px-2" loading={download.isPending} disabled={keep.isPending || download.isPending} onClick={() => download.mutate()}>
                    Keep &amp; download
                  </Button>
                </>
              )}
              {canShowRedo && <Button
                variant="secondary"
                className="min-w-[4.5rem] flex-1 whitespace-nowrap !rounded-lg px-2"
                disabled={o.redos_left === 0 || keep.isPending || download.isPending}
                title={o.redos_left === 0 ? "No free redos left" : `${o.redos_left} free redos left`}
                onClick={() => setAskReason(true)}
              >
                Redo ({o.redos_left})
              </Button>}
            </div>
          )
        )}
        {o.image_url && !generating && account && (
          <button type="button" aria-pressed={saved} className="dc-textlink" onClick={() => {
            try {
              setSaved(toggleSavedLook({ shootId: shoot.id, imageId: o.id, url: o.image_url!, preview: o.preview, title: "Photo " + (o.position + 1), workspaceId: account.workspace_id }));
              setSaveError(false);
            } catch { setSaveError(true); }
          }}><Bookmark size={16} aria-hidden /> {saved ? "Saved look" : "Save look"}</button>
        )}
        {saveError && <p role="alert">Could not update saved looks in this browser.</p>}
        {o.image_url && !generating && !shoot.finalized && (
          <details className="text-sm" onToggle={(e) => { if (e.currentTarget.open) setFeedback(true); }}>
            <summary className="cursor-pointer font-medium">Give feedback</summary>
            {/* loaded on first open, then kept so typed text survives closing */}
            {feedback && <ImageFeedback key={o.redo_count} shootId={shoot.id} outputId={o.id} version={o.redo_count} saveDraftRef={saveDraft} />}
          </details>
        )}
        {o.image_url && accepted && !o.qa_override && (
          <details className="text-sm">
            <summary className="cursor-pointer font-medium">Use this image in another tool</summary>
            {TOOLS.filter((tool) => WORKSPACE_TOOLS.includes(toolSlug(tool.id).replaceAll("-", "_"))).map((t) => (
              <Link className="block py-2 hover:underline" key={t.id} href={toolPath(t.id) + "?source=" + o.id}>
                {t.label}
              </Link>
            ))}
          </details>
        )}
        <ErrorNote error={keep.error || redo.error || download.error} />
      </div>
    </article>
  );
}

/** Kept image: Download (metadata-free copy only) plus the cleaning status. */
function DownloadRow({ output: o, pending, onDownload }: { output: Output; pending: boolean; onDownload: () => void }) {
  const failed = o.clean_status === "failed";
  return (
    <div className="space-y-1.5">
      <Button variant={failed ? "danger" : "primary"} className={`w-full px-2 ${failed ? "!rounded-lg" : "dc-primary"}`} loading={pending} onClick={onDownload}>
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
