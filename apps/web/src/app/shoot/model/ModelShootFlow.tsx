"use client";

import { useQuery } from "@tanstack/react-query";
import Image from "next/image";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { Loader2, RotateCcw } from "lucide-react";
import {
  ACCEPTED_TYPES, CATEGORY_REQUIRED, MAX_UPLOAD_MB, placeUploadPhotos, removeUploadPhoto, swapUploadPhotos,
  type UploadPhotos,
} from "@/config/studio";
import { LIBRARY_PHOTOS, PHOTO_COUNTS } from "@/config/shoot-flow";
import { api, newIdempotencyKey, type Apparel } from "@/lib/api";
import {
  confirmApparelDetails, createModelShoot, getCredits, getModelIdentities, getShoot, getStyleReferences, recheckApparel,
  revokeModels, revokeStyleReferences, uploadApparel, waitForApparel,
} from "@/lib/studio-api";
import { filterReferences, offeredFilters, usable, type ModelCollection, type ReferenceFilter } from "@/lib/model-shoot";
import { btnPrimary } from "@/components/studio/StudioShell";
import { useSession } from "@/lib/use-session";
import type { ApparelCategory, ApparelCheck } from "@/lib/types";
import { extractedDetails } from "@/lib/garment-scan";
import {
  BottomBar, CheckSkeleton, DetailsStep, EMPTY_DETAILS, Heading, Problem, ResultStep, Section, Segmented, SessionGate,
  ShootModeSwitch, Tile, TopBar, UploadStep, cx, ghostBtn, useObjectUrl, type Details,
} from "../ShootFlow";

const STEPS = ["Garment", "Model", "Photo", "Generate"] as const;
const COLLECTIONS: { id: ModelCollection; label: string }[] = [{ id: "female", label: "Female" }, { id: "male", label: "Male" }];
type Garment = { id: string; name: string };
type Chosen = { id: string; name: string };

const priceOf = (styleId: string) => LIBRARY_PHOTOS.find((p) => p.styleId === styleId) ?? { credits: 1, preset: "studio-grey", label: null };

export function ModelShootFlow() {
  const sessionStatus = useSession();
  const signedIn = sessionStatus === "authenticated";
  const [step, setStep] = useState(0);

  // garment: a new upload or one that is already there; both are read and can be confirmed before continuing
  const [category, setCategory] = useState<ApparelCategory | null>(null);
  const [photos, setPhotos] = useState<UploadPhotos<File>>({ front: null, back: null });
  const frontUrl = useObjectUrl(photos.front);
  const backUrl = useObjectUrl(photos.back);
  const [reading, setReading] = useState(false); // the garment screen shows the garment instead of the upload
  const [savedPreview, setSavedPreview] = useState<string | null>(null);
  const [garment, setGarment] = useState<Garment | null>(null);
  const [check, setCheck] = useState<ApparelCheck | null>(null);
  const [details, setDetails] = useState<Details>(EMPTY_DETAILS);
  const [confirmed, setConfirmed] = useState(false);
  const [saving, setSaving] = useState(false);
  const [garmentError, setGarmentError] = useState<string | null>(null);
  const run = useRef(0);
  const scanAbort = useRef<AbortController | null>(null);
  const busy = useRef(false);
  useEffect(() => () => { run.current++; scanAbort.current?.abort(); }, []);
  const preview = savedPreview ?? frontUrl;

  const [collection, setCollection] = useState<ModelCollection>("female");
  const [model, setModel] = useState<Chosen | null>(null);
  const [filter, setFilter] = useState<ReferenceFilter | "all">("all");
  const [styleId, setStyleId] = useState<string | null>(null);
  const [count, setCount] = useState<number>(1);

  const [shootId, setShootId] = useState<string | null>(null);
  const [starting, setStarting] = useState(false);
  const [startError, setStartError] = useState<string | null>(null);
  const key = useRef<string | null>(null); // one per set of choices, so a second click is the same shoot

  const credits = useQuery({ queryKey: ["studio-credits"], queryFn: getCredits, enabled: signedIn, refetchInterval: 20_000 });
  const saved = useQuery({ queryKey: ["apparels"], queryFn: api.Apparels, enabled: signedIn && step === 0 && !reading });
  const models = useQuery({
    queryKey: ["model-identities", collection], queryFn: () => getModelIdentities(collection), enabled: signedIn, staleTime: 0, gcTime: 0,
  });
  useEffect(() => () => revokeModels(models.data), [models.data]);
  const refs = useQuery({ queryKey: ["model-shoot-references"], queryFn: getStyleReferences, enabled: signedIn && step >= 2, staleTime: 0, gcTime: 0 });
  useEffect(() => () => revokeStyleReferences(refs.data), [refs.data]);
  const fits = useQuery({
    queryKey: ["model-references", model?.id, garment?.id],
    queryFn: () => api.modelReferences(model!.id, garment!.id),
    enabled: signedIn && !!model && !!garment && check?.status === "ready",
  });
  const rows = usable(fits.data);
  const filters = offeredFilters(rows);
  const activeFilter = filters.some((f) => f.id === filter) ? filter : "all";
  const reference = rows.find((r) => r.style_id === styleId) ?? null; // a photo that no longer fits is no longer chosen
  const picture = (id: string) => refs.data?.find((r) => r.styleId === id)?.previewUrl || null;
  const label = (id: string, name: string) => priceOf(id).label ?? name;
  const [modelPhoto, setModelPhoto] = useState<{ id: string; url: string } | null>(null);
  useEffect(() => { // its own copy: the grid's pictures are released when the collection changes
    if (!model) return;
    let url = "";
    let live = true;
    void api.styleReferencePreview(`/v1/model-identities/${model.id}/thumbnail`).then(URL.createObjectURL).then((u) => {
      url = u;
      if (live) setModelPhoto({ id: model.id, url: u }); else URL.revokeObjectURL(u);
    }).catch(() => undefined);
    return () => { live = false; if (url) URL.revokeObjectURL(url); };
  }, [model]);

  const cost = (styleId ? priceOf(styleId).credits : 1) * count;
  const lowCredits = credits.data !== undefined && credits.data < cost;
  const ready = check?.status === "ready";
  const complete = ready && !!garment && !!model && !!reference;
  const working = starting || !!shootId || !!startError;

  const shoot = useQuery({
    queryKey: ["studio-shoot", shootId], queryFn: () => getShoot(shootId!), enabled: !!shootId,
    refetchInterval: (q) => (q.state.data && ["done", "failed"].includes(q.state.data.status) ? false : 1500),
  });

  useEffect(() => { window.scrollTo({ top: 0, behavior: "smooth" }); }, [step, reading]);
  useEffect(() => { key.current = null; }, [garment, model, styleId, count]);

  function place(side: "front" | "back", files: File[]) {
    setGarmentError(null);
    if (!category) return setGarmentError(CATEGORY_REQUIRED);
    const chosen = files.slice(0, 2);
    if (chosen.some((f) => !ACCEPTED_TYPES.includes(f.type))) return setGarmentError("Use a JPG, PNG or WebP photo.");
    if (chosen.some((f) => f.size > MAX_UPLOAD_MB * 1024 * 1024)) return setGarmentError(`Photos must be under ${MAX_UPLOAD_MB} MB.`);
    setPhotos(placeUploadPhotos(photos, side, chosen));
  }

  /** Shows the garment screen and waits until `work` has a checked garment. A newer choice wins. */
  async function read(work: (signal: AbortSignal, progress: (c: ApparelCheck) => void) => Promise<{ garment: Garment; check: ApparelCheck; saved?: Apparel }>) {
    if (busy.current) return;
    busy.current = true;
    const mine = ++run.current;
    scanAbort.current?.abort();
    const controller = new AbortController();
    scanAbort.current = controller;
    setGarmentError(null); setGarment(null); setCheck(null); setDetails(EMPTY_DETAILS); setConfirmed(false); setReading(true);
    try {
      const got = await work(controller.signal, (progress) => { if (mine === run.current) setCheck(progress); });
      if (mine !== run.current) return;
      setGarment(got.garment);
      setCheck(got.check);
      if (got.check.status === "ready") {
        const c = got.saved?.Apparel_json.confirmed;
        setDetails(c ? { colours: (c.colour_names ?? []).join(", "), material: c.material ?? "",
          pattern: c.pattern ?? "", mustKeep: c.must_keep ?? [], notes: c.notes ?? "" } : extractedDetails(got.check.analysis));
        setConfirmed(!!c);
      }
    } catch (e) {
      if (mine !== run.current) return;
      setGarmentError(e instanceof Error ? e.message : "Upload failed. Try again.");
      setReading(false);
    } finally {
      if (mine === run.current) busy.current = false;
    }
  }
  const uploadNew = () => {
    setSavedPreview(null);
    void read(async (signal, progress) => {
      const a = await uploadApparel(photos.front!, category, "live", photos.back);
      return { garment: { id: a.id, name: a.name }, check: await waitForApparel(a.id, signal, progress) };
    });
  };
  const useSaved = (a: Apparel) => {
    setSavedPreview(a.image_url);
    void read(async (signal, progress) => ({ garment: { id: a.id, name: a.name },
      check: await waitForApparel(a.id, signal, progress), saved: a }));
  };
  const anotherGarment = () => { run.current++; scanAbort.current?.abort(); busy.current = false;
    setReading(false); setGarment(null); setCheck(null); setSavedPreview(null); };

  async function saveDetails() {
    if (!garment) return;
    setGarmentError(null);
    setSaving(true);
    try {
      await confirmApparelDetails(garment.id, {
        colour_names: details.colours.split(",").map((c) => c.trim()).filter(Boolean),
        material: details.material.trim() || undefined, pattern: details.pattern || undefined,
        must_keep: details.mustKeep, notes: details.notes.trim() || undefined,
      });
      setConfirmed(true);
      setStep(1);
    } catch (e) {
      setGarmentError(e instanceof Error ? e.message : "Could not save the details. Try again.");
    } finally {
      setSaving(false);
    }
  }

  async function generate() {
    if (!complete || starting) return;
    key.current ??= newIdempotencyKey();
    setStartError(null); setShootId(null); setStarting(true);
    try {
      setShootId(await createModelShoot({
        apparelId: garment.id, modelId: model.id, styleId: reference.style_id, presetSlug: priceOf(reference.style_id).preset, shots: count,
      }, key.current));
    } catch (e) {
      setStartError(e instanceof Error ? e.message : "Could not start the shoot.");
    } finally {
      setStarting(false);
    }
  }
  const again = () => { key.current = null; void generate(); };
  const review = () => { setShootId(null); setStartError(null); key.current = null; };
  const go = (to: number) => { review(); setStep(to); };

  if (!signedIn) return <SessionGate status={sessionStatus} />;
  const summary = [model?.name, reference && label(reference.style_id, reference.name)].filter(Boolean).join(" · ");

  return (
    <div className="flex min-h-[100dvh] flex-col bg-white font-jakarta text-[#0A0A0A]">
      <TopBar step={step} steps={STEPS} demo={false} credits={credits.data}
        onBack={step > 0 ? () => go(step - 1) : reading ? anotherGarment : undefined} />

      <main className="mx-auto w-full max-w-[1120px] flex-1 px-5 pb-40 pt-8 md:px-8 md:pt-12">
        {step === 0 && !reading && (
          <div className="space-y-6">
            <ShootModeSwitch current="model" />
            <UploadStep category={category} setCategory={setCategory} photos={photos} frontUrl={frontUrl} backUrl={backUrl}
              onPlace={place} onRemove={(side) => setPhotos(removeUploadPhoto(photos, side))}
              onSwap={() => setPhotos(swapUploadPhotos(photos))} onContinue={uploadNew} error={garmentError} />
            <SavedGarments items={(saved.data ?? []).filter((a) => a.status === "VERIFIED" && a.Apparel_json.analysis?.can_proceed)} onPick={useSaved} />
          </div>
        )}
        {step === 0 && reading && (ready ? (
          <DetailsStep detected={check.analysis?.object_detected} preview={preview} warnings={check.warnings} details={details} setDetails={setDetails} confirmed={confirmed} error={garmentError} />
        ) : (
          <CheckSkeleton preview={preview} check={check} onUploadAnother={anotherGarment}
            onRecheck={() => { if (garment) void read(async (signal, progress) => ({ garment, check: await recheckApparel(garment.id, signal, progress) })); }} />
        ))}

        {step === 1 && (
          <>
            <Heading title="Choose the model" text="This person's face, hair and skin appear in your photo." />
            <Section title="Models" action={<Segmented label="Collection" options={COLLECTIONS} value={collection} onChange={setCollection} />}>
              {models.isPending && <p role="status" className="text-sm">Loading models…</p>}
              {models.isError && <Problem text="Could not load the models." action={<button type="button" onClick={() => models.refetch()} className={ghostBtn}>Try again</button>} />}
              {models.data?.length === 0 && <p className="text-[15px] text-[#6B6B6B]">No {collection} models are available yet.</p>}
              <div className="grid grid-cols-2 gap-x-3 gap-y-5 sm:grid-cols-3 md:gap-x-4 lg:grid-cols-5">
                {models.data?.map((m) => (
                  <Tile key={m.id} image={m.photo || null} position="center" label={m.name} selected={model?.id === m.id}
                    onClick={() => setModel({ id: m.id, name: m.name })} />
                ))}
              </div>
            </Section>
          </>
        )}

        {step === 2 && (
          <>
            <Heading title="Choose the photo" text="The pose, camera, background and light come from this photo. Its person is replaced by your model." />
            {fits.isError && <Problem text="Could not check which photos fit." action={<button type="button" onClick={() => fits.refetch()} className={ghostBtn}>Try again</button>} />}
            {fits.isPending && <p role="status" className="text-sm">Finding photos that fit…</p>}
            {fits.data && rows.length === 0 && (
              <Problem text="No photo fits this garment and model yet." action={<button type="button" onClick={() => go(1)} className={ghostBtn}>Change model</button>} />
            )}
            {rows.length > 0 && (
              <>
                {/* one row that scrolls sideways on a phone */}
                <div className="-mx-5 overflow-x-auto px-5 md:mx-0 md:px-0 [&>div]:flex-nowrap [&_button]:shrink-0">
                  <Segmented label="Photo type" options={filters} value={activeFilter} onChange={setFilter} />
                </div>
                <div className="mt-6 grid grid-cols-2 gap-x-3 gap-y-5 sm:grid-cols-3 md:gap-x-4 lg:grid-cols-5" aria-busy={refs.isPending}>
                  {filterReferences(rows, activeFilter).map((r) => {
                    const n = priceOf(r.style_id).credits;
                    return (
                      <Tile key={r.style_id} image={picture(r.style_id)} position="center" label={label(r.style_id, r.name)}
                        sub={`${n} credit${n > 1 ? "s" : ""} / photo`} selected={styleId === r.style_id} onClick={() => setStyleId(r.style_id)} />
                    );
                  })}
                </div>
              </>
            )}
          </>
        )}

        {step === 3 && !working && (
          <>
            <Heading title="Ready to generate" text="Check your choices. You can change any of them." />
            <div className="grid grid-cols-3 gap-3 md:max-w-[760px] md:gap-5">
              <Choice title="Garment" name={garment?.name ?? "—"} image={preview} contain onChange={() => go(0)} />
              <Choice title="Model" name={model?.name ?? "—"} image={modelPhoto && modelPhoto.id === model?.id ? modelPhoto.url : null} onChange={() => go(1)} />
              <Choice title="Photo" name={reference ? label(reference.style_id, reference.name) : "Choose again"}
                image={reference ? picture(reference.style_id) : null} onChange={() => go(2)} />
            </div>
            <Section title="How many photos?">
              <Segmented label="Number of photos" options={PHOTO_COUNTS.map((n) => ({ id: n as number, label: String(n) }))} value={count} onChange={setCount} />
            </Section>
          </>
        )}
        {step === 3 && working && (
          <ResultStep starting={starting} startError={startError} shoot={shoot.data} shootError={shoot.error} count={count} summary={summary} onRetry={again} />
        )}
      </main>

      {(step > 0 || (reading && ready)) && (
        <BottomBar>
          <div className="min-w-0 flex-1">
            <p className="truncate text-[14px] font-semibold">{garment?.name ?? "Your garment"}</p>
            <p className="truncate text-[12.5px] text-[#8A8A86]">
              {step === 3 && lowCredits && !working ? (
                <>Needs {cost} credits, you have {credits.data}. <Link href="/credits" className="font-semibold text-[var(--accent)] underline-offset-2 hover:underline">Get credits</Link></>
              ) : step === 0 && !confirmed ? "Confirming details gives more accurate results" : summary || "Make your choices to continue"}
            </p>
          </div>
          {step === 0 && (
            <>
              <button type="button" onClick={anotherGarment} className={cx(ghostBtn, "hidden sm:inline-flex")}>Change garment</button>
              <button type="button" disabled={saving} onClick={() => setStep(1)} className={ghostBtn}>Skip</button>
              <button type="button" disabled={saving} onClick={saveDetails} className={btnPrimary}>
                {saving && <Loader2 size={16} className="animate-spin" aria-hidden />} Confirm
              </button>
            </>
          )}
          {step === 1 && <button type="button" disabled={!model} onClick={() => setStep(2)} className={btnPrimary}>Continue</button>}
          {step === 2 && <button type="button" disabled={!reference} onClick={() => setStep(3)} className={btnPrimary}>Continue</button>}
          {step === 3 && !working && (
            <button type="button" disabled={!complete || lowCredits} onClick={generate} className={btnPrimary}>
              Generate · {cost} credit{cost > 1 ? "s" : ""}
            </button>
          )}
          {step === 3 && working && (
            <button type="button" disabled={starting} onClick={review} className={btnPrimary}><RotateCcw size={16} aria-hidden /> Change choices</button>
          )}
        </BottomBar>
      )}
    </div>
  );
}

function SavedGarments({ items, onPick }: { items: Apparel[]; onPick: (a: Apparel) => void }) {
  const [all, setAll] = useState(false);
  if (items.length === 0) return null;
  return (
    <Section title="Or use a garment you uploaded" action={items.length > 6 && !all
      ? <button type="button" onClick={() => setAll(true)} className="text-[13px] font-semibold underline underline-offset-4">Show all {items.length}</button> : undefined}>
      <ul className="grid grid-cols-3 gap-3 sm:grid-cols-4 lg:grid-cols-6">
        {(all ? items : items.slice(0, 6)).map((a) => (
          <li key={a.id}>
            <button type="button" onClick={() => onPick(a)} className="group block w-full text-left">
              <span className="relative block aspect-[4/5] overflow-hidden rounded-[16px] bg-[#F3F3F1]">
                {a.image_url && <Image src={a.image_url} alt="" fill sizes="180px" className="object-contain p-2" />}
              </span>
              <span className="mt-1.5 block truncate text-[13px] font-medium">{a.name}</span>
            </button>
          </li>
        ))}
      </ul>
    </Section>
  );
}

function Choice({ title, name, image, contain, onChange }: {
  title: string; name: string; image: string | null; contain?: boolean; onChange: () => void;
}) {
  return (
    <div className="min-w-0">
      <div className="relative aspect-[4/5] overflow-hidden rounded-[18px] bg-[#F3F3F1]">
        {image && <Image src={image} alt="" fill unoptimized={image.startsWith("blob:")} sizes="240px" className={contain ? "object-contain p-2" : "object-cover"} />}
      </div>
      <p className="mt-2 text-[12px] text-[#8A8A86]">{title}</p>
      <p className="truncate text-[14px] font-semibold">{name}</p>
      <button type="button" onClick={onChange} aria-label={`Change ${title.toLowerCase()}`} className="mt-0.5 min-h-[32px] text-[13px] font-semibold text-[#6B6B6B] underline underline-offset-4 hover:text-[#0A0A0A]">Change</button>
    </div>
  );
}
