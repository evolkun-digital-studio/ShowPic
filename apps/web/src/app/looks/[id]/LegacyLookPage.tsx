"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useParams, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useRef, useState } from "react";
import { Bookmark, Download, Loader2, Share2, UserRoundPlus } from "lucide-react";
import { ActionTile, Card, ErrorBox, Img, Pill, StudioShell, btnPrimary, btnSecondary, cx } from "@/components/studio/StudioShell";
import { ApiError, api, type RedoReason } from "@/lib/api";
import { ImageFeedback, type SaveDraft } from "@/components/ImageFeedback";
import { ProtectedImage } from "@/components/ProtectedImage";
import { getShoot, isLookSaved, regenerateLook, toggleSavedLook } from "@/lib/studio-api";
import type { ShootResult, ShotImage } from "@/lib/types";

type View = "Apparel" | "On model" | "Compare";

/** What the user can say was wrong; none selected sends "other". Stored with the redo (outputs.redo_reasons). */
const REDO_REASONS: { id: RedoReason; label: string }[] = [
  { id: "colour", label: "Colour" },
  { id: "logo", label: "Logo" },
  { id: "print", label: "Print" },
  { id: "fit", label: "Fit" },
  { id: "face", label: "Face" },
  { id: "pose", label: "Pose" },
  { id: "background", label: "Background" },
  { id: "other", label: "Other" },
];

/** /redo errors that mean "this image can't be regenerated right now": shown as plain text under a disabled button. */
const BLOCKING_COPY: Record<string, string> = {
  redo_limit: "No free regenerations left for this image.",
  already_kept: "This image is saved and can't be regenerated.",
  shoot_finalised: "This shoot is finished.",
  output_busy: "Still generating…",
};

const isRegenerating = (img: ShotImage) => img.status === "pending" || img.status === "generating";

/** Why the current image can't be regenerated, from what the server last told us; null = allowed. Demo images
 *  carry none of these fields, so they are always allowed. */
function blockedReason(shoot: ShootResult, img: ShotImage): string | null {
  if (isRegenerating(img)) return BLOCKING_COPY.output_busy;
  if (img.kept) return BLOCKING_COPY.already_kept;
  if (shoot.finalised) return BLOCKING_COPY.shoot_finalised;
  if (img.redosLeft === 0) return BLOCKING_COPY.redo_limit;
  return null;
}

function Look() {
  const { id } = useParams<{ id: string }>();
  const params = useSearchParams();
  const qc = useQueryClient();
  const shoot = useQuery({
    queryKey: ["studio-shoot", id],
    queryFn: () => getShoot(id),
    // Poll while the shoot runs, and while any image is being regenerated: a redo only sets that output back to
    // pending, the shoot itself stays "done", so shoot status alone would never restart polling.
    refetchInterval: (q) => {
      const d = q.state.data;
      if (!d) return 2000;
      return d.status === "done" || d.status === "failed" ? (d.images.some(isRegenerating) ? 2000 : false) : 2000;
    },
  });
  const [view, setView] = useState<View>("Compare");
  const [selected, setSelected] = useState<string | null>(params.get("image"));
  const [reason, setReason] = useState<RedoReason | null>(null);
  const [regenerating, setRegenerating] = useState(false);
  const [regenError, setRegenError] = useState<string | null>(null);
  // A blocking answer from /redo (e.g. the spend cap, or limits the cached data did not know yet), per image
  const [serverBlock, setServerBlock] = useState<{ imageId: string; message: string } | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const [downloading, setDownloading] = useState(false);
  const saveDraft = useRef<SaveDraft | null>(null);

  const data = shoot.data;
  const current = data?.images.find((i) => i.id === selected) ?? data?.images[0];

  useEffect(() => {
    if (current) { setSaved(isLookSaved(current.id)); setReason(null); setRegenError(null); }
  }, [current?.id]); // eslint-disable-line react-hooks/exhaustive-deps

  // Announce when a regeneration finishes (the role="status" notice line); the new image replaces the old one in place
  const wasRegenerating = useRef<Record<string, boolean>>({});
  useEffect(() => {
    for (const img of data?.images ?? []) {
      const busy = isRegenerating(img);
      if (wasRegenerating.current[img.id] && !busy) {
        setNotice(img.status === "failed" ? "Regeneration failed. The previous version is still shown." : "New version ready.");
      }
      wasRegenerating.current[img.id] = busy;
    }
  }, [data]);

  if (shoot.isLoading) return <div className="flex justify-center py-24 text-sp-text2"><Loader2 className="animate-spin" aria-label="Loading" /></div>;
  if (shoot.isError || !data) return <div className="p-8"><ErrorBox message={shoot.error instanceof Error ? shoot.error.message : "Could not load this look."} onRetry={() => shoot.refetch()} /></div>;
  if (!current) {
    return (
      <div className="p-8 text-center text-sp-text2">
        {data.status === "done" || data.status === "failed" ? "This shoot has no images yet." : "Your shoot is still being generated…"}
        <div className="mt-4"><Link href="/shoot" className={btnSecondary}>Back to the shoot</Link></div>
      </div>
    );
  }

  const blocked = blockedReason(data, current) ?? (serverBlock?.imageId === current.id ? serverBlock.message : null);

  async function regenerate() {
    const img = current!;
    setRegenError(null);
    setRegenerating(true);
    // Text the customer typed but did not save counts too: it would be ignored otherwise
    if (saveDraft.current && !(await saveDraft.current())) {
      setRegenError("Your feedback could not be saved, so nothing was regenerated.");
      setRegenerating(false);
      return;
    }
    setNotice("Regenerating this image…");
    try {
      const fresh = await regenerateLook(data!.id, img.id, reason ?? "other");
      await qc.invalidateQueries({ queryKey: ["studio-shoot", id] });
      if (fresh) { setSelected(fresh.id); setNotice("New version ready."); } // demo: a new image is added at once
      setReason(null);
    } catch (e) {
      setNotice(null);
      if (e instanceof ApiError && (e.code in BLOCKING_COPY || e.code === "spend_cap_reached")) {
        // the server knew something the cached shoot did not: show it as the button's reason, and refresh
        setServerBlock({ imageId: img.id, message: BLOCKING_COPY[e.code] ?? e.message });
        void qc.invalidateQueries({ queryKey: ["studio-shoot", id] });
      } else {
        setRegenError(e instanceof Error ? e.message : "Could not regenerate this image.");
      }
    } finally {
      setRegenerating(false);
    }
  }

  /** Real shoots download the metadata-free copy. An image not kept yet is kept first (it uses the credit
   *  already reserved for it when the shoot started), then downloaded. Demo images are plain files. */
  async function download(format: "png" | "jpeg" = "png") {
    const img = current!;
    if (img.position === undefined) {
      const a = document.createElement("a");
      a.href = img.url;
      a.download = "";
      a.click();
      return;
    }
    setDownloading(true);
    setNotice(null);
    try {
      let url = img.downloadUrl;
      if (!url) {
        setNotice("Saving this image to your shoot...");
        url = (await api.keep(data!.id, img.id)).download_url;
        void qc.invalidateQueries({ queryKey: ["studio-shoot", id] });
      }
      if (!url) throw new Error("This image can't be downloaded yet - try again in a moment.");
      setNotice("Preparing download...");
      await api.downloadOutput({ download_url: url, position: img.position }, format);
      setNotice("Download started.");
    } catch (e) {
      setNotice(e instanceof Error ? e.message : "Download failed - try again.");
    } finally {
      setDownloading(false);
    }
  }

  async function share() {
    const url = window.location.href;
    try {
      if (navigator.share) await navigator.share({ title: "ShowPic look", url });
      else { await navigator.clipboard.writeText(url); setNotice("Link copied."); }
    } catch { /* share sheet dismissed */ }
  }

  const apparelImg = data.apparel.url;
  const ApparelStage = ({ big }: { big?: boolean }) =>
    apparelImg ? (
      <Img src={apparelImg} alt={data.apparel.name} ratio={big ? "4/5" : "3/4"} fit="contain" className="!bg-sp-apparel" sizes="600px" />
    ) : (
      <div className="flex aspect-[3/4] items-center justify-center rounded-[14px] bg-sp-inset text-sm text-sp-text2">No apparel image</div>
    );

  return (
    <div className="mx-auto max-w-[1320px] px-4 py-4 sm:px-8 sm:py-8">
      <div className="mb-6 flex flex-wrap items-end gap-4">
        <div className="mr-auto min-w-0">
          <p className="text-[12px] font-semibold tracking-wider text-sp-text3">STEP 3 · THE LOOK</p>
          <h1 className="mt-1 break-words text-[24px] font-normal sm:text-[30px]"><span className="text-sp-text">{data.apparel.name} on {data.modelName}</span> <span className="text-sp-text3">· {current.scene}</span></h1>
        </div>
        <div role="group" aria-label="View" className="flex w-full rounded-full border border-white bg-sp-card p-1 sm:w-auto">
          {(["Apparel", "On model", "Compare"] as View[]).map((v) => (
            <button key={v} type="button" aria-pressed={view === v} onClick={() => setView(v)}
              className={cx("min-h-[44px] flex-1 rounded-full px-3 text-[13px] font-semibold sm:flex-none sm:px-5", view === v ? "bg-white on-white text-[#0B0B0D]" : "text-sp-text2 hover:text-sp-text")}>
              {v}
            </button>
          ))}
        </div>
      </div>

      <div className="flex flex-wrap gap-6">
        <div className="min-w-0 flex-1 basis-full lg:basis-0">
          {view === "Compare" ? (
            <div className="grid grid-cols-2 gap-3 sm:gap-4">
              <figure><ApparelStage /><figcaption className="mt-2 text-[12px] text-sp-text2">Apparel</figcaption></figure>
              <figure>
                <ProtectedImage src={current.url} alt={`On model, ${current.pose}, ${current.angle}`} preview={!!current.preview} ratio="3/4" fit="contain" className="rounded-[14px] bg-sp-inset outline outline-2 outline-white" />
                <figcaption className="mt-2 text-[12px] text-sp-text2">On model · {current.pose} · {current.angle}</figcaption>
              </figure>
            </div>
          ) : (
            <div className="mx-auto max-h-[760px] max-w-[608px]">
              {view === "Apparel" ? <ApparelStage big /> : (
                <>
                  {/* contain, not cover: the whole frame of the library photo, never cropped by the box */}
                  <ProtectedImage src={current.url} alt="On model" preview={!!current.preview} ratio="4/5" fit="contain" className="rounded-[14px] bg-sp-inset" />
                </>
              )}
            </div>
          )}
        </div>

        <aside className="flex w-full flex-col gap-4 lg:w-[380px]">
          <Card className="!flex-row !flex-wrap !items-center !gap-3 !p-4 sm:!p-5">
            <div className="w-14 shrink-0">
              {apparelImg ? <Img src={apparelImg} alt="" fit="contain" className="!rounded-lg !bg-sp-apparel" sizes="56px" /> : <div className="aspect-[3/4] bg-sp-inset" />}
            </div>
            <div className="min-w-0 flex-1">
              <p className="truncate text-[15px] font-bold">{data.apparel.name}</p>
              <p className="text-[12px] text-sp-text2">{data.apparel.category || "Apparel"} · SKU {data.apparel.sku}</p>
            </div>
            <Link href="/shoot" className="inline-flex min-h-[44px] items-center text-[13px] font-semibold text-sp-text underline-offset-4 hover:underline lg:inline lg:min-h-0">Change apparel</Link>
          </Card>

          {/* demo images have no position and nothing on the server to rate */}
          {current.position !== undefined && !isRegenerating(current) && (
            <ImageFeedback key={`${current.id}-${current.redoCount ?? 0}`} shootId={data.id} outputId={current.id} version={current.redoCount ?? 0} saveDraftRef={saveDraft} />
          )}

          <Card className="!p-5 sm:!p-6">
            <div>
              <h2 className="text-[15px] font-bold">Not happy with this shot?</h2>
              <p className="mt-1 text-[13px] text-sp-text2">Generate a new version of this image. Your apparel, model and scene stay the same.</p>
            </div>
            {!blocked && (
              <div>
                <p className="mb-2 text-[12px] font-semibold text-sp-text3">What&apos;s wrong? (optional)</p>
                <div role="group" aria-label="What's wrong? (optional)" className="flex flex-wrap gap-2">
                  {REDO_REASONS.map((r) => (
                    <Pill key={r.id} active={reason === r.id} onClick={() => setReason(reason === r.id ? null : r.id)}>{r.label}</Pill>
                  ))}
                </div>
              </div>
            )}
            {regenError && <ErrorBox message={regenError} onRetry={regenerate} />}
            <div>
              <button
                type="button"
                onClick={regenerate}
                disabled={regenerating || !!blocked}
                aria-describedby={blocked ? "regenerate-blocked" : undefined}
                className={cx(btnPrimary, "w-full")}
              >
                {(regenerating || isRegenerating(current)) && <Loader2 size={16} className="animate-spin" aria-hidden />}
                {regenerating || isRegenerating(current)
                  ? "Regenerating…"
                  : current.redosLeft === undefined || (blocked && current.redosLeft > 0) // the count only matters when it is what stops you
                    ? "Regenerate"
                    : `Regenerate · ${current.redosLeft} left`}
              </button>
              {blocked && <p id="regenerate-blocked" className="mt-2 text-[13px] text-sp-text2">{blocked}</p>}
            </div>
          </Card>

          <div className="grid grid-cols-4 gap-1 card-glow rounded-[24px] p-2 sm:p-4 [&>*]:min-w-0">
            <button
              type="button"
              onClick={() => download()}
              disabled={downloading || current.accepted === false}
              aria-describedby={current.accepted === false ? "qa-blocked" : undefined}
              className="flex min-h-[44px] flex-col items-center gap-2 rounded-2xl p-2 hover:bg-sp-inset disabled:opacity-60"
            >
              <span className="inline-flex h-[52px] w-[52px] items-center justify-center rounded-full bg-white on-white text-[#0B0B0D]">
                {downloading ? <Loader2 size={22} color="#0B0B0D" className="animate-spin" aria-hidden /> : <Download size={22} color="#0B0B0D" aria-hidden />}
              </span>
              <span className="text-center text-[12.5px] text-sp-text3">Download</span>
            </button>
            <ActionTile icon={Share2} label="Share" onClick={share} />
            <ActionTile
              icon={Bookmark}
              label={saved ? "Saved" : "Save"}
              onClick={() => {
                const now = toggleSavedLook({ shootId: data.id, imageId: current.id, url: current.url, preview: current.preview, title: `${data.apparel.name} on ${data.modelName} · ${current.scene}` });
                setSaved(now);
                setNotice(now ? "Saved to My looks." : "Removed from My looks.");
              }}
            />
            <ActionTile icon={UserRoundPlus} label="New shoot" href="/shoot" />
          </div>
          {current.position !== undefined && current.accepted !== false && (
            <p className="text-[13px] text-sp-text2">
              Downloads are full-size PNG, lossless.{" "}
              <button type="button" onClick={() => download("jpeg")} disabled={downloading}
                className="font-semibold text-sp-text underline underline-offset-4 disabled:opacity-60">
                Download JPEG instead
              </button>{" "}
              (smaller file, same size).
            </p>
          )}
          {current.accepted === false && (
            // Mandatory quality checks (shared QA gate): FAIL or UNKNOWN can't be kept or downloaded
            <p id="qa-blocked" role="status" className="text-[13px] text-sp-text2">
              This image hasn&apos;t passed every required quality check yet, so it can&apos;t be downloaded.
              {current.blockedReason ? ` (${current.blockedReason})` : ""}
            </p>
          )}
          {notice && <p role="status" className="text-[13px] text-sp-text2">{notice}</p>}
        </aside>
      </div>

      <section className="mt-8 sm:mt-10">
        <h2 className="mb-4 text-xl font-bold">All shots from this shoot</h2>
        <div className="grid grid-cols-3 gap-2 sm:gap-3 sm:[grid-template-columns:repeat(auto-fill,minmax(150px,1fr))]">
          {data.images.map((im, i) => (
            // Not a <button> around the image: ProtectedImage renders its own "retry" button when a link fails, and
            // a button inside a button is invalid HTML (React error + hydration mismatch). The select button sits on top.
            <div key={im.id} className={cx("relative rounded-[14px]", im.id === current.id && "outline outline-2 outline-white")}>
              <ProtectedImage src={im.url} alt="" preview={!!im.preview} ratio="3/4" className="rounded-[14px] bg-sp-inset"
                onRefresh={() => shoot.refetch()} />
              <button type="button" aria-pressed={im.id === current.id} aria-label={`Shot ${i + 1}: ${im.pose}, ${im.angle}`}
                onClick={() => setSelected(im.id)} className="absolute inset-0 rounded-[14px]" />
            </div>
          ))}
        </div>
      </section>
    </div>
  );
}

export default function LookPage() {
  return (
    <StudioShell breadcrumb={[{ label: "Home", href: "/" }, { label: "Model shoot", href: "/shoot" }, { label: "Your look" }]}>
      <Suspense fallback={null}><Look /></Suspense>
    </StudioShell>
  );
}
