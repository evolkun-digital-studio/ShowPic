"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useParams, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { Bookmark, Download, Loader2, Share2, UserRoundPlus } from "lucide-react";
import { ActionTile, Card, ErrorBox, Img, Pill, StudioShell, btnPrimary, btnSecondary, cx } from "@/components/studio/StudioShell";
import { ANGLES, POSES, SCENES } from "@/config/studio";
import { api } from "@/lib/api";
import { ProtectedImage } from "@/components/ProtectedImage";
import { editLook, getShoot, isLookSaved, toggleSavedLook } from "@/lib/studio-api";
import { isDemoId } from "@/lib/studio-mode";
import type { Angle, Pose, Scene } from "@/lib/types";

type View = "Apparel" | "On model" | "Compare";

function Look() {
  const { id } = useParams<{ id: string }>();
  const params = useSearchParams();
  const qc = useQueryClient();
  const shoot = useQuery({
    queryKey: ["studio-shoot", id],
    queryFn: () => getShoot(id),
    refetchInterval: (q) => (q.state.data?.status === "done" || q.state.data?.status === "failed" ? false : 2000),
  });
  const [view, setView] = useState<View>("Compare");
  const [selected, setSelected] = useState<string | null>(params.get("image"));
  const [pose, setPose] = useState<Pose>("Standing");
  const [angle, setAngle] = useState<Angle>("Front");
  const [scene, setScene] = useState<Scene>("Studio");
  const [applying, setApplying] = useState(false);
  const [applyError, setApplyError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const [downloading, setDownloading] = useState(false);

  const data = shoot.data;
  const current = data?.images.find((i) => i.id === selected) ?? data?.images[0];
  // Demo shoots show canned sample images: never place them next to the user's garment as if generated from it.
  const demo = isDemoId(id);
  const shownView: View = demo ? "On model" : view;

  useEffect(() => {
    if (current) { setPose(current.pose); setAngle(current.angle); setScene(current.scene); setSaved(isLookSaved(current.id)); }
  }, [current?.id]); // eslint-disable-line react-hooks/exhaustive-deps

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

  async function apply() {
    setApplyError(null);
    setApplying(true);
    try {
      const img = await editLook(data!.id, current!.id, { pose, angle, scene });
      await qc.invalidateQueries({ queryKey: ["studio-shoot", id] });
      if (img) setSelected(img.id);
    } catch (e) {
      setApplyError(e instanceof Error ? e.message : "Could not apply the changes.");
    } finally {
      setApplying(false);
    }
  }

  /** Real shoots download the metadata-free copy. An image not kept yet is kept first (it uses the credit
   *  already reserved for it when the shoot started), then downloaded. Demo images are plain files. */
  async function download() {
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
      await api.downloadOutput({ download_url: url, position: img.position });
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
          <h1 className="mt-1 break-words text-[24px] font-normal sm:text-[30px]"><span className="text-sp-text">{demo ? "Sample look" : `${data.apparel.name} on ${data.modelName}`}</span> <span className="text-sp-text3">· {current.scene}</span></h1>
        </div>
        {!demo && <div role="group" aria-label="View" className="flex w-full rounded-full border border-white bg-sp-card p-1 sm:w-auto">
          {(["Apparel", "On model", "Compare"] as View[]).map((v) => (
            <button key={v} type="button" aria-pressed={view === v} onClick={() => setView(v)}
              className={cx("min-h-[44px] flex-1 rounded-full px-3 text-[13px] font-semibold sm:flex-none sm:px-5", view === v ? "bg-white on-white text-[#0B0B0D]" : "text-sp-text2 hover:text-sp-text")}>
              {v}
            </button>
          ))}
        </div>}
      </div>
      {demo && (
        <p role="note" className="mb-6 rounded-[14px] bg-[#FFF4E5] px-4 py-3 text-[13.5px] font-semibold text-[#7A4B00]">
          Demo: this is a sample image from our gallery. It was not generated from your garment.{" "}
          <Link href="/shoot" className="underline underline-offset-2">Sign in to shoot your own</Link>
        </p>
      )}

      <div className="flex flex-wrap gap-6">
        <div className="min-w-0 flex-1 basis-full lg:basis-0">
          {shownView === "Compare" ? (
            <div className="grid grid-cols-2 gap-3 sm:gap-4">
              <figure><ApparelStage /><figcaption className="mt-2 text-[12px] text-sp-text2">Apparel</figcaption></figure>
              <figure>
                <ProtectedImage src={current.url} alt={`On model, ${current.pose}, ${current.angle}`} preview={!!current.preview} ratio="3/4" className="rounded-[14px] bg-sp-inset outline outline-2 outline-white" />
                <figcaption className="mt-2 text-[12px] text-sp-text2">On model · {current.pose} · {current.angle}</figcaption>
              </figure>
            </div>
          ) : (
            <div className="mx-auto max-h-[760px] max-w-[608px]">
              {shownView === "Apparel" ? <ApparelStage big /> : (
                <>
                  <ProtectedImage src={current.url} alt="On model" preview={!!current.preview} ratio="4/5" className="rounded-[14px] bg-sp-inset" />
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

          <Card className="!p-5 sm:!p-6">
            {([["Pose", POSES, pose, setPose], ["Camera angle", ANGLES, angle, setAngle], ["Scene", SCENES.filter((s) => s !== "Runway"), scene, setScene]] as const).map(([label, opts, val, set]) => (
              <div key={label}>
                <p className="mb-2 text-[12px] font-semibold text-sp-text2">{label}</p>
                <div role="group" aria-label={label} className="flex flex-wrap gap-2">
                  {opts.map((o) => <Pill key={o} active={o === val} onClick={() => (set as (v: string) => void)(o)}>{o}</Pill>)}
                </div>
              </div>
            ))}
            {applyError && <ErrorBox message={applyError} onRetry={apply} />}
            <button type="button" onClick={apply} disabled={applying} className={cx(btnPrimary, "w-full")}>
              {applying && <Loader2 size={16} className="animate-spin" aria-hidden />}
              {applying ? "Applying…" : "Apply changes · 1 credit"}
            </button>
          </Card>

          <div className="grid grid-cols-4 gap-1 card-glow rounded-[24px] p-2 sm:p-4 [&>*]:min-w-0">
            <button type="button" onClick={download} disabled={downloading} className="flex min-h-[44px] flex-col items-center gap-2 rounded-2xl p-2 hover:bg-sp-inset disabled:opacity-60">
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
            <ActionTile icon={UserRoundPlus} label="New model" href="/shoot" />
          </div>
          {notice && <p role="status" className="text-[13px] text-sp-text2">{notice}</p>}
        </aside>
      </div>

      <section className="mt-8 sm:mt-10">
        <h2 className="mb-4 text-xl font-bold">All shots from this shoot</h2>
        <div className="grid grid-cols-3 gap-2 sm:gap-3 sm:[grid-template-columns:repeat(auto-fill,minmax(150px,1fr))]">
          {data.images.map((im, i) => (
            <button key={im.id} type="button" aria-pressed={im.id === current.id} aria-label={`Shot ${i + 1}: ${im.pose}, ${im.angle}`} onClick={() => setSelected(im.id)}
              className={cx("rounded-[14px]", im.id === current.id && "outline outline-2 outline-white")}>
              <ProtectedImage src={im.url} alt="" preview={!!im.preview} ratio="3/4" className="rounded-[14px] bg-sp-inset" />
            </button>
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
