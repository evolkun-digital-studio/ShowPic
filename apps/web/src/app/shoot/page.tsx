"use client";

import { useQuery } from "@tanstack/react-query";
import Image from "next/image";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useRef, useState } from "react";
import { ArrowLeft, ArrowRight, CloudUpload, Loader2, Plus } from "lucide-react";
import { ErrorBox, IconCircle, Img, Pill, SiteImg, StudioShell, btnPrimary, btnSecondary, cx } from "@/components/studio/StudioShell";
import {
  ACCEPTED_TYPES, CATEGORIES, CREDITS_PER_SHOT, MAX_UPLOAD_MB, SCENES, SHOT_COUNTS, TOOLS,
} from "@/config/studio";
import { createShoot, getModels, getShoot, uploadApparel } from "@/lib/studio-api";
import type { ApparelCategory, Scene, ToolId, UploadedApparel } from "@/lib/types";

function Step({ n, title, children }: { n: number; title: string; children: React.ReactNode }) {
  return (
    <section className="pb-2">
      <h3 className="mb-3 flex items-center gap-2 text-[15px] font-bold">
        <span className="flex h-[22px] w-[22px] items-center justify-center rounded-full bg-white text-[12px] font-bold on-white text-[#0B0B0D]">{n}</span>
        {title}
      </h3>
      {children}
    </section>
  );
}

function Workspace() {
  const params = useSearchParams();
  const router = useRouter();
  const tool = (TOOLS.find((t) => t.id === params.get("tool")) ?? TOOLS[0]);

  const [category, setCategory] = useState<ApparelCategory>("Dress");
  const [apparel, setApparel] = useState<UploadedApparel | null>(null);
  const [preview, setPreview] = useState<string | null>(null);
  const [uploading, setUploading] = useState(false);
  const [uploadError, setUploadError] = useState<string | null>(null);
  const [dragging, setDragging] = useState(false);
  const fileRef = useRef<HTMLInputElement>(null);
  const lastFile = useRef<File | null>(null);

  const [modelId, setModelId] = useState<string | null>(null);
  const [scene, setScene] = useState<Scene>("Studio");
  const [shots, setShots] = useState<number>(4);
  const [shootId, setShootId] = useState<string | null>(params.get("shoot"));
  const [starting, setStarting] = useState(false);
  const [genError, setGenError] = useState<string | null>(null);

  const models = useQuery({ queryKey: ["studio-models"], queryFn: getModels });
  const shoot = useQuery({
    queryKey: ["studio-shoot", shootId],
    queryFn: () => getShoot(shootId!),
    enabled: !!shootId,
    refetchInterval: (q) => (q.state.data && ["done", "failed"].includes(q.state.data.status) ? false : 1500),
  });

  const setTool = (id: ToolId) => {
    const sp = new URLSearchParams(params.toString());
    sp.set("tool", id);
    router.replace(`/shoot?${sp}`, { scroll: false });
  };

  async function handleFile(file: File) {
    setUploadError(null);
    if (!ACCEPTED_TYPES.includes(file.type)) return setUploadError("Use a JPG, PNG or WebP image.");
    if (file.size > MAX_UPLOAD_MB * 1024 * 1024) return setUploadError(`Images must be under ${MAX_UPLOAD_MB} MB.`);
    lastFile.current = file;
    setPreview(URL.createObjectURL(file));
    setApparel(null);
    setUploading(true);
    try {
      setApparel(await uploadApparel(file, category));
    } catch (e) {
      setUploadError(e instanceof Error ? e.message : "Upload failed.");
    } finally {
      setUploading(false);
    }
  }

  const model = models.data?.find((m) => m.id === modelId);
  const generating = starting || (!!shootId && shoot.data?.status !== "done" && shoot.data?.status !== "failed" && !shoot.isError);

  async function generate() {
    if (!apparel || !model) return;
    setGenError(null);
    setStarting(true);
    try {
      const { shootId: id } = await createShoot({
        apparelId: apparel.id, apparelUrl: apparel.url, apparelName: apparel.name, category,
        modelId: model.id, modelName: model.name, scene, shots, tool: tool.id,
      });
      setShootId(id);
    } catch (e) {
      setGenError(e instanceof Error ? e.message : "Could not start the shoot.");
    } finally {
      setStarting(false);
    }
  }

  const results = shoot.data?.status === "done" ? shoot.data : null;

  // On phones the preview sits below the settings card: bring it into view when a shoot starts.
  const previewRef = useRef<HTMLElement>(null);
  useEffect(() => {
    if ((starting || shootId) && window.matchMedia("(max-width: 767px)").matches) {
      previewRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
    }
  }, [starting, shootId]);

  return (
    <div className="flex flex-wrap">
      {/* Tool list */}
      <nav aria-label="Tools" className="w-full px-4 pt-2 md:w-[210px] md:p-4">
        <Link href="/" className="mb-3 flex min-h-[44px] items-center gap-2 rounded-full px-3 text-sm text-sp-text2 hover:text-sp-text">
          <ArrowLeft size={16} aria-hidden /> Home
        </Link>
        <div className="sp-scroll -mx-4 flex gap-1 overflow-x-auto px-4 md:mx-0 md:flex-col md:overflow-visible md:px-0">
          {TOOLS.map((t) => (
            <button
              key={t.id}
              type="button"
              aria-pressed={t.id === tool.id}
              onClick={() => setTool(t.id)}
              className={cx(
                "min-h-[44px] shrink-0 whitespace-nowrap rounded-full px-4 text-left text-sm font-medium",
                t.id === tool.id ? "bg-sp-card text-white" : "text-sp-text2 hover:text-sp-text",
              )}
            >
              {t.label}
            </button>
          ))}
        </div>
      </nav>

      {/* Settings */}
      <div className="m-4 flex w-[calc(100%-2rem)] flex-col gap-5 self-start card-glow rounded-[24px] px-4 py-5 sm:px-6 sm:py-[26px] md:w-[340px]">
        <h2 className="text-xl font-bold">{tool.label}</h2>

        <Step n={1} title="Apparel">
          <button
            type="button"
            onClick={() => fileRef.current?.click()}
            onDragOver={(e) => { e.preventDefault(); setDragging(true); }}
            onDragLeave={() => setDragging(false)}
            onDrop={(e) => { e.preventDefault(); setDragging(false); const f = e.dataTransfer.files[0]; if (f) handleFile(f); }}
            className={cx(
              "relative flex h-[150px] w-full items-center justify-center overflow-hidden rounded-[14px] border border-dashed bg-sp-inset text-[13px] text-sp-text2",
              dragging ? "border-white" : "border-[#4A4D55]",
            )}
          >
            {preview ? (
              <>
                <Image src={preview} alt="Uploaded apparel" fill sizes="300px" className="bg-sp-apparel object-contain" />
                <span className="absolute bottom-2 right-2 rounded-full bg-sp-bg/80 px-2 py-0.5 text-[11px] text-sp-text">
                  {uploading ? "Uploading…" : "Replace"}
                </span>
              </>
            ) : (
              <span className="flex flex-col items-center gap-2 px-4"><IconCircle icon={CloudUpload} /> Upload garment (flat-lay, hanger, packshot)</span>
            )}
          </button>
          <input ref={fileRef} type="file" accept={ACCEPTED_TYPES.join(",")} className="hidden" onChange={(e) => { const f = e.target.files?.[0]; if (f) handleFile(f); e.target.value = ""; }} />
          {uploadError && <div className="mt-2"><ErrorBox message={uploadError} onRetry={lastFile.current ? () => handleFile(lastFile.current!) : undefined} /></div>}
          <p className="mb-2 mt-4 text-[12px] font-semibold text-sp-text3">Category</p>
          <div className="flex flex-wrap gap-2" role="group" aria-label="Category">
            {CATEGORIES.map((c) => <Pill key={c} active={c === category} onClick={() => setCategory(c)}>{c}</Pill>)}
          </div>
        </Step>

        <Step n={2} title="AI model">
          {models.isLoading && <div className="grid grid-cols-3 gap-2 min-[400px]:grid-cols-4">{Array.from({ length: 8 }, (_, i) => <div key={i} className="aspect-[3/4] animate-pulse rounded-lg bg-sp-inset" />)}</div>}
          {models.isError && <ErrorBox message="Could not load models." onRetry={() => models.refetch()} />}
          {models.data && (
            <div className="grid grid-cols-3 gap-2 min-[400px]:grid-cols-4" role="group" aria-label="AI model">
              {models.data.slice(0, 8).map((m) => (
                <button
                  key={m.id}
                  type="button"
                  aria-pressed={m.id === modelId}
                  aria-label={`Model ${m.name}`}
                  onClick={() => setModelId(m.id)}
                  className={cx("min-w-0 overflow-hidden rounded-lg border-2", m.id === modelId ? "border-white" : "border-transparent")}
                >
                  <Img src={m.thumbnailUrl} alt="" sizes="(max-width: 399px) 30vw, 80px" className="!rounded-md" />
                </button>
              ))}
            </div>
          )}
          <Link href="/models" className="mt-3 inline-flex min-h-[44px] items-center gap-1 text-[13px] font-semibold text-sp-text">
            <Plus size={14} aria-hidden /> Upload your own model photo
          </Link>
        </Step>

        <Step n={3} title="Scene & pose">
          <div className="flex flex-wrap gap-2" role="group" aria-label="Scene">
            {SCENES.map((s) => <Pill key={s} active={s === scene} onClick={() => setScene(s)}>{s}</Pill>)}
          </div>
          <label className="mt-4 block text-[12px] font-semibold text-sp-text3" htmlFor="shots">Number of shots</label>
          <select
            id="shots"
            value={shots}
            onChange={(e) => setShots(Number(e.target.value))}
            className="mt-2 min-h-[44px] w-full rounded-full border border-sp-control bg-sp-inset px-4 text-base text-sp-text sm:text-sm"
          >
            {SHOT_COUNTS.map((n) => <option key={n} value={n}>{n}</option>)}
          </select>
        </Step>

        {genError && <ErrorBox message={genError} onRetry={generate} />}
        <button type="button" disabled={!apparel || !model || generating || uploading} onClick={generate} className={cx(btnPrimary, "w-full")}>
          {generating && <Loader2 size={16} className="animate-spin" aria-hidden />}
          {generating ? "Generating…" : `Generate shoot · ${shots * CREDITS_PER_SHOT} credits`}
        </button>
      </div>

      {/* Preview */}
      <section ref={previewRef} aria-live="polite" className="min-w-0 flex-1 basis-full scroll-mt-4 px-4 pb-8 pt-2 sm:p-8 md:basis-[320px]">
        {!shootId && !starting && (
          <div className="flex flex-col items-center py-6 text-center">
            <h2 className="text-[24px] font-bold sm:text-[30px]">{tool.label}</h2>
            <p className="mt-2 max-w-md text-sm text-sp-text2">Upload your apparel, pick an AI model and scene, and get a full on-model photoshoot.</p>
            <div className="mt-6 flex items-center justify-center gap-2 sm:mt-8 sm:gap-4">
              {([["Apparel", "shoot-demo-apparel"], ["Model", "shoot-demo-model"]] as const).map(([label, slot]) => (
                <figure key={label} className="w-[30%] max-w-[190px] sm:w-[150px] lg:w-[190px]">
                  <SiteImg slot={slot} alt={label} fit={label === "Apparel" ? "contain" : "cover"} className={cx(label === "Apparel" && "!bg-sp-apparel")} />
                  <figcaption className="mt-2 text-[12px] text-sp-text3">{label}</figcaption>
                </figure>
              ))}
              <ArrowRight className="shrink-0 text-white" aria-hidden />
              <figure className="w-[30%] max-w-[190px] sm:w-[150px] lg:w-[190px]">
                <SiteImg slot="shoot-demo-result" alt="Result" className="outline outline-2 outline-white" />
                <figcaption className="mt-2 text-[12px] text-sp-text3">Result</figcaption>
              </figure>
            </div>
          </div>
        )}

        {shoot.isError && <ErrorBox message={shoot.error instanceof Error ? shoot.error.message : "Could not load the shoot."} onRetry={() => shoot.refetch()} />}
        {shoot.data?.status === "failed" && <ErrorBox message={shoot.data.error || "The shoot failed. Your credits were returned."} onRetry={generate} />}

        {generating && (
          <div>
            <p className="mb-4 flex items-center gap-2 text-sm text-sp-text2"><Loader2 size={16} className="animate-spin" aria-hidden /> Shooting {shots} looks on {model?.name ?? "your model"} in {scene}…</p>
            <div className="grid grid-cols-2 gap-3 sm:gap-4 sm:[grid-template-columns:repeat(auto-fill,minmax(200px,1fr))]">
              {Array.from({ length: shoot.data?.shots ?? shots }, (_, i) => <div key={i} className="aspect-[3/4] animate-pulse rounded-[14px] bg-sp-card" />)}
            </div>
          </div>
        )}

        {results && (
          <div>
            <div className="mb-4 flex flex-wrap items-center gap-3">
              <h2 className="mr-auto text-xl font-bold">Your shoot · {results.images.length} shots</h2>
              <button type="button" onClick={generate} disabled={!apparel || !model} className={cx(btnSecondary, "flex-1 sm:flex-none")}>Regenerate</button>
              <Link href={`/looks/${results.id}`} className={cx(btnPrimary, "flex-1 whitespace-nowrap sm:flex-none")}>Open the look <ArrowRight size={16} aria-hidden /></Link>
            </div>
            {results.images.length === 0 ? (
              <p className="text-sm text-sp-text2">No images passed quality checks. Try regenerating.</p>
            ) : (
              <div className="grid grid-cols-2 gap-3 sm:gap-4 sm:[grid-template-columns:repeat(auto-fill,minmax(200px,1fr))]">
                {results.images.map((im, i) => (
                  <Link key={im.id} href={`/looks/${results.id}?image=${im.id}`} aria-label={`Open shot ${i + 1}`}>
                    <Img src={im.url} alt={`Shot ${i + 1}`} />
                  </Link>
                ))}
              </div>
            )}
          </div>
        )}
      </section>
    </div>
  );
}

export default function ShootPage() {
  return (
    <StudioShell breadcrumb={[{ label: "Home", href: "/" }, { label: "Model shoot" }]}>
      <Suspense fallback={null}>
        <Workspace />
      </Suspense>
    </StudioShell>
  );
}
