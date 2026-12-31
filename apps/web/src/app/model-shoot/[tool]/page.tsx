"use client";
import { useEffect, useCallback, useRef, useState, Suspense } from "react";
import { ImageIcon } from "lucide-react";
import Link from "next/link";
import { notFound, useParams, useSearchParams } from "next/navigation";
import { useMutation, useQuery, useQueryClient, useInfiniteQuery } from "@tanstack/react-query";
import { TOOLS, toolPath, toolSlug } from "@/config/studio";
import { api, uploadFiles, newIdempotencyKey, type ToolSpec, type Job } from "@/lib/api";
import { useRequireAuth } from "@/lib/auth";
import { useDrawer } from "@/components/useDrawer";
import { OutputCard, busy, useShootEvents } from "@/components/OutputCard";
import { StudioShell, IconBadge, Img, btnPrimary, cx } from "@/components/studio/StudioShell";
import { ErrorNote } from "@/components/ui";
import { ProtectedImage } from "@/components/ProtectedImage";
import { failedScan, rejectionMessage, scanCheck, SCAN_LABEL, type ScanCheck } from "@/lib/garment-scan";
import { waitForApparel } from "@/lib/studio-api";
import { forms, defaults, type Values } from "./Forms";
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
      <button ref={trigger} className="rounded-full bg-white px-5 py-3 text-sm md:hidden" onClick={() => toggle(true)}>
        Choose tool ▾
      </button>
      <nav aria-label="Tools" className="sidebar-nav card-glow hidden flex-col gap-1 rounded-[24px] p-3 md:flex lg:min-h-0 lg:overflow-y-auto" data-lenis-prevent>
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
function InputPicker({ spec, input, pick }: { spec: ToolSpec; input: Input; pick: (i: Input) => void }) {
  const garment = spec.needs_garment;
  const [tab, change] = useState(input.source_output_id ? "My images" : garment ? "My garments" : "Upload");
  const [category, choose] = useState("dress");
  const [preview, show] = useState("");
  const [pending, watch] = useState("");
  const [check, setCheck] = useState<ScanCheck | null>(null);
  const [scanVersion, setScanVersion] = useState(0);
  const uploading = useRef(false);
  const scanAbort = useRef<AbortController | null>(null);
  const garments = useQuery({ queryKey: ["Apparels"], queryFn: api.Apparels, enabled: tab === "My garments" });
  const images = useQuery({ queryKey: ["shoots"], queryFn: api.shoots, enabled: tab === "My images" });
  useEffect(() => {
    if (!pending) return;
    scanAbort.current?.abort();
    const controller = new AbortController();
    scanAbort.current = controller;
    void waitForApparel(pending, controller.signal, setCheck).then((result) => {
      if (!controller.signal.aborted) setCheck(result);
    }).catch(() => { if (!controller.signal.aborted) setCheck(failedScan()); });
    return () => controller.abort();
  }, [pending, scanVersion]);
  const retry = useMutation({
    mutationFn: () => api.reanalyse(pending),
    onSuccess: () => { scanAbort.current?.abort(); setCheck(null); setScanVersion((v) => v + 1); },
  });
  const upload = useMutation({
    mutationFn: async (file: File) => {
      try {
        const source_keys = await uploadFiles([file]);
        if (!garment) {
          pick({ source_keys });
          return;
        }
        const g = await api.createApparel({ name: file.name.slice(0, 200), category, source_keys });
        watch(g.id);
      } finally {
        uploading.current = false;
      }
    },
  });
  const selected = pending && check?.status === "ready" ? pending : "";
  useEffect(() => {
    if (selected) pick({ garment_id: selected });
  }, [selected, pick]);
  useEffect(
    () => () => {
      if (preview) URL.revokeObjectURL(preview);
    },
    [preview],
  );
  const tabs = [
    ...(garment || spec.accepts_garment ? ["My garments"] : []),
    ...(!garment ? ["My images"] : []),
    "Upload",
  ];
  return (
    <div className={cx("space-y-3", !garment && tab === "Upload" && "sm:grid sm:grid-cols-[auto_minmax(0,1fr)] sm:items-start sm:gap-3 sm:space-y-0")}>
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
                scanAbort.current?.abort();
                pick({});
                change(t);
                watch("");
                setCheck(null);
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
                  scanAbort.current?.abort();
                  choose(e.target.value);
                  watch("");
                  setCheck(null);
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
              <span className="relative block overflow-hidden">
                {/* eslint-disable-next-line @next/next/no-img-element */}
                <img src={preview} className={cx("mx-auto max-w-full object-contain", garment ? "h-48" : "h-10")} alt="Selected input" />
                {garment && pending && (!check || check.status === "pending") && <span aria-hidden className="scan-line absolute inset-x-0 h-12" />}
              </span>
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
                if (file && !uploading.current) {
                  scanAbort.current?.abort();
                  uploading.current = true;
                  pick({});
                  watch("");
                  setCheck(null);
                  show(URL.createObjectURL(file));
                  upload.mutate(file);
                }
              }}
            />
          </label>
          {upload.isPending && "Uploading…"}
        </>
      ) : (
        <div className="grid max-h-72 grid-cols-3 gap-2 overflow-auto p-1">
          {tab === "My garments" &&
            garments.data &&
            !garments.data.some(
              (g) => scanCheck(g).status === "ready" && (spec.name !== "dress_tryon" || dresses.includes(g.category)),
            ) && <p className="col-span-3">Upload a garment to get started.</p>}
          {tab === "My images" && images.data && !images.data.some((s) => s.outputs.some((o) => o.image_url)) && (
            <p className="col-span-3">Your generated images will appear here.</p>
          )}
          {tab === "My garments"
            ? garments.data
                ?.filter((g) => scanCheck(g).status === "ready" && (spec.name !== "dress_tryon" || dresses.includes(g.category)))
                .map((g) => (
                  <button
                    type="button"
                    className="rounded-xl aria-pressed:ring-2"
                    aria-pressed={input.garment_id === g.id}
                    key={g.id}
                    onClick={() => { scanAbort.current?.abort(); pick({}); setCheck(null); watch(g.id); setScanVersion((v) => v + 1); }}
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
      {pending && <p role="status">{check?.status === "rejected" ? rejectionMessage(check)
        : selected ? "Garment verified" : check?.state ? SCAN_LABEL[check.state] : "Identifying object"}</p>}
      {check?.state === "FAILED" && <button type="button" disabled={retry.isPending}
        onClick={() => retry.mutate()} className="text-sm underline">Try again</button>}
      {check?.warnings.join(", ")}
      {input.source_output_id && <p>Previous result selected</p>}
      <ErrorNote error={upload.error || retry.error || images.error || garments.error} />
    </div>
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
    <div className="card-glow shrink-0 rounded-[20px] border border-sp-border p-4 lg:max-h-[180px]">
      <h2 className="text-base font-semibold">Recent jobs</h2>
      <div className="mt-2 flex max-h-[110px] gap-3 overflow-auto text-[13px] text-sp-secondary" data-lenis-prevent>
        {history.data?.pages
          .flatMap((p) => p.items)
          .map((s) => (
            // A <div> with the select button on top: ProtectedImage can render its own retry button, and a button
            // inside a button is invalid HTML
            <div key={s.id} className="relative w-16 shrink-0 text-left text-xs">
              <button type="button" aria-label={`Open job from ${new Date(s.created_at).toLocaleString()}`}
                className="absolute inset-0 z-10" onClick={() => select(s.id)} />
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
            </div>
          ))}
        {!history.data?.pages[0].items.length && "No recent jobs"}
        {history.hasNextPage && <button onClick={() => history.fetchNextPage()}>More</button>}
      </div>
      <ErrorNote error={history.error} />
    </div>
  );
}

function ResultsGrid({ id, refresh }: { id: string; refresh: () => void }) {
  const job = useQuery({
    queryKey: ["shoot", id],
    queryFn: () => api.shoot(id),
    refetchInterval: (q) => (busy(q.state.data) ? 2500 : false),
  });
  const s = job.data;
  useShootEvents(id, busy(s));
  const finish = useMutation({ mutationFn: () => api.finalize(id), onSuccess: refresh });
  if (!s) return <ErrorNote error={job.error} />;
  return (
    <div className="card-glow min-h-[280px] rounded-[20px] border border-sp-border p-5 lg:flex lg:min-h-0 lg:flex-1 lg:flex-col">
      <h2 className="text-base font-semibold" aria-live="polite">
        Preview · {s.status}
      </h2>
      {s.status === "done" && (
        <Link className="underline" href={"/looks/" + s.id}>
          Open the look
        </Link>
      )}
      {s.error && <p role="alert">{s.error}</p>}
      {s.warnings?.length > 0 && <p>Input warnings · {s.warnings.join(", ").replaceAll("_", " ")}</p>}
      <div className="mt-3 grid gap-3 overflow-auto rounded-xl border border-dashed border-sp-border p-3 sm:grid-cols-2 lg:min-h-0 lg:flex-1" data-lenis-prevent>
        {s.source_url && (
          <div>
            <Img src={s.source_url} alt="Before" fit="contain" ratio="2/3" />
            <p>Before</p>
          </div>
        )}
        {s.outputs.map((output) => (
          <OutputCard key={output.id} shoot={s} output={output} onChange={refresh} />
        ))}
      </div>
      {!s.finalized && !busy(s) && (
        <button className={btnPrimary} disabled={finish.isPending} onClick={() => finish.mutate()}>
          Finalize and release unused credits
        </button>
      )}
      <ErrorNote error={finish.error} />
    </div>
  );
}

function Workspace({ spec }: { spec: ToolSpec }) {
  const query = useSearchParams();
  const qc = useQueryClient();
  const name = spec.name;
  const [input, select] = useState<Input>(
    query.get("source") && !spec.needs_garment ? { source_output_id: query.get("source")! } : {},
  );
  const [values, update] = useState<Values>({ ...defaults, mode: name === "model_changer" ? "look" : "preset" });
  const [count, setCount] = useState(1);
  const [id, display] = useState(query.get("shoot") ?? "");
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
    mutationFn: (body: Job) => api.runTool(name, body, key),
    onSuccess: (s) => {
      display(s.id);
      renew(newIdempotencyKey());
      refresh();
      if (matchMedia("(max-width: 1023px)").matches)
        document.getElementById("results")?.scrollIntoView({ block: "start" });
    },
  });
  const disabled = !params || !Object.keys(input).length || (credits.data?.balance ?? -1) < price * count;
  return (
    <>
      <form
        className="card-glow tool-form flex min-w-0 flex-col rounded-[20px] border border-sp-border text-sm lg:min-h-0 lg:overflow-hidden"
        onSubmit={(e) => {
          e.preventDefault();
          if (params && !disabled && !run.isPending) run.mutate({ ...input, num_images: count, params });
        }}
      >
        <div className="tool-body p-5 lg:min-h-0 lg:flex-1 lg:overflow-y-auto" data-lenis-prevent>
        <h1 className="text-xl font-semibold">{spec.label}</h1>
        <InputPicker spec={spec} input={input} pick={pick} />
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
            <select
              value={count}
              onChange={(e) => {
                setCount(+e.target.value);
                renew(newIdempotencyKey());
              }}
            >
              {Array.from({ length: spec.max_images }, (_, i) => (
                <option key={i}>{i + 1}</option>
              ))}
            </select>
          </label>
        )}
        <ErrorNote error={run.error || credits.error || presets.error} />
        </div>
        <div className="sticky bottom-0 z-20 space-y-2 rounded-b-[20px] border-t border-sp-border bg-sp-card px-5 pb-[max(1rem,env(safe-area-inset-bottom))] pt-3">
        <CreditsSummary count={count} price={price} balance={credits.data?.balance} />
        <RunButton disabled={disabled} pending={run.isPending} />
        </div>
      </form>
      <section id="results" className="flex min-w-0 scroll-mt-20 flex-col gap-5 lg:min-h-0">
        {id ? (
          <ResultsGrid key={id} id={id} refresh={refresh} />
        ) : (
          <div className="card-glow flex min-h-[280px] flex-col rounded-[20px] border border-sp-border p-5 lg:min-h-0 lg:flex-1">
            <h2 className="text-base font-semibold">Preview</h2>
            <div className="mt-3 flex min-h-[180px] flex-1 flex-col items-center justify-center gap-3 rounded-xl border border-dashed border-sp-border p-5 text-center text-[13px] text-sp-secondary">
              <ImageIcon size={24} aria-hidden />
              <p>Run {spec.label} to compare the result with your original.</p>
            </div>
          </div>
        )}
        <ToolHistory name={name} select={display} />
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
    <StudioShell fit sidebar={false} breadcrumb={[{ label: "Home", href: "/" }, { label: "Model shoot" }]}>
      <div className="grid gap-5 p-4 md:grid-cols-[230px_minmax(0,1fr)_minmax(0,0.62fr)] md:px-8 lg:min-h-0 lg:flex-1 lg:grid-cols-[230px_minmax(0,1.4fr)_minmax(300px,1fr)] lg:pb-5">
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
