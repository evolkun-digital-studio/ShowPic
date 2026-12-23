"use client";
import { useEffect, useCallback, useRef, useState, Suspense } from "react";
import { ImageIcon, Images, Upload, User } from "lucide-react";
import Link from "next/link";
import { notFound, useParams, useSearchParams } from "next/navigation";
import { useMutation, useQuery, useQueryClient, useInfiniteQuery } from "@tanstack/react-query";
import { TOOLS, toolPath, toolSlug } from "@/config/studio";
import { api, uploadFiles, newIdempotencyKey, type ToolSpec, type Job, type Shoot } from "@/lib/api";
import { useRequireAuth } from "@/lib/auth";
import { useDrawer } from "@/components/useDrawer";
import { OutputCard, busy, useShootEvents } from "@/components/OutputCard";
import { FALLBACK_POLL_MS } from "@/lib/shoot-events";
import { StudioShell, IconBadge, Img, btnPrimary, cx } from "@/components/studio/StudioShell";
import { ErrorNote } from "@/components/ui";
import { ProtectedImage } from "@/components/ProtectedImage";
import { forms, defaults, type Values } from "./Forms";
import { BottomSheet, SheetSelect } from "@/components/mobile/Sheet";
import { BeforeAfterSlider, ExamplePreview, GenerateButton, PreviewShimmer, ToolTitle, UploadTile } from "@/components/mobile/ToolMobile";
import { mobileToolBySlug } from "@/config/mobile";
import { buildParams } from "./params";

function Tools({ name }: { name: string }) {
  const [open, toggle] = useState(false);
  const trigger = useRef<HTMLButtonElement>(null),
    panel = useRef<HTMLElement>(null);
  const close = useCallback(() => toggle(false), []);
  useDrawer(open, close, panel, trigger);
  const links = TOOLS.map((t) => (
    <Link
      key={t.id}
      href={toolPath(t.id)}
      onClick={close}
      aria-current={toolSlug(t.id) === name ? "page" : undefined}
      className="badge-host flex min-h-11 items-center gap-3 rounded-full p-1 text-sm font-medium text-sp-secondary hover:bg-sp-sidebar-hover aria-[current=page]:bg-sp-sidebar-active aria-[current=page]:text-sp-primary"
    >
      <IconBadge icon={t.icon} />
      {t.label}
    </Link>
  ));
  return (
    <>
      <button ref={trigger} className="hidden rounded-full bg-white px-5 py-3 text-sm" onClick={() => toggle(true)}>
        Choose tool ▾
      </button>
      <nav aria-label="Tools" className="sidebar-nav card-glow hidden flex-col gap-1 self-start rounded-[24px] p-3 md:sticky md:top-6 md:flex">
        {links}
      </nav>
      {open && (
        <div
          role="dialog"
          aria-modal="true"
          aria-label="Choose tool"
          className="fixed inset-0 z-50 bg-black/30 md:hidden"
          onClick={close}
        >
          <nav
            ref={panel}
            className="sidebar-nav flex h-full w-[85vw] max-w-xs flex-col gap-1 overflow-y-auto bg-sp-card p-4"
          >
            <button className="py-3 text-right" onClick={close}>
              Close ×
            </button>
            {links}
          </nav>
        </div>
      )}
    </>
  );
}

type Input = Pick<Job, "garment_id" | "source_output_id" | "source_keys">;
const dresses = ["dress", "gown", "lehenga", "saree", "skirt", "other"];
function InputPicker({ spec, input, pick, label, second, result, clearResult }: { spec: ToolSpec; input: Input; pick: (i: Input) => void; label: string; second?: React.ReactNode; result?: Shoot; clearResult?: () => void }) {
  const garment = spec.needs_garment;
  const [tab, change] = useState(input.source_output_id ? "My images" : garment ? "My garments" : "Upload");
  const [category, choose] = useState("dress");
  const [preview, show] = useState("");
  const [pending, watch] = useState("");
  const [downloadError, setDownloadError] = useState("");
  // Mobile: "add" sheet, then an optional library sheet (My garments / My images).
  const [sheet, setSheet] = useState<"" | "add" | "My garments" | "My images">("");
  const garments = useQuery({ queryKey: ["Apparels"], queryFn: api.Apparels, enabled: tab === "My garments" || sheet === "My garments" });
  const images = useQuery({ queryKey: ["shoots"], queryFn: api.shoots, enabled: tab === "My images" || sheet === "My images" });
  const analysis = useQuery({
    queryKey: ["Apparel", pending],
    queryFn: () => api.Apparel(pending),
    enabled: !!pending,
    refetchInterval: (q) => (["ready", "rejected"].includes(q.state.data?.status ?? "") ? false : 1200),
  });
  const upload = useMutation({
    mutationFn: async (file: File) => {
      const source_keys = await uploadFiles([file]);
      if (!garment) {
        pick({ source_keys });
        return;
      }
      const g = await api.createApparel({ name: file.name.slice(0, 200), category, source_keys });
      watch(g.id);
    },
  });
  const g = analysis.data;
  const selected = g?.status === "ready" ? g.id : "";
  useEffect(() => {
    if (selected) pick({ garment_id: selected });
  }, [selected, pick]);
  useEffect(
    () => () => {
      if (preview) URL.revokeObjectURL(preview);
    },
    [preview],
  );
  const startUpload = (file: File) => {
    pick({});
    watch("");
    show(URL.createObjectURL(file));
    upload.mutate(file);
  };
  const reset = () => {
    pick({});
    watch("");
    show("");
    upload.reset();
    clearResult?.();
    setDownloadError("");
  };
  const readyGarments = garments.data?.filter((x) => x.status === "ready" && (spec.name !== "dress_tryon" || dresses.includes(x.category)));
  const readyOutputs = images.data?.flatMap((s) => s.outputs).filter((o) => o.image_url && ["ready", "needs_review"].includes(o.status));
  const chosen =
    preview ||
    (input.garment_id && (() => { const x = garments.data?.find((y) => y.id === input.garment_id); return x?.clean_url || x?.image_url; })()) ||
    (input.source_output_id && readyOutputs?.find((o) => o.id === input.source_output_id)?.image_url) ||
    undefined;
  const tileStatus = upload.isPending
    ? "Uploading…"
    : pending && !selected
      ? g?.status === "rejected" ? "Rejected: " + (g.input_quality.issues?.join(", ") ?? "") : "Checking garment…"
      : undefined;
  const libraries = [...(garment || spec.accepts_garment ? (["My garments"] as const) : []), ...(!garment ? (["My images"] as const) : [])];
  const resultOutput = result?.outputs.find((o) => o.image_url && ["ready", "needs_review"].includes(o.status));
  const before = result?.source_url || chosen;
  const downloadResult = async () => {
    if (!resultOutput?.image_url) return;
    try {
      setDownloadError("");
      const response = await fetch(resultOutput.image_url);
      if (!response.ok) throw new Error("Download failed. Please try again.");
      const blob = await response.blob();
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      const extension = blob.type === "image/jpeg" ? "jpg" : blob.type === "image/webp" ? "webp" : "png";
      link.href = url;
      link.download = `showpic-flatlay-${resultOutput.id}.${extension}`;
      document.body.appendChild(link);
      link.click();
      link.remove();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch {
      setDownloadError("Download failed. Please try again.");
    }
  };
  const mobile = (
    <div className="md:hidden">
      {resultOutput && before ? (
        <div className="flex flex-col items-center gap-3">
          <BeforeAfterSlider before={before} after={resultOutput.image_url!} onRemove={reset} onDownload={downloadResult} />
          {result?.status === "done" && <Link className="text-[13px] font-medium text-sp-onpage underline" href={"/looks/" + result.id}>Open in My looks</Link>}
          {downloadError && <p role="alert" className="text-[13px] text-red-700">{downloadError}</p>}
        </div>
      ) : <div className={cx("grid gap-3", second ? "grid-cols-2" : "grid-cols-1 [&>*]:mx-auto [&>*]:max-w-[220px]")}>
        <UploadTile label={label} image={chosen || undefined} status={tileStatus} onOpen={() => setSheet("add")} onRemove={chosen ? reset : undefined} />
        {second}
      </div>}
      <BottomSheet open={sheet === "add"} onClose={() => setSheet("")} title={"Add " + label.toLowerCase()}>
        {garment && (
          <div className="mb-3">
            <p className="mb-2 text-[13px] font-medium text-sp-secondary">Category</p>
            <div className="sp-scroll -mx-4 flex gap-2 overflow-x-auto px-4">
              {(spec.name === "dress_tryon" ? dresses : [...dresses, "top", "shirt", "tshirt", "trousers", "jacket", "jeans", "coat", "knitwear"]).map((x) => (
                <button key={x} type="button" aria-pressed={category === x} onClick={() => choose(x)}
                  className="h-9 shrink-0 rounded-full border border-[#E3E7EA] px-3.5 text-[13px] capitalize aria-pressed:border-transparent aria-pressed:bg-sp-sidebar-active">{x}</button>
              ))}
            </div>
          </div>
        )}
        <label className="m-tap flex min-h-[56px] cursor-pointer items-center gap-3 rounded-2xl px-2 text-[15px] text-sp-primary active:bg-[#F1F5F5]">
          <Upload size={20} className="text-sp-secondary" aria-hidden /> Upload from device
          <input type="file" className="sr-only" accept="image/jpeg,image/png,image/webp" disabled={upload.isPending}
            onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ""; if (f) { if (tab !== "Upload") change("Upload"); startUpload(f); setSheet(""); } }} />
        </label>
        {libraries.map((l) => (
          <button key={l} type="button" onClick={() => setSheet(l)} className="m-tap flex min-h-[56px] w-full items-center gap-3 rounded-2xl px-2 text-left text-[15px] text-sp-primary active:bg-[#F1F5F5]">
            <Images size={20} className="text-sp-secondary" aria-hidden /> Choose from {l}
          </button>
        ))}
      </BottomSheet>
      <BottomSheet open={sheet === "My garments" || sheet === "My images"} onClose={() => setSheet("")} title={sheet || "Library"}>
        <div className="grid grid-cols-3 gap-2 pb-2">
          {sheet === "My garments" && readyGarments?.map((x) => (
            <button key={x.id} type="button" className="m-tap text-left" onClick={() => { show(""); watch(""); change("My garments"); pick({ garment_id: x.id }); setSheet(""); }}>
              {(x.clean_url || x.image_url) && <Img src={(x.clean_url || x.image_url)!} alt={x.name} sizes="30vw" />}
              <span className="mt-1 block truncate text-[12px]">{x.name}</span>
            </button>
          ))}
          {sheet === "My images" && readyOutputs?.map((o) => (
            <button key={o.id} type="button" className="m-tap" onClick={() => { show(""); watch(""); change("My images"); pick({ source_output_id: o.id }); setSheet(""); }}>
              <Img src={o.image_url!} alt="Previous result" sizes="30vw" />
            </button>
          ))}
          {sheet === "My garments" && readyGarments?.length === 0 && <p className="col-span-full py-6 text-center text-[14px] text-sp-secondary">Upload a garment to get started.</p>}
          {sheet === "My images" && readyOutputs?.length === 0 && <p className="col-span-full py-6 text-center text-[14px] text-sp-secondary">Your generated images will appear here.</p>}
        </div>
        <ErrorNote error={garments.error || images.error} />
      </BottomSheet>
      {g?.input_quality.warnings?.length ? <p className="mt-2 text-[12px] text-sp-secondary">{g.input_quality.warnings.join(", ")}</p> : null}
      <div className="mt-2"><ErrorNote error={upload.error || analysis.error} /></div>
    </div>
  );
  const tabs = [
    ...(garment || spec.accepts_garment ? ["My garments"] : []),
    ...(!garment ? ["My images"] : []),
    "Upload",
  ];
  return (
    <>
    {mobile}
    <div className={cx("space-y-3 max-md:hidden", !garment && tab === "Upload" && "sm:grid sm:grid-cols-[auto_minmax(0,1fr)] sm:items-start sm:gap-3 sm:space-y-0")}>
      <div className="flex flex-wrap gap-1">
        {tabs.map((t) => (
          <button
            type="button"
            key={t}
            disabled={upload.isPending}
            className="rounded-full bg-white px-3 py-2 text-xs aria-pressed:bg-sp-sidebar-active"
            aria-pressed={t === tab}
            onClick={() => {
              if (t !== tab) {
                pick({});
                change(t);
                watch("");
                show("");
                upload.reset();
              }
            }}
          >
            {t}
          </button>
        ))}
      </div>
      {tab === "Upload" ? (
        <>
          {garment && (
            <label>
              Category
              <select
                value={category}
                disabled={upload.isPending}
                onChange={(e) => {
                  choose(e.target.value);
                  watch("");
                  pick({});
                  show("");
                }}
              >
                {(spec.name === "dress_tryon"
                  ? dresses
                  : [...dresses, "top", "shirt", "tshirt", "trousers", "jacket", "jeans", "coat", "knitwear"]
                ).map((x) => (
                  <option key={x}>{x}</option>
                ))}
              </select>
            </label>
          )}
          <label className="dropzone block cursor-pointer rounded-xl p-3 text-center focus-within:outline focus-within:outline-2 focus-within:outline-offset-2">
            {preview ? (
              /* eslint-disable-next-line @next/next/no-img-element */
              <img src={preview} className="mx-auto h-10 max-w-full object-contain" alt="Selected input" />
            ) : (
              "Choose a JPG, PNG or WebP"
            )}
            <span className="mx-auto mt-2 block w-fit rounded-md border border-sp-border bg-white px-3 py-1 text-xs text-sp-primary">Choose file</span>
            <input
              key={category}
              type="file"
              className="sr-only"
              accept="image/jpeg,image/png,image/webp"
              disabled={upload.isPending}
              onChange={(e) => {
                const file = e.target.files?.[0];
                if (file) {
                  pick({});
                  watch("");
                  show(URL.createObjectURL(file));
                  upload.mutate(file);
                }
              }}
            />
          </label>
          {upload.isPending && "Uploading…"}
          {pending && !selected && (
            <p>{g?.status === "rejected" ? "Rejected: " + g.input_quality.issues?.join(", ") : "Checking garment…"}</p>
          )}
          {selected && "Garment selected"}
          {g?.input_quality.warnings?.join(", ")}
        </>
      ) : (
        <div className="grid grid-cols-2 gap-2 p-1 sm:grid-cols-3">
          {tab === "My garments" &&
            garments.data &&
            !garments.data.some(
              (g) => g.status === "ready" && (spec.name !== "dress_tryon" || dresses.includes(g.category)),
            ) && <p className="col-span-full">Upload a garment to get started.</p>}
          {tab === "My images" && images.data && !images.data.some((s) => s.outputs.some((o) => o.image_url)) && (
            <p className="col-span-full">Your generated images will appear here.</p>
          )}
          {tab === "My garments"
            ? garments.data
                ?.filter((g) => g.status === "ready" && (spec.name !== "dress_tryon" || dresses.includes(g.category)))
                .map((g) => (
                  <button
                    type="button"
                    className="rounded-xl aria-pressed:ring-2"
                    aria-pressed={input.garment_id === g.id}
                    key={g.id}
                    onClick={() => pick({ garment_id: g.id })}
                  >
                    {(g.clean_url || g.image_url) && <Img src={(g.clean_url || g.image_url)!} alt={g.name} />}
                    <span className="block truncate">{g.name}</span>
                  </button>
                ))
            : images.data
                ?.flatMap((s) => s.outputs)
                .filter((o) => o.image_url && ["ready", "needs_review"].includes(o.status))
                .map((o) => (
                  <button
                    type="button"
                    key={o.id}
                    aria-pressed={input.source_output_id === o.id}
                    className="rounded-xl aria-pressed:ring-2"
                    onClick={() => pick({ source_output_id: o.id })}
                  >
                    <ProtectedImage
                      src={o.image_url!}
                      alt="Previous result"
                      preview={o.preview}
                      ratio="3/4"
                      className="rounded-[14px] bg-sp-inset"
                    />
                  </button>
                ))}
        </div>
      )}
      {input.source_output_id && <p>Previous result selected</p>}
      <ErrorNote error={upload.error || analysis.error || images.error || garments.error} />
    </div>
    </>
  );
}

/** Mobile second tile for AI model try-on: pick one of the brand's AI models (or let the AI choose). */
function ModelTile({ value, set }: { value: string; set: (id: string) => void }) {
  const [open, setOpen] = useState(false);
  const models = useQuery({ queryKey: ["brand-models"], queryFn: api.brandModels });
  const current = models.data?.find((m) => m.id === value);
  return (
    <>
      <UploadTile label={current ? current.name : "AI model"} sub="Optional · AI picks" image={current?.reference_urls[0]}
        onOpen={() => setOpen(true)} onRemove={current ? () => set("") : undefined} />
      <BottomSheet open={open} onClose={() => setOpen(false)} title="Choose AI model">
        <div className="grid grid-cols-3 gap-2 pb-2">
          <button type="button" onClick={() => { set(""); setOpen(false); }}
            className={cx("m-tap flex aspect-[3/4] flex-col items-center justify-center gap-1 rounded-[14px] border text-[12px]", !value ? "border-[#8CCB6E] bg-sp-sidebar-active" : "border-[#E3E7EA]")}>
            <User size={22} aria-hidden /> AI picks
          </button>
          {models.data?.map((m) => (
            <button key={m.id} type="button" onClick={() => { set(m.id); setOpen(false); }} className={cx("m-tap rounded-[16px] text-left", m.id === value && "ring-2 ring-[#8CCB6E]")}>
              {m.reference_urls[0] ? <Img src={m.reference_urls[0]} alt={m.name} sizes="30vw" /> : <div className="aspect-[3/4] rounded-[14px] bg-sp-inset" />}
              <span className="mt-1 block truncate text-[12px]">{m.name}</span>
            </button>
          ))}
        </div>
        <ErrorNote error={models.error} />
      </BottomSheet>
    </>
  );
}

function CreditsSummary({ price, count, balance }: { price: number; count: number; balance?: number }) {
  return (
    <p className="text-xs text-sp-secondary">
      {price} per image · {price * count} credits held · {balance ?? "…"} available
    </p>
  );
}
function RunButton({ disabled, pending }: { disabled: boolean; pending: boolean }) {
  return (
    <button type="submit" disabled={disabled || pending} className={cx(btnPrimary, "w-full")}>
      {pending ? "Starting…" : "Run tool"}
    </button>
  );
}

function ToolHistory({ name, select }: { name: string; select: (id: string) => void }) {
  const history = useInfiniteQuery({
    queryKey: ["tool-history", name],
    queryFn: ({ pageParam }) => api.toolHistory(name, pageParam),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (r) => r.next_cursor ?? undefined,
  });
  return (
    <div className="card-glow shrink-0 rounded-[20px] border border-sp-border p-4">
      <h2 className="text-base font-semibold">Recent jobs</h2>
      <div className="mt-2 flex flex-wrap gap-3 text-[13px] text-sp-secondary">
        {history.data?.pages
          .flatMap((p) => p.items)
          .map((s) => (
            <button key={s.id} type="button" className="w-16 shrink-0 text-left text-xs" onClick={() => select(s.id)}>
              {s.outputs[0]?.image_url ? (
                <ProtectedImage
                  src={s.outputs[0].image_url}
                  alt={s.status}
                  preview={s.outputs[0].preview}
                  ratio="1"
                  className="rounded-[14px] bg-sp-inset"
                />
              ) : (
                s.source_url && <Img src={s.source_url} alt={s.status} ratio="1" />
              )}
              {new Date(s.created_at).toLocaleString()}
            </button>
          ))}
        {!history.data?.pages[0].items.length && "No recent jobs"}
        {history.hasNextPage && <button onClick={() => history.fetchNextPage()}>More</button>}
      </div>
      <ErrorNote error={history.error} />
    </div>
  );
}

function ResultsGrid({ id, refresh, mobileFlatlay = false }: { id: string; refresh: () => void; mobileFlatlay?: boolean }) {
  const liveRef = useRef(false);
  const job = useQuery({
    queryKey: ["shoot", id],
    queryFn: () => api.shoot(id),
    refetchInterval: (q) => (!liveRef.current && busy(q.state.data) ? FALLBACK_POLL_MS : false),
  });
  const s = job.data;
  const live = useShootEvents(id, !s || busy(s));
  useEffect(() => {
    liveRef.current = live;
  }, [live]);
  const finish = useMutation({ mutationFn: () => api.finalize(id), onSuccess: refresh });
  if (!s) return <ErrorNote error={job.error} />;
  const firstDone = s.outputs.find((o) => o.image_url && ["ready", "needs_review"].includes(o.status));
  return (
    <>
    {!mobileFlatlay && <div className="flex flex-col items-center gap-3 md:hidden" aria-live="polite">
      {firstDone && s.source_url ? (
        <BeforeAfterSlider before={s.source_url} after={firstDone.image_url!} />
      ) : busy(s) ? (
        <PreviewShimmer />
      ) : null}
      {s.error && <p role="alert" className="text-[13px] text-red-700">{s.error}</p>}
      {s.status === "done" && <Link className="text-[13px] font-medium text-sp-onpage underline" href={"/looks/" + s.id}>Open in My looks</Link>}
    </div>}
    <div className={mobileFlatlay ? "space-y-3 rounded-2xl bg-white/60 p-4" : "card-glow min-h-[280px] max-md:mt-3 rounded-[20px] border border-sp-border p-5 lg:flex lg:min-h-0 lg:flex-1 lg:flex-col"}>
      {!mobileFlatlay && <h2 className="text-base font-semibold" aria-live="polite">
        Preview · {s.status}
      </h2>}
      {!mobileFlatlay && s.status === "done" && (
        <Link className="underline" href={"/looks/" + s.id}>
          Open the look
        </Link>
      )}
      {s.error && <p role="alert">{s.error}</p>}
      {s.warnings?.length > 0 && <p>Input warnings · {s.warnings.join(", ").replaceAll("_", " ")}</p>}
      <div className={mobileFlatlay ? "space-y-3" : "mt-3 grid gap-3 rounded-xl border border-dashed border-sp-border p-3 sm:grid-cols-2 lg:flex-1"}>
        {!mobileFlatlay && s.source_url && (
          <div>
            <Img src={s.source_url} alt="Before" fit="contain" ratio="2/3" />
            <p>Before</p>
          </div>
        )}
        {s.outputs.map((output) => (
          <OutputCard key={output.id} shoot={s} output={output} onChange={refresh} hideMobileImage={mobileFlatlay} />
        ))}
      </div>
      {!s.finalized && !busy(s) && (
        <button type="button" className={btnPrimary} disabled={finish.isPending} onClick={() => finish.mutate()}>
          Finalize and release unused credits
        </button>
      )}
      <ErrorNote error={finish.error} />
    </div>
    </>
  );
}

function Workspace({ spec }: { spec: ToolSpec }) {
  const query = useSearchParams();
  const qc = useQueryClient();
  const name = spec.name;
  const [input, select] = useState<Input>(
    query.get("source") && !spec.needs_garment
      ? { source_output_id: query.get("source")! }
      : query.get("garment") && spec.needs_garment
        ? { garment_id: query.get("garment")! }
        : {},
  );
  const [values, update] = useState<Values>({
    ...defaults,
    mode: name === "model_changer" ? "look" : "preset",
    ...(query.get("brand_model") ? { brand_model_id: query.get("brand_model")! } : {}),
  });
  const mtool = mobileToolBySlug(useParams<{ tool: string }>().tool);
  const [count, setCount] = useState(1);
  const [id, display] = useState(query.get("shoot") ?? "");
  const flatlayResult = useQuery({ queryKey: ["shoot", id], queryFn: () => api.shoot(id), enabled: name === "flatlay" && !!id });
  const [key, renew] = useState(newIdempotencyKey);
  const pick = useCallback((next: Input) => {
    select(next);
    update((prev) => ({ ...prev, real: "yes", consent: "no" }));
    renew(newIdempotencyKey());
  }, []);
  const set = (k: string, value: string) => {
    update((prev) => ({
      ...prev,
      [k]: value,
      ...(k === "real" ? { consent: "no" } : {}),
    }));
    renew(newIdempotencyKey());
  };
  const credits = useQuery({ queryKey: ["credits"], queryFn: api.credits });
  const presets = useQuery({ queryKey: ["presets"], queryFn: api.presets, enabled: name === "ai_model_tryon" });
  const options = presets.data ?? [];
  const preset =
    options.find((p) => p.id === values.preset_id) ?? options.find((p) => p.slug === "studio-white") ?? options[0];
  const v: Values = { ...values, preset_id: preset?.id ?? "" };
  const price = name === "ai_model_tryon" ? (preset?.credits_per_image ?? 1) : spec.credits_per_image;
  const Form = forms[name];
  const upload = !!input.source_keys && name !== "remove_background";
  const params = buildParams(name, v, upload);
  const refresh = () => {
    for (const k of ["shoot", "shoots", "credits", "studio-credits", "tool-history", "Apparels"])
      qc.invalidateQueries({ queryKey: [k] });
  };
  const run = useMutation({
    mutationFn: (body: Job) =>
      name === "scenario_shoot"
        ? api.generatePhotoshoot(
            { article_image_id: body.garment_id!, num_images: body.num_images, ...(body.params as { gender: string; scenario_slug: string }) },
            key,
          )
        : api.runTool(name, body, key),
    onSuccess: (s) => {
      display(s.id);
      renew(newIdempotencyKey());
      refresh();
      if (matchMedia("(max-width: 767px)").matches) window.scrollTo({ top: 0, behavior: "smooth" });
      else if (matchMedia("(max-width: 1023px)").matches)
        document.getElementById("results")?.scrollIntoView({ block: "start" });
    },
  });
  const disabled = !params || !Object.keys(input).length || (credits.data?.balance ?? -1) < price * count;
  return (
    <>
      <form
        className={cx(
          "card-glow tool-form flex min-w-0 flex-col rounded-[20px] border border-sp-border text-sm",
          // Mobile: bottom-sheet style panel under the preview.
          "max-md:-mx-4 max-md:rounded-b-none max-md:rounded-t-[24px] max-md:border-0 max-md:!bg-white max-md:shadow-[0_-10px_30px_rgba(11,42,58,0.1)]",
          name === "flatlay" && "tool-flatlay",
        )}
        onSubmit={(e) => {
          e.preventDefault();
          if (params && !disabled && !run.isPending) run.mutate({ ...input, num_images: count, params });
        }}
      >
        <div className="tool-body flex-1 p-5">
        <h1 className="text-xl font-semibold max-md:hidden">{spec.label}</h1>
        <div className="md:hidden"><ToolTitle tool={mtool} label={spec.label} /></div>
        <InputPicker spec={spec} input={input} pick={pick} label={mtool?.input ?? "Photo"}
          result={name === "flatlay" ? flatlayResult.data : undefined} clearResult={name === "flatlay" ? () => display("") : undefined}
          second={name === "ai_model_tryon" ? <ModelTile value={v.brand_model_id ?? ""} set={(id) => set("brand_model_id", id)} /> : undefined} />
        {name === "flatlay" && id && <div className="md:hidden"><ResultsGrid key={id} id={id} refresh={refresh} mobileFlatlay /></div>}
        <Form spec={spec} v={v} set={set} presets={options} />
        {(v.angle === "back" || (v.pose === "back_view" && v.mode !== "style_library")) && (
          <p>Back details are guessed unless the garment includes a back photo.</p>
        )}
        {upload && (
          <label>
            <input
              type="checkbox"
              checked={v.real !== "no"}
              onChange={(e) => set("real", e.target.checked ? "yes" : "no")}
            />{" "}
            This photo shows a real person
          </label>
        )}
        {upload && v.real !== "no" && (
          <label>
            <input
              type="checkbox"
              checked={v.consent === "yes"}
              onChange={(e) => set("consent", e.target.checked ? "yes" : "no")}
            />{" "}
            I have written consent from each real person shown.
          </label>
        )}
        {spec.max_images > 1 && (
          <label>
            Images
            <SheetSelect
              title="Images"
              value={String(count)}
              onChange={(x) => {
                setCount(+x);
                renew(newIdempotencyKey());
              }}
              options={Array.from({ length: spec.max_images }, (_, i) => ({ value: String(i + 1), label: String(i + 1) }))}
            />
          </label>
        )}
        <ErrorNote error={run.error || credits.error || presets.error} />
        </div>
        <div className="sticky bottom-0 z-20 space-y-2 rounded-b-[20px] border-t border-sp-border bg-sp-card px-5 pb-[max(1rem,env(safe-area-inset-bottom))] pt-3 max-md:rounded-none max-md:border-0 max-md:bg-white md:static">
        <CreditsSummary count={count} price={price} balance={credits.data?.balance} />
        <div className="max-md:hidden"><RunButton disabled={disabled} pending={run.isPending} /></div>
        <div className="md:hidden"><GenerateButton disabled={disabled} pending={run.isPending} credits={price * count} /></div>
        </div>
      </form>
      <section id="results" className="flex min-w-0 scroll-mt-20 flex-col gap-5 max-md:order-first md:sticky md:top-6 md:self-start">
        {!id && mtool && <div className="pt-2 md:hidden"><ExamplePreview tool={mtool} /></div>}
        {id && name === "flatlay" ? (
          <div className="max-md:hidden"><ResultsGrid key={id} id={id} refresh={refresh} /></div>
        ) : id ? (
          <ResultsGrid key={id} id={id} refresh={refresh} />
        ) : (
          <div className="card-glow flex min-h-[280px] flex-col rounded-[20px] border border-sp-border p-5 max-md:hidden lg:min-h-0 lg:flex-1">
            <h2 className="text-base font-semibold">Preview</h2>
            <div className="mt-3 flex min-h-[180px] flex-1 flex-col items-center justify-center gap-3 rounded-xl border border-dashed border-sp-border p-5 text-center text-[13px] text-sp-secondary">
              <ImageIcon size={24} aria-hidden />
              <p>Run {spec.label} to compare the result with your original.</p>
            </div>
          </div>
        )}
        <div className="max-md:hidden"><ToolHistory name={name} select={display} /></div>
      </section>
    </>
  );
}
function Studio() {
  const slug = useParams<{ tool: string }>().tool;
  const query = useSearchParams();
  const me = useRequireAuth();
  const specs = useQuery({ queryKey: ["tools"], queryFn: api.tools, enabled: !!me.data });
  if (!TOOLS.some((t) => toolSlug(t.id) === slug)) notFound();
  const spec = specs.data?.find((t) => t.name === slug.replaceAll("-", "_"));
  return (
    <StudioShell sidebar={false} mobile="tool" historyHref={"/looks?tool=" + slug.replaceAll("-", "_")} breadcrumb={[{ label: "Home", href: "/" }, { label: "Model shoot" }]}>
      <div data-m-page className="m-page-in grid gap-5 p-4 max-md:min-h-[calc(100dvh-56px-env(safe-area-inset-top))] max-md:content-between max-md:pb-0 md:grid-cols-[230px_minmax(0,1fr)_minmax(0,0.62fr)] md:px-8 lg:grid-cols-[230px_minmax(0,1.4fr)_minmax(300px,1fr)] lg:pb-5">
        <Tools name={slug} />
        {spec ? (
          <Workspace key={slug + query.toString()} spec={spec} />
        ) : specs.error ? (
          <ErrorNote error={specs.error} />
        ) : (
          <p>Loading tools…</p>
        )}
      </div>
    </StudioShell>
  );
}
export default function Page() {
  return (
    <Suspense>
      <Studio />
    </Suspense>
  );
}
