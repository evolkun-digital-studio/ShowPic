"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import Image from "next/image";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useEffect, useMemo, useRef, useState } from "react";
import { ArrowLeft, ArrowLeftRight, ArrowRight, Check, Loader2, Plus, RotateCcw, X } from "lucide-react";
import {
  ACCEPTED_TYPES, canContinueUpload, CATEGORIES, CATEGORY_REQUIRED, MAX_UPLOAD_MB, placeUploadPhotos,
  removeUploadPhoto, swapUploadPhotos, type UploadPhotos,
} from "@/config/studio";
import { LIBRARY_PHOTOS, PHOTO_COUNTS, SCENE_GROUPS, UPLOAD_EXAMPLES, type SceneGroup, type LibraryPhoto } from "@/config/shoot-flow";
import {
  confirmApparelDetails, createShoot, getCredits, getReferenceCompatibility, getShoot, getStyleReferences,
  recheckApparel, revokeStyleReferences, uploadApparel, waitForApparel, type StyleReference,
} from "@/lib/studio-api";
import { btnPrimary } from "@/components/studio/StudioShell";
import { selectableStyles } from "@/lib/locked-shoot";
import { modeFromSearch, type StudioMode } from "@/lib/studio-mode";
import { loginHref, useSession } from "@/lib/use-session";
import type { ApparelCategory, ApparelCheck, UploadedApparel } from "@/lib/types";
import { extractedDetails, parseColourNames, rejectionMessage, SCAN_LABEL } from "@/lib/garment-scan";
import { api } from "@/lib/api";
import { canAddBottom } from "@/lib/outfit";
import { BottomPicker, BottomStatus, useBottom } from "./BottomPiece";

export const cx = (...c: (string | false | null | undefined)[]) => c.filter(Boolean).join(" ");
// Upload -> the garment is checked and analysed (Details) -> choose a compatible library photo -> generate, check
// and review. The library photo is the model, pose, background, camera and light: there is nothing else to pick.
const STEPS = ["Upload", "Details", "Photo", "Results"] as const;
type Step = 0 | 1 | 2 | 3;
const RESULT_STEP: Step = 3;

/** Plain-language text for the garment input checks (issues reject the photo, warnings only lower accuracy). */
const ISSUE_TEXT: Record<string, string> = {
  too_small: "Image is too small to preserve product details. Upload a larger photo.",
  very_blurry: "Image is too blurry to read details.",
  low_resolution: "Image is smaller than 768 px; fine details like logos may be less accurate.",
  blurry: "Image looks blurry. Retake with the Apparel in focus.",
  too_dark: "Image is too dark.",
  too_bright: "Image is overexposed.",
  clipped_exposure: "Large areas are pure black or white; details may be lost.",
  moderation: "This image was blocked by content moderation.",
  unreadable_image: "This file could not be read as an image.",
  background_interference: "The background may make fine details harder to preserve.",
  cropped: "Part of the product is cropped. A full view gives better results.",
  occluded: "Part of the product is covered.",
  compression_artifacts: "Image compression may hide fine details.",
  analysis_unavailable: "The garment check is unavailable right now (not a problem with your photo). Try again in a few minutes.",
};
const issueText = (code: string) => ISSUE_TEXT[code] ?? code.replaceAll("_", " ");

const PATTERNS = ["solid", "stripes", "check", "print", "logo", "other"] as const;
export type Details = { colours: string; material: string; pattern: string; mustKeep: string[]; notes: string };
export const EMPTY_DETAILS: Details = { colours: "", material: "", pattern: "", mustKeep: [], notes: "" };

/* ------------------------------------------------------------------ building blocks */

/** Photo choice: image fills a soft tile, the label sits under it. Selected = black ring + accent check. */
export function Tile({
  image, label, selected, onClick, ratio = "4/5", swatch, sub, position = "center 25%", className, icon, disabled,
}: {
  image: string | null; label: string; selected: boolean; onClick: () => void; ratio?: string;
  swatch?: string; sub?: string; position?: string; className?: string; icon?: React.ReactNode; disabled?: boolean;
}) {
  return (
    <button
      type="button"
      aria-pressed={selected}
      disabled={disabled}
      onClick={onClick}
      className={cx("group flex flex-col gap-2 text-left disabled:cursor-not-allowed", disabled && "opacity-45", className)}
    >
      <span
        className={cx(
          "relative block w-full overflow-hidden rounded-[18px] bg-[#F3F3F1] transition-[box-shadow,transform] duration-200",
          selected ? "shadow-[0_0_0_2px_var(--bg-page),0_0_0_4px_#0A0A0A]" : "group-hover:-translate-y-0.5",
        )}
        style={{ aspectRatio: ratio }}
      >
        {image ? (
          <Image
            src={image}
            alt=""
            fill
            unoptimized={image.startsWith("blob:")}  /* an object URL cannot go through the Next optimizer */
            sizes="(max-width: 768px) 45vw, 240px"
            className="object-cover transition-transform duration-500 group-hover:scale-[1.03]"
            style={{ objectPosition: position }}
          />
        ) : (
          <span className="absolute inset-0 flex items-center justify-center text-[#8A8A86]" style={{ background: swatch ?? "#F3F3F1" }}>
            {icon}
          </span>
        )}
        {swatch && (
          <span
            aria-hidden
            className="absolute bottom-2.5 left-2.5 h-5 w-5 rounded-full shadow-[0_0_0_2px_#FFFFFF]"
            style={{ background: swatch }}
          />
        )}
        {selected && (
          <span aria-hidden className="absolute right-2.5 top-2.5 flex h-6 w-6 items-center justify-center rounded-full bg-[var(--accent)] text-white">
            <Check size={14} strokeWidth={3} />
          </span>
        )}
      </span>
      <span className="px-0.5">
        <span className={cx("block text-[14px] leading-tight", selected ? "font-semibold text-[#0A0A0A]" : "font-medium text-[#3A3A3A]")}>{label}</span>
        {sub && <span className="mt-0.5 block text-[12px] text-[#8A8A86]">{sub}</span>}
      </span>
    </button>
  );
}

export function Segmented<T extends string | number>({ options, value, onChange, label }: {
  options: { id: T; label: string }[]; value: T | null; onChange: (v: T) => void; label: string;
}) {
  return (
    <div role="group" aria-label={label} className="inline-flex flex-wrap gap-1 rounded-full bg-[#F3F3F1] p-1">
      {options.map((o) => (
        <button
          key={String(o.id)}
          type="button"
          aria-pressed={o.id === value}
          onClick={() => onChange(o.id)}
          className={cx(
            "min-h-[36px] rounded-full px-4 text-[13px] font-medium transition-colors",
            o.id === value ? "bg-[#0A0A0A] text-white" : "text-[#4A4A4A] hover:text-[#0A0A0A]",
          )}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}

export function Section({ title, hint, children, action }: { title: string; hint?: string; children: React.ReactNode; action?: React.ReactNode }) {
  return (
    <section className="mt-10 first:mt-0">
      <div className="mb-4 flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 className="text-[17px] font-semibold tracking-[-0.01em] text-[#0A0A0A]">{title}</h2>
          {hint && <p className="mt-0.5 text-[13px] text-[#8A8A86]">{hint}</p>}
        </div>
        {action}
      </div>
      {children}
    </section>
  );
}

export function Heading({ title, text }: { title: string; text: string }) {
  return (
    <header className="mb-8 md:mb-10">
      <h1 className="text-[28px] font-semibold leading-[1.1] tracking-[-0.03em] text-[#0A0A0A] md:text-[40px]">{title}</h1>
      <p className="mt-2 max-w-xl text-[15px] text-[#6B6B6B]">{text}</p>
    </header>
  );
}

export function Problem({ text, action }: { text: string; action?: React.ReactNode }) {
  return (
    <div role="alert" className="flex flex-wrap items-center gap-3 rounded-2xl bg-[#FDF0EC] px-4 py-3 text-[14px] text-[#8A2A14]">
      <span className="flex-1">{text}</span>
      {action}
    </div>
  );
}

export const ghostBtn =
  "inline-flex min-h-[48px] items-center justify-center gap-2 rounded-full px-5 text-[14px] font-semibold text-[#0A0A0A] transition-colors hover:bg-[#F3F3F1] disabled:opacity-40";

/** The two kinds of shoot: the library photo as it is, or a chosen model placed in it (ModelShootFlow). */
export function ShootModeSwitch({ current }: { current: "photo" | "model" }) {
  const options = [
    { id: "photo", href: "/shoot", label: "Use the photo's model" },
    { id: "model", href: "/shoot/model", label: "Choose a model" },
  ] as const;
  return (
    <nav aria-label="Kind of shoot" className="inline-flex flex-wrap gap-1 rounded-full bg-[#F3F3F1] p-1">
      {options.map((o) => (
        <Link key={o.id} href={o.href} aria-current={o.id === current ? "page" : undefined}
          className={cx("inline-flex min-h-[36px] items-center rounded-full px-4 text-[13px] font-medium transition-colors",
            o.id === current ? "bg-[#0A0A0A] text-white" : "text-[#4A4A4A] hover:text-[#0A0A0A]")}>
          {o.label}
        </Link>
      ))}
    </nav>
  );
}

/* ------------------------------------------------------------------ the flow */

export function ShootFlow() {
  const params = useSearchParams();
  // Demo is an explicit choice (?demo=1). Otherwise this is the real flow and needs a valid session: a missing or
  // expired token shows the sign-in / session-expired screen below, never sample results.
  const mode: StudioMode = modeFromSearch(params);
  const demo = mode === "demo";
  const sessionStatus = useSession(); // any 401 anywhere (e.g. the credits poll) flips this to "expired"
  const signedIn = sessionStatus === "authenticated";

  const [step, setStep] = useState<Step>(params.get("shoot") ? RESULT_STEP : 0);

  // 1 · upload
  // No default: the user must say what the garment is (a wrong type is dressed as that type)
  const [category, setCategory] = useState<ApparelCategory | null>(null);
  // Chosen photos, uploaded only on Continue (a back photo may follow the front)
  const [photos, setPhotos] = useState<UploadPhotos<File>>({ front: null, back: null });
  const frontUrl = useObjectUrl(photos.front);
  const backUrl = useObjectUrl(photos.back);
  const [preview, setPreview] = useState<string | null>(null);
  const [apparel, setApparel] = useState<UploadedApparel | null>(null);
  const [check, setCheck] = useState<ApparelCheck | null>(null);
  const [uploadError, setUploadError] = useState<string | null>(null);
  const uploadRun = useRef(0);
  const scanAbort = useRef<AbortController | null>(null);
  const uploading = useRef(false);
  useEffect(() => () => { uploadRun.current++; scanAbort.current?.abort(); }, []);
  // optional bottom worn with a top, hoodie, sweatshirt or jacket (./BottomPiece.tsx): both garments change
  const bottom = useBottom(mode);
  const bottomFileUrl = useObjectUrl(bottom.file);
  const withBottom = canAddBottom(category);

  // 2 · details (optional: confirmed colours, pattern, material, must-keep items and notes)
  const [details, setDetails] = useState<Details>(EMPTY_DETAILS);
  const [confirmed, setConfirmed] = useState(false);
  const [savingDetails, setSavingDetails] = useState(false);
  const [detailsError, setDetailsError] = useState<string | null>(null);

  // 3 · library photo (the model, pose, background, camera and light all come from it)
  const [group, setGroup] = useState<SceneGroup | "all">("all");
  const [photoId, setPhotoId] = useState<string | null>(null);
  const [count, setCount] = useState<number>(2);

  // 4 · results
  const [shootId, setShootId] = useState<string | null>(params.get("shoot"));
  const [starting, setStarting] = useState(false);
  const [startError, setStartError] = useState<string | null>(null);



  // The reference photographs behind the tiles. Object URLs, so they are fetched once and revoked on unmount.
  const refs = useQuery({
    queryKey: ["style-references"],
    queryFn: getStyleReferences,
    enabled: signedIn && !demo,
    staleTime: 0,
  });
  useEffect(() => () => revokeStyleReferences(refs.data), [refs.data]);
  const libraryPhotos: LibraryPhoto[] = demo ? LIBRARY_PHOTOS : (refs.data ?? []).map((ref) =>
    LIBRARY_PHOTOS.find((p) => p.styleId === ref.styleId) ?? {
      id: ref.styleId, styleId: ref.styleId, label: ref.name, group: "studio",
      preset: "studio-grey", credits: 1, image: null,
    });
  const photo = libraryPhotos.find((s) => s.id === photoId) ?? null;
  const refFor = (styleId: string): StyleReference | undefined => refs.data?.find((r) => r.styleId === styleId);
  const genderLabel = (g?: string) =>
    g === "woman" ? "Woman" : g === "man" ? "Man" : g === "androgynous" ? "Androgynous" : "";
  const cost = (photo?.credits ?? 1) * count;
  const credits = useQuery({ queryKey: ["studio-credits"], queryFn: getCredits, enabled: signedIn && !demo, refetchInterval: 20_000 });
  const lowCredits = signedIn && !demo && credits.data !== undefined && credits.data < cost;

  // Which library photos this garment can be generated on (refused pairs never cost a credit or a provider call)
  const compat = useQuery({
    queryKey: ["reference-compatibility", apparel?.id, bottom.id, libraryPhotos.map((p) => p.styleId).join(",")],
    queryFn: () => getReferenceCompatibility(apparel!.id, libraryPhotos.map((p) => p.styleId), bottom.id),
    enabled: !!apparel && check?.status === "ready" && bottom.canContinue,
    staleTime: Infinity,
  });
  const selectable = selectableStyles(libraryPhotos.map((p) => p.styleId), compat.data);
  const refusal = (styleId: string) => compat.data?.find((v) => v.style_id === styleId)?.message ?? undefined;

  const shoot = useQuery({
    queryKey: ["studio-shoot", shootId],
    queryFn: () => getShoot(shootId!),
    enabled: !!shootId,
    refetchInterval: (q) => (q.state.data && ["done", "failed"].includes(q.state.data.status) ? false : 1500),
  });

  useEffect(() => {
    window.scrollTo({ top: 0, behavior: "smooth" });
  }, [step]);
  useEffect(() => () => { if (preview) URL.revokeObjectURL(preview); }, [preview]);


  /** Photos picked or dropped on a slot: checked and placed. Nothing is uploaded until Continue. */
  function placePhotos(side: "front" | "back", files: File[]) {
    setUploadError(null);
    if (!category) return setUploadError(CATEGORY_REQUIRED);
    const chosen = files.slice(0, 2);
    for (const file of chosen) {
      if (!ACCEPTED_TYPES.includes(file.type)) return setUploadError("Use a JPG, PNG or WebP photo.");
      if (file.size > MAX_UPLOAD_MB * 1024 * 1024) return setUploadError(`Photos must be under ${MAX_UPLOAD_MB} MB.`);
    }
    setPhotos(placeUploadPhotos(photos, side, chosen));
  }

  async function handleFile(file: File, selectedBackFile: File | null) {
    if (uploading.current) return;
    setUploadError(null);
    if (!category) return setUploadError(CATEGORY_REQUIRED);
    if (!ACCEPTED_TYPES.includes(file.type)) return setUploadError("Use a JPG, PNG or WebP photo.");
    if (file.size > MAX_UPLOAD_MB * 1024 * 1024) return setUploadError(`Photos must be under ${MAX_UPLOAD_MB} MB.`);
    const run = ++uploadRun.current;
    uploading.current = true;
    scanAbort.current?.abort();
    const controller = new AbortController();
    scanAbort.current = controller;
    setPreview(URL.createObjectURL(file));
    setApparel(null);
    setCheck(null);
    setDetails(EMPTY_DETAILS);
    setConfirmed(false);
    setDetailsError(null);
    setStep(1); // the details screen shows as a skeleton while the garment uploads and is read
    try {
      const a = await uploadApparel(file, category, mode, selectedBackFile); // live without a session: StudioAuthError
      if (run !== uploadRun.current) return;
      setApparel(a);
      const c = await waitForApparel(a.id, controller.signal, (progress) => {
        if (run === uploadRun.current) setCheck(progress);
      });
      if (run === uploadRun.current) {
        setCheck(c);
        if (c.status === "ready") setDetails(extractedDetails(c.analysis));
      }
    } catch (e) {
      if (run !== uploadRun.current) return;
      setUploadError(e instanceof Error ? e.message : "Upload failed. Try again.");
      setStep(0);
    } finally {
      if (run === uploadRun.current) uploading.current = false;
    }
  }

  /** "Check again": re-run the checks on the same upload (e.g. the check service was down), no new upload. */
  async function recheck() {
    if (!apparel || uploading.current) return;
    const run = ++uploadRun.current;
    uploading.current = true;
    scanAbort.current?.abort();
    const controller = new AbortController();
    scanAbort.current = controller;
    setCheck(null);
    try {
      const c = await recheckApparel(apparel.id, controller.signal, (progress) => {
        if (run === uploadRun.current) setCheck(progress);
      });
      if (run === uploadRun.current) {
        setCheck(c);
        if (c.status === "ready") setDetails(extractedDetails(c.analysis));
      }
    } catch (e) {
      if (run !== uploadRun.current) return;
      setUploadError(e instanceof Error ? e.message : "Could not check the photo again. Try again.");
      setStep(0);
    } finally {
      if (run === uploadRun.current) uploading.current = false;
    }
  }

  async function saveDetails() {
    if (!apparel) return;
    setDetailsError(null);
    setSavingDetails(true);
    try {
      await confirmApparelDetails(apparel.id, {
        colour_names: parseColourNames(details.colours),
        material: details.material.trim() || undefined,
        pattern: details.pattern || undefined,
        must_keep: details.mustKeep,
        notes: details.notes.trim() || undefined,
      });
      setConfirmed(true);
      setStep(2);
    } catch (e) {
      setDetailsError(e instanceof Error ? e.message : "Could not save the details. Try again.");
    } finally {
      setSavingDetails(false);
    }
  }

  async function generate() {
    if (!apparel || !category || !photo || !selectable.has(photo.styleId) || !bottom.canContinue) return;
    setStartError(null);
    setStarting(true);
    setShootId(null);
    setStep(RESULT_STEP);
    try {
      const { shootId: id } = await createShoot({
        apparelId: apparel.id, apparelUrl: apparel.url, apparelName: apparel.name, category,
        modelName: "Library model", scene: photo.group === "studio" ? "Studio" : "Street", shots: count,
        tool: "try-on", presetSlug: photo.preset, styleId: photo.styleId, sceneLabel: photo.label,
        bottomApparelId: bottom.id,
      }, mode);
      setShootId(id);
    } catch (e) {
      setStartError(e instanceof Error ? e.message : "Could not start the shoot.");
    } finally {
      setStarting(false);
    }
  }

  function restart() {
    uploadRun.current++;
    scanAbort.current?.abort();
    uploading.current = false;
    setPhotos({ front: null, back: null }); setUploadError(null);
    setStep(0); setPreview(null); setApparel(null); setCheck(null); setShootId(null); setStartError(null);
    setDetails(EMPTY_DETAILS); setConfirmed(false); setDetailsError(null);
    setPhotoId(null);
    bottom.reset();
    window.history.replaceState(null, "", demo ? "/shoot?demo=1" : "/shoot");
  }

  const ready = check?.status === "ready";
  const canContinue =
    step === 1 ? ready : step === 2 ? ready && bottom.canContinue && !!photo && selectable.has(photo.styleId) && !lowCredits : false;

  const summary = photo ? `${photo.label} · ${count} photo${count > 1 ? "s" : ""}` : "";

  if (!demo && !signedIn) return <SessionGate status={sessionStatus} />;

  return (
    <div className="flex min-h-[100dvh] flex-col bg-sp-page font-jakarta text-[#0A0A0A]">
      <TopBar
        step={step}
        onBack={step > 0 && step < RESULT_STEP ? () => setStep((step - 1) as Step) : undefined}
        credits={demo ? undefined : credits.data}
        demo={demo}
      />
      {demo && (
        <p role="status" className="bg-[#FFF4E5] px-5 py-2.5 text-center text-[13px] font-semibold text-[#7A4B00]">
          Demo mode: every result is a sample image. Nothing is generated from your photo.{" "}
          <Link href={loginHref("/shoot")} className="underline underline-offset-4">Sign in for real photos</Link>
        </p>
      )}

      <main className="mx-auto w-full max-w-[1120px] flex-1 px-5 pb-40 pt-8 md:px-8 md:pt-12">
        {step === 0 && (
          <div className="space-y-6">
          {!demo && <ShootModeSwitch current="photo" />}
          <UploadStep
            category={category}
            setCategory={setCategory}
            photos={photos}
            frontUrl={frontUrl}
            backUrl={backUrl}
            onPlace={placePhotos}
            onRemove={(side) => setPhotos(removeUploadPhoto(photos, side))}
            onSwap={() => setPhotos(swapUploadPhotos(photos))}
            onContinue={() => {
              if (!photos.front) return;
              if (withBottom) void bottom.start(); else bottom.remove();
              void handleFile(photos.front, photos.back);
            }}
            error={uploadError}
            extra={withBottom && <BottomPicker bottom={bottom} fileUrl={bottomFileUrl} />}
          />
          </div>
        )}

        {(step === 1 || step === 2) && <BottomStatus bottom={bottom} />}

        {step === 1 && (
          !ready ? (
            <CheckSkeleton preview={preview} check={check} onUploadAnother={restart} onRecheck={recheck} />
          ) : (
            <DetailsStep
              detected={check.analysis?.object_detected}
              preview={preview}
              warnings={check.warnings}
              details={details}
              setDetails={setDetails}
              confirmed={confirmed}
              error={detailsError}
            />
          )
        )}

        {step === 2 && (
          <>
            <Heading
              title="Choose the photo"
              text="Pick a photo from the library. We change only the clothing: the model, pose, background, camera and light stay exactly as they are."
            />
            <Section title="Library photos" action={<Segmented label="Photo type" options={SCENE_GROUPS} value={group} onChange={setGroup} />}>
              {!demo && refs.isPending && <p role="status" className="text-sm">Loading reference photos…</p>}
              {refs.isError && <Problem text="Could not load the reference library." action={<button type="button" onClick={() => refs.refetch()} className={ghostBtn}>Try again</button>} />}
              {compat.isError && (
                <Problem text="Could not check which photos fit this garment." action={<button type="button" onClick={() => compat.refetch()} className={ghostBtn}>Try again</button>} />
              )}
              <div className="grid grid-cols-2 gap-x-3 gap-y-5 sm:grid-cols-3 md:gap-x-4 lg:grid-cols-5" aria-busy={compat.isPending}>
                {libraryPhotos.filter((s) => group === "all" || s.group === group).map((s) => {
                  const ok = selectable.has(s.styleId);
                  const ref = refFor(s.styleId);
                  const who = genderLabel(ref?.gender);
                  return (
                    <Tile
                      key={s.id}
                      image={ref?.previewUrl || s.image}
                      position="center"
                      label={s.label}
                      sub={ok ? `${who ? `${who} · ` : ""}${s.credits} credit${s.credits > 1 ? "s" : ""} / photo` : compat.isPending ? "Checking fit…" : refusal(s.styleId) ?? "Not available for this garment"}
                      selected={photoId === s.id}
                      disabled={!ok}
                      onClick={() => setPhotoId(s.id)}
                    />
                  );
                })}
              </div>
            </Section>
            <Section title="How many photos?">
              <Segmented label="Number of photos" options={PHOTO_COUNTS.map((n) => ({ id: n as number, label: String(n) }))} value={count} onChange={setCount} />
            </Section>
          </>
        )}

        {step === RESULT_STEP && (
          <ResultStep
            starting={starting}
            startError={startError}
            shoot={shoot.data}
            shootError={shoot.error}
            count={count}
            summary={summary}
            onRetry={generate}
          />
        )}
      </main>


      {step > 0 && (
        <BottomBar>
          <div className="flex min-w-0 flex-1 items-center gap-3">
            {preview && (
              <span className="relative hidden h-12 w-12 shrink-0 overflow-hidden rounded-xl bg-[#F3F3F1] sm:block">
                <Image src={preview} alt="" fill sizes="48px" className="object-contain" />
              </span>
            )}
            <div className="min-w-0">
              <p className="truncate text-[14px] font-semibold">{step === RESULT_STEP ? "Your photoshoot" : apparel?.name ?? "Your garment"}</p>
              <p className="truncate text-[12.5px] text-[#8A8A86]">
                {step === 1 && !confirmed ? (
                  "Confirming details gives more accurate results"
                ) : lowCredits && step === 2 ? (
                  <>Needs {cost} credits, you have {credits.data}. <Link href="/credits" className="font-semibold text-[var(--accent)] underline-offset-2 hover:underline">Get credits</Link></>
                ) : summary || "Make your choices to continue"}
              </p>
            </div>
          </div>
          {step === 1 && (
            <>
              <button type="button" disabled={!canContinue || savingDetails} onClick={() => setStep(2)} className={ghostBtn}>Skip</button>
              <button type="button" disabled={!canContinue || savingDetails} onClick={saveDetails} className={btnPrimary}>
                {savingDetails && <Loader2 size={16} className="animate-spin" aria-hidden />}
                {confirmed ? "Update details" : "Confirm details"}
              </button>
            </>
          )}
          {step === 2 && (
            <button type="button" disabled={!canContinue} onClick={generate} className={btnPrimary}>
              Generate<span className="hidden sm:inline"> · {cost} credit{cost > 1 ? "s" : ""}</span>
            </button>
          )}
          {step === RESULT_STEP && (
            <>
              <button type="button" onClick={() => setStep(2)} disabled={starting} className={cx(ghostBtn, "hidden sm:inline-flex")}>Change photo</button>
              <button type="button" onClick={restart} className={btnPrimary}><RotateCcw size={16} aria-hidden /> New shoot</button>
            </>
          )}
        </BottomBar>
      )}
    </div>
  );
}

/* ------------------------------------------------------------------ session gate */

/** Shown instead of the studio when there is no valid session. Never falls back to sample results: the demo is a
 * separate, labelled entry point (?demo=1). */
export function SessionGate({ status }: { status: "loading" | "unauthenticated" | "expired" }) {
  if (status === "loading") {
    return (
      <div className="flex min-h-[100dvh] items-center justify-center bg-sp-page" aria-busy="true">
        <Loader2 size={24} className="animate-spin text-[#5C5C58]" aria-label="Loading" />
      </div>
    );
  }
  const expired = status === "expired";
  const next = window.location.pathname + window.location.search;
  return (
    <div className="flex min-h-[100dvh] items-center justify-center bg-sp-page px-5 font-jakarta text-[#0A0A0A]">
      <div className="w-full max-w-[420px] text-center">
        <h1 className="text-[28px] font-bold tracking-tight">{expired ? "Your session expired" : "Sign in to start a shoot"}</h1>
        <p className="mt-3 text-[15px] text-[#5C5C58]">
          {expired ? "Sign in again to continue. Nothing you started was lost." : "Your photos are generated from your own garment, so you need an account."}
        </p>
        <div className="mt-8 flex flex-col items-center gap-3">
          <Link href={loginHref(next, expired)} className={btnPrimary}>Sign in{expired ? " again" : ""}</Link>
          <Link href="/shoot?demo=1" className="mt-2 text-[13.5px] font-semibold text-[#5C5C58] underline underline-offset-4">
            Or try the demo with sample images
          </Link>
        </div>
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ chrome */

export function TopBar({ step, onBack, credits, demo, steps = STEPS }: {
  step: number; onBack?: () => void; credits?: number; demo: boolean; steps?: readonly string[];
}) {
  return (
    <header className="sticky top-0 z-30 bg-[color-mix(in_srgb,var(--bg-page)_90%,transparent)] pt-[env(safe-area-inset-top)] backdrop-blur-md">
      <div className="mx-auto grid h-16 w-full max-w-[1120px] grid-cols-[1fr_auto_1fr] items-center gap-3 px-5 md:px-8">
        <div className="flex items-center gap-1">
          {onBack ? (
            <button type="button" onClick={onBack} aria-label="Back" className="flex h-10 w-10 items-center justify-center rounded-full hover:bg-[#F3F3F1]">
              <ArrowLeft size={20} aria-hidden />
            </button>
          ) : (
            <Link href="/" aria-label="Close" className="flex h-10 w-10 items-center justify-center rounded-full hover:bg-[#F3F3F1]">
              <X size={20} aria-hidden />
            </Link>
          )}
          <Link href="/" className="ml-1 hidden text-[17px] font-bold tracking-[0.08em] md:block">ShowPic</Link>
        </div>

        <ol className="flex items-center gap-1.5 md:gap-2" aria-label="Steps">
          {steps.map((label, i) => (
            <li key={label} aria-current={i === step ? "step" : undefined} className="flex items-center gap-1.5 md:gap-2">
              <span
                className={cx(
                  "flex h-6 items-center gap-1.5 rounded-full text-[12.5px] font-semibold transition-colors",
                  i === step ? "bg-[#0A0A0A] px-3 text-white" : i < step ? "px-1 text-[#0A0A0A]" : "px-1 text-[#B4B4AF]",
                )}
              >
                {i < step ? <Check size={13} strokeWidth={3} className="text-[var(--accent)]" aria-hidden /> : <span className={cx(i !== step && "hidden md:inline")}>{i + 1}</span>}
                <span className={cx(i !== step && "hidden md:inline")}>{label}</span>
              </span>
              {i < steps.length - 1 && <span aria-hidden className={cx("h-px w-3 md:w-6", i < step ? "bg-[#0A0A0A]" : "bg-[#E2E2DE]")} />}
            </li>
          ))}
        </ol>

        <div className="flex justify-end">
          {demo ? (
            <span className="flex items-center gap-2">
              <span className="rounded-full bg-[#FFF4E5] px-3 py-1.5 text-[12px] font-bold uppercase tracking-wide text-[#7A4B00]">Demo</span>
              <Link href={loginHref("/shoot")} className="rounded-full bg-[#F3F3F1] px-4 py-2 text-[13px] font-semibold hover:bg-[#EAEAE6]">Sign in</Link>
            </span>
          ) : (
            <Link href="/credits" className="flex items-center gap-2 rounded-full bg-[#F3F3F1] px-4 py-2 text-[13px] font-semibold hover:bg-[#EAEAE6]">
              <span aria-hidden className="h-2 w-2 rounded-full bg-[var(--accent)]" />
              {credits ?? "…"}<span className="hidden sm:inline"> credits</span>
            </Link>
          )}
        </div>
      </div>
      <div className="h-[2px] w-full bg-[#F3F3F1]">
        <div className="h-full bg-[var(--accent)] transition-[width] duration-500 ease-out" style={{ width: `${((step + 1) / steps.length) * 100}%` }} />
      </div>
    </header>
  );
}

export function BottomBar({ children }: { children: React.ReactNode }) {
  return (
    <div className="fixed inset-x-0 bottom-0 z-30 bg-[color-mix(in_srgb,var(--bg-page)_95%,transparent)] pb-[env(safe-area-inset-bottom)] shadow-[0_-12px_32px_rgba(0,0,0,0.06)] backdrop-blur-md">
      <div className="mx-auto flex w-full max-w-[1120px] items-center gap-3 px-5 py-3 md:px-8 md:py-4">{children}</div>
    </div>
  );
}

/** A background that continues a contained photo's own edges, so it does not sit in the slot as a box (garments are
 *  shot on a plain floor, bed or wall). The photo meets the slot on two sides: top and bottom when it is wider than
 *  the slot, left and right when it is narrower; the fill is a gradient between those two edges. null until read. */
const SLOT_ASPECT = 4 / 5;

function useEdgeFill(src: string | null): string | null {
  const [fill, setFill] = useState<{ src: string; css: string } | null>(null);
  useEffect(() => {
    if (!src) return;
    let live = true;
    const img = new window.Image();
    img.onload = () => {
      const n = 32;
      const c = document.createElement("canvas");
      c.width = c.height = n;
      const ctx = c.getContext("2d", { willReadFrequently: true });
      if (!ctx || !live || !img.naturalWidth) return;
      ctx.drawImage(img, 0, 0, n, n);
      const px = ctx.getImageData(0, 0, n, n).data;
      const wide = img.naturalWidth / img.naturalHeight >= SLOT_ASPECT;
      const avg = (first: boolean) => {
        let r = 0, g = 0, b = 0, k = 0;
        for (let t = n / 4; t < (3 * n) / 4; t++) { // the middle of the edge: corners are often vignetted
          const at = wide ? (first ? 0 : n - 1) * n + t : t * n + (first ? 0 : n - 1);
          r += px[at * 4]; g += px[at * 4 + 1]; b += px[at * 4 + 2]; k++;
        }
        return `rgb(${Math.round(r / k)} ${Math.round(g / k)} ${Math.round(b / k)})`;
      };
      setFill({ src, css: `linear-gradient(${wide ? "180deg" : "90deg"}, ${avg(true)}, ${avg(false)})` });
    };
    img.src = src;
    return () => { live = false; };
  }, [src]);
  return fill && fill.src === src ? fill.css : null;
}

/** A browser URL for a chosen file, revoked when the file changes or the component goes away. */
export function useObjectUrl(file: File | null): string | null {
  const url = useMemo(() => (file ? URL.createObjectURL(file) : null), [file]);
  useEffect(() => () => { if (url) URL.revokeObjectURL(url); }, [url]);
  return url;
}

/* ------------------------------------------------------------------ steps */

type Side = "front" | "back";

export function UploadStep({ category, setCategory, photos, frontUrl, backUrl, onPlace, onRemove, onSwap, onContinue, error, extra }: {
  category: ApparelCategory | null; setCategory: (c: ApparelCategory) => void;
  photos: UploadPhotos<File>; frontUrl: string | null; backUrl: string | null;
  onPlace: (side: Side, files: File[]) => void; onRemove: (side: Side) => void; onSwap: () => void;
  onContinue: () => void; error: string | null;
  /** Optional section under the photos (the bottom, ./BottomPiece.tsx). */
  extra?: React.ReactNode;
}) {
  const both = !!photos.front && !!photos.back;
  const status = !category
    ? "Choose what it is to start."
    : !photos.front
      ? "Add a photo of the front."
      : both
        ? "Front and back added. Swap them if they're the wrong way round."
        : "Front added. Add the back for shots from behind, or continue.";
  return (
    <>
      <Heading title="Upload your garment" text="Snap it lying on the floor, on a bed or on a hanger. We'll put it on a model in the next steps." />
      <div className="grid gap-12 lg:grid-cols-[minmax(0,640px)_minmax(0,280px)] lg:justify-between">
        <div>
          <p className="mb-3 text-[13px] font-semibold text-[#6B6B6B]">What is it?</p>
          <div role="group" aria-label="Garment type" className="flex flex-wrap gap-2">
            {CATEGORIES.map((c) => (
              <button key={c} type="button" aria-pressed={c === category} onClick={() => setCategory(c)}
                className={cx(
                  "min-h-[40px] rounded-full px-[18px] text-[14px] font-medium transition-colors",
                  c === category ? "bg-[#0A0A0A] text-white" : "bg-[#F3F3F1] text-[#3A3A3A] hover:bg-[#EAEAE6] hover:text-[#0A0A0A]",
                )}>
                {c}
              </button>
            ))}
          </div>

          <p className="mb-3 mt-9 text-[13px] font-semibold text-[#6B6B6B]">Photos</p>
          <div className="relative grid grid-cols-2 gap-3 sm:gap-4">
            <UploadSlot side="front" src={frontUrl} disabled={!category} onFiles={(f) => onPlace("front", f)} onRemove={() => onRemove("front")} />
            <UploadSlot side="back" src={backUrl} disabled={!category || !photos.front} onFiles={(f) => onPlace("back", f)} onRemove={() => onRemove("back")} />
            {both && (
              <button type="button" onClick={onSwap} aria-label="Swap front and back" title="Swap front and back"
                className="absolute left-1/2 top-[calc(50%+14px)] z-10 flex h-11 w-11 -translate-x-1/2 -translate-y-1/2 items-center justify-center rounded-full bg-white text-[#0A0A0A] shadow-[0_0_0_4px_var(--bg-page),0_6px_18px_rgba(10,10,10,0.12)] transition-transform hover:rotate-180 motion-reduce:transition-none">
                <ArrowLeftRight size={17} aria-hidden />
              </button>
            )}
          </div>

          {extra}

          {error && <div className="mt-5"><Problem text={error} /></div>}

          <div className="mt-7 flex flex-col gap-4 border-t border-[#EDEDEA] pt-6 sm:flex-row sm:items-center sm:justify-between">
            <p role="status" className="flex items-start gap-2.5 text-[14px] leading-snug text-[#4A4A4A]">
              {photos.front && category ? (
                <span aria-hidden className="mt-px flex h-[18px] w-[18px] shrink-0 items-center justify-center rounded-full bg-[#0A0A0A] text-white">
                  <Check size={11} strokeWidth={3} />
                </span>
              ) : (
                <span aria-hidden className="mt-px h-[18px] w-[18px] shrink-0 rounded-full border-[1.5px] border-[#D6D6D2]" />
              )}
              {status}
            </p>
            <button type="button" className={cx(btnPrimary, "shrink-0")} disabled={!canContinueUpload(category, photos)} onClick={onContinue}>
              Continue <ArrowRight size={16} aria-hidden />
            </button>
          </div>
        </div>

        <aside>
          <p className="mb-4 text-[13px] font-semibold text-[#6B6B6B]">Photos that work well</p>
          <ul className="grid grid-cols-3 gap-3 lg:grid-cols-1 lg:gap-4">
            {UPLOAD_EXAMPLES.map((ex) => (
              <li key={ex.label} className="flex flex-col gap-2 lg:flex-row lg:items-center lg:gap-4">
                <span className="relative block aspect-square w-full overflow-hidden rounded-[16px] bg-[#F3F3F1] lg:w-[72px] lg:shrink-0">
                  <Image src={ex.image} alt="" fill sizes="120px" className="object-cover" />
                </span>
                <span className="text-[13px] font-medium text-[#3A3A3A]">{ex.label}</span>
              </li>
            ))}
          </ul>
          <div className="mt-6 space-y-2 text-[13px] leading-relaxed text-[#8A8A86]">
            <p>Lay it flat, show the whole piece and keep prints facing the camera.</p>
            <p>For the back, turn it over in the same spot and the same light.</p>
          </div>
        </aside>
      </div>
    </>
  );
}

/** One photo slot. Empty: a drop target that opens the file picker. Filled: the photo, with Replace and Remove. */
function UploadSlot({ side, src, disabled, onFiles, onRemove }: {
  side: Side; src: string | null; disabled: boolean; onFiles: (files: File[]) => void; onRemove: () => void;
}) {
  const input = useRef<HTMLInputElement>(null);
  const [over, setOver] = useState(false);
  const edge = useEdgeFill(src);
  const name = side === "front" ? "Front" : "Back";
  const hint = disabled
    ? side === "back" && src === null ? "Add the front first" : "Choose the type first"
    : side === "front" ? "Drop a photo or browse" : "For shots from behind";
  const drop = {
    onDragOver: (e: React.DragEvent) => { e.preventDefault(); if (!disabled) setOver(true); },
    onDragLeave: () => setOver(false),
    onDrop: (e: React.DragEvent) => { e.preventDefault(); setOver(false); if (!disabled) onFiles(Array.from(e.dataTransfer.files)); },
  };
  return (
    <div className="flex min-w-0 flex-col gap-2.5">
      <div className="flex items-baseline justify-between px-1">
        <span className="text-[14px] font-semibold text-[#0A0A0A]">{name}</span>
        <span className="text-[12px] text-[#8A8A86]">{side === "front" ? "Required" : "Optional"}</span>
      </div>
      <div
        {...drop}
        className={cx(
          "relative aspect-[4/5] overflow-hidden rounded-[22px] transition-[background-color,box-shadow] duration-200",
          over ? "bg-[#ECECE8] shadow-[inset_0_0_0_2px_#0A0A0A]" : src ? "bg-[#F3F3F1]" : "bg-[#F7F7F5]",
        )}
        style={src && edge && !over ? { backgroundImage: edge } : undefined}
      >
        {src ? (
          <>
            <Image src={src} alt={`${name} of your garment`} fill unoptimized sizes="(max-width: 1024px) 45vw, 320px"
              className="object-contain" />
            <div className="absolute inset-x-3 bottom-3 flex items-center justify-between gap-2">
              <button type="button" onClick={() => input.current?.click()}
                className="inline-flex min-h-[36px] items-center rounded-full bg-white/95 px-4 text-[13px] font-semibold text-[#0A0A0A] shadow-[0_1px_3px_rgba(10,10,10,0.12)] backdrop-blur hover:bg-white">
                Replace
              </button>
              <button type="button" onClick={onRemove} aria-label={`Remove the ${side} photo`}
                className="flex h-9 w-9 items-center justify-center rounded-full bg-white/95 text-[#0A0A0A] shadow-[0_1px_3px_rgba(10,10,10,0.12)] backdrop-blur hover:bg-white">
                <X size={15} aria-hidden />
              </button>
            </div>
          </>
        ) : (
          <button type="button" disabled={disabled} onClick={() => input.current?.click()}
            aria-label={`Add the ${side} photo${side === "back" ? " (optional)" : ""}`}
            className="group absolute inset-0 flex flex-col items-center justify-center gap-3.5 px-4 text-center disabled:cursor-not-allowed">
            <span className={cx(
              "flex h-12 w-12 items-center justify-center rounded-full transition-transform duration-200",
              disabled ? "bg-[#E6E6E2] text-[#A8A8A4]"
                : side === "front" ? "bg-[#0A0A0A] text-white group-hover:scale-105"
                  : "bg-white text-[#0A0A0A] shadow-[0_1px_3px_rgba(10,10,10,0.12)] group-hover:scale-105",
            )}>
              <Plus size={20} aria-hidden />
            </span>
            <span>
              <span className={cx("block text-[15px] font-semibold", disabled ? "text-[#A8A8A4]" : "text-[#0A0A0A]")}>
                {over ? "Drop to add" : `Add the ${side}`}
              </span>
              <span className="mt-1 block text-[12px] text-[#8A8A86]">{hint}</span>
            </span>
          </button>
        )}
        <input ref={input} type="file" accept={ACCEPTED_TYPES.join(",")} multiple={side === "front"} className="hidden" tabIndex={-1}
          onChange={(e) => { onFiles(Array.from(e.target.files ?? [])); e.target.value = ""; }} />
      </div>
    </div>
  );
}

function GarmentCard({ preview, warnings, showOk }: { preview: string | null; warnings: string[]; showOk?: boolean }) {
  return (
    <aside className="lg:sticky lg:top-28 lg:self-start">
      <div className="relative aspect-[4/5] w-full max-w-[260px] overflow-hidden rounded-[22px] bg-[#F3F3F1]">
        {preview && <Image src={preview} alt="Your garment" fill sizes="260px" className="object-contain p-4" />}
        <span className="absolute left-3 top-3 flex items-center gap-1.5 rounded-full bg-white px-3 py-1 text-[12px] font-semibold">
          <span aria-hidden className="h-1.5 w-1.5 rounded-full bg-[var(--accent)]" /> Garment ready
        </span>
      </div>
      {warnings.length > 0 ? (
        <div className="mt-3 max-w-[260px] rounded-2xl bg-amber-50 px-3.5 py-3 text-[12.5px] text-amber-800">
          <p className="font-semibold">Accepted, but accuracy may be lower:</p>
          <ul className="mt-1 space-y-1">
            {warnings.map((w) => <li key={w}>• {issueText(w)}</li>)}
          </ul>
        </div>
      ) : (
        showOk && <p className="mt-3 max-w-[260px] text-[12.5px] text-emerald-800">Resolution, focus and exposure look good.</p>
      )}
    </aside>
  );
}

/** Shown in place of the details screen while the upload and garment check run, or when the check rejected it. */
export function CheckSkeleton({ preview, check, onUploadAnother, onRecheck }: {
  preview: string | null; check: ApparelCheck | null; onUploadAnother: () => void; onRecheck: () => void;
}) {
  if (check?.status === "rejected" && (check.state === "FAILED" || check.issues.includes("analysis_unavailable"))) {
    // the check itself failed (AI service down or misconfigured), not the photo: check the same upload again
    return (
      <>
        <Heading title="We couldn't complete the scan" text="Please try again." />
        <Problem
          text={rejectionMessage(check)}
          action={
            <>
              <button type="button" onClick={onUploadAnother} className={ghostBtn}>Upload another photo</button>
              <button type="button" onClick={onRecheck} className={btnPrimary}>Check again</button>
            </>
          }
        />
      </>
    );
  }
  if (check?.status === "rejected") {
    return (
      <>
        <Heading title="Let's try another photo" text={rejectionMessage(check)} />
        <Problem
          text={check.analysis?.rejection_reason === "IMAGE_QUALITY" ? check.issues.map(issueText).join(" ") : ""}
          action={
            <>
              <button type="button" onClick={onRecheck} className={ghostBtn}>Check again</button>
              <button type="button" onClick={onUploadAnother} className={btnPrimary}>Upload another photo</button>
            </>
          }
        />
      </>
    );
  }
  return (
    <div aria-busy="true" aria-live="polite">
      <div className="mb-8 md:mb-10">
        <div className="sk h-9 w-72 max-w-full rounded-xl md:h-11" />
        <div className="sk mt-3 h-4 w-96 max-w-full rounded-lg" />
      </div>
      <div className="grid gap-10 lg:grid-cols-[260px_minmax(0,1fr)] lg:gap-14">
        <div className="relative aspect-[4/5] w-full max-w-[260px] overflow-hidden rounded-[22px] bg-[#F3F3F1]">
          {preview && <Image src={preview} alt="Your garment" fill sizes="260px" className="object-contain p-4 opacity-80" />}
          <span aria-hidden className="scan-line absolute inset-x-0 h-16" />
          <span className="absolute bottom-3 left-3 flex items-center gap-2 rounded-full bg-white px-3 py-1.5 text-[12px] font-semibold">
            <Loader2 size={13} className="animate-spin" aria-hidden /> {check?.state ? SCAN_LABEL[check.state] ?? "Identifying object" : "Uploading image"}
          </span>
        </div>
        <div className="max-w-[560px]">
          <p role="status" className="text-[15px] text-[#4A4A4A]">
            {check?.state ? SCAN_LABEL[check.state] ?? "Identifying object" : "Uploading image"}
          </p>
          <p className="mt-3 text-sm text-[#8A8A86]">Your photo will be checked before you continue.</p>
        </div>
      </div>
    </div>
  );
}

const fieldCls =
  "min-h-[48px] w-full rounded-2xl bg-[#F5F5F3] px-4 text-[15px] text-[#0A0A0A] outline-none placeholder:text-[#A8A8A3] focus:ring-2 focus:ring-[#0A0A0A]";
const labelCls = "mb-1.5 block text-[13px] font-semibold text-[#3A3A3A]";

/** Optional: the brand confirms what the photos must get right. Saved with "Confirm details" in the bottom bar. */
export function DetailsStep({ preview, warnings, details, setDetails, confirmed, error, detected }: {
  preview: string | null; warnings: string[]; details: Details; setDetails: (d: Details) => void;
  confirmed: boolean; error: string | null;
  detected?: string;
}) {
  const [draft, setDraft] = useState("");
  const set = <K extends keyof Details>(key: K, value: Details[K]) => setDetails({ ...details, [key]: value });
  const addMustKeep = () => {
    const item = draft.trim();
    if (item && details.mustKeep.length < 12 && !details.mustKeep.includes(item)) set("mustKeep", [...details.mustKeep, item]);
    setDraft("");
  };

  return (
    <>
      <Heading title="Confirm the details" text="These become hard rules in every prompt and accuracy check. Be specific." />
      <div className="grid gap-10 lg:grid-cols-[260px_minmax(0,1fr)] lg:gap-14">
        <GarmentCard preview={preview} warnings={warnings} showOk />
        <div className="max-w-[560px]">
          {detected && <p className="mb-4 text-[15px] font-semibold">Garment: {detected}</p>}
          <p className="mb-6 flex items-center gap-2 rounded-2xl bg-[#F3F3F1] px-4 py-3 text-[13.5px] text-[#3A3A3A]">
            {confirmed && <Check size={15} strokeWidth={3} className="shrink-0 text-[var(--accent)]" aria-hidden />}
            {confirmed ? "Details confirmed. You can still change them." : "Confirming details gives more accurate results. You can skip this step."}
          </p>

          <label htmlFor="d-colours" className={labelCls}>Colour names</label>
          <input id="d-colours" className={fieldCls} placeholder="navy, white" value={details.colours}
            onChange={(e) => set("colours", e.target.value)} />

          <div className="mt-5 grid grid-cols-2 gap-4">
            <div>
              <label htmlFor="d-material" className={labelCls}>Material</label>
              <input id="d-material" className={fieldCls} placeholder="linen" value={details.material}
                onChange={(e) => set("material", e.target.value)} />
            </div>
            <div>
              <label htmlFor="d-pattern" className={labelCls}>Pattern</label>
              <select id="d-pattern" className={fieldCls} value={details.pattern} onChange={(e) => set("pattern", e.target.value)}>
                <option value="">—</option>
                {PATTERNS.map((p) => <option key={p} value={p}>{p}</option>)}
              </select>
            </div>
          </div>

          <div className="mt-5">
            <label htmlFor="d-must-keep" className={labelCls}>Must keep exactly</label>
            {details.mustKeep.length > 0 && (
              <ul className="mb-2 flex flex-wrap gap-2" aria-label="Must keep exactly">
                {details.mustKeep.map((m) => (
                  <li key={m}>
                    <button
                      type="button"
                      aria-label={`Remove ${m}`}
                      onClick={() => set("mustKeep", details.mustKeep.filter((x) => x !== m))}
                      className="inline-flex min-h-[36px] max-w-full items-center gap-1.5 break-words rounded-full bg-[#0A0A0A] px-3.5 text-left text-[13px] font-medium text-white hover:bg-[#8A2A14]"
                    >
                      {m} <X size={13} aria-hidden />
                    </button>
                  </li>
                ))}
              </ul>
            )}
            <div className="flex gap-2">
              <input
                id="d-must-keep"
                className={fieldCls}
                placeholder="3 gold buttons, left-chest logo…"
                value={draft}
                onChange={(e) => setDraft(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter") {
                    e.preventDefault();
                    addMustKeep();
                  }
                }}
              />
              <button type="button" onClick={addMustKeep} disabled={!draft.trim() || details.mustKeep.length >= 12} className={cx(ghostBtn, "bg-[#F3F3F1]")}>
                <Plus size={16} aria-hidden /> Add
              </button>
            </div>
          </div>

          <label htmlFor="d-notes" className={cx(labelCls, "mt-5")}>Notes for the photographer</label>
          <input id="d-notes" className={fieldCls} placeholder="Worn untucked" value={details.notes} maxLength={500}
            onChange={(e) => set("notes", e.target.value)} />

          {error && <div className="mt-5"><Problem text={error} /></div>}
        </div>
      </div>
    </>
  );
}

export function ResultStep({ starting, startError, shoot, shootError, count, summary, onRetry }: {
  starting: boolean; startError: string | null; shoot?: Awaited<ReturnType<typeof getShoot>>; shootError: unknown;
  count: number; summary: string; onRetry: () => void;
}) {
  const qc = useQueryClient();
  const cancelling = useRef(false);
  const [cancelPending, setCancelPending] = useState(false);
  const [cancelError, setCancelError] = useState<string | null>(null);
  const canCancel = !!shoot && !shoot.id.startsWith("mock-") && ["queued", "processing"].includes(shoot.status);
  async function cancel() {
    if (!shoot || !canCancel || cancelling.current) return;
    cancelling.current = true;
    setCancelPending(true);
    setCancelError(null);
    try {
      await api.cancelShoot(shoot.id);
      await Promise.all([
        qc.invalidateQueries({ queryKey: ["studio-shoot", shoot.id] }),
        qc.invalidateQueries({ queryKey: ["shoot", shoot.id] }),
        qc.invalidateQueries({ queryKey: ["studio-credits"] }),
        qc.invalidateQueries({ queryKey: ["credits"] }),
      ]);
    } catch (error) {
      setCancelError(error instanceof Error ? error.message : "Could not cancel the shoot. Please try again.");
    } finally {
      cancelling.current = false;
      setCancelPending(false);
    }
  }
  const done = shoot?.status === "done";
  const failed = shoot?.status === "failed";
  const working = !startError && !failed && !shootError && !done;
  const n = shoot?.shots ?? count;
  // Real elapsed time while the shoot runs (no fake progress): counted from when this screen started waiting
  const [startedAt] = useState(() => Date.now());
  const [now, setNow] = useState(startedAt);
  useEffect(() => {
    if (!working) return;
    const t = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(t);
  }, [working]);
  const elapsed = Math.max(0, Math.round((now - startedAt) / 1000));
  return (
    <>
      <Heading
        title={done ? "Your photos are ready" : failed || startError ? "Something went wrong" : "Shooting your photos"}
        text={done ? "Tap a photo to open it, check it and download." : summary || "This usually takes under a minute."}
      />
      {startError && <Problem text={startError} action={<button type="button" onClick={onRetry} className={btnPrimary}>Try again</button>} />}
      {failed && <Problem text={shoot?.error || "The shoot failed. Your credits were returned."} action={<button type="button" onClick={onRetry} className={btnPrimary}>Try again</button>} />}
      {!!shootError && <Problem text={shootError instanceof Error ? shootError.message : "Could not load the shoot."} />}
      {canCancel && <div className="mb-6">
        <button type="button" onClick={() => void cancel()} disabled={cancelPending} className={ghostBtn}>
          {cancelPending ? "Cancelling…" : "Cancel shoot"}
        </button>
        {cancelError && <p role="alert" className="mt-2 text-sm text-red-700">{cancelError}</p>}
      </div>}

      {working && (
        <div aria-busy="true" className="grid grid-cols-2 gap-3 md:grid-cols-4 md:gap-4">
          {Array.from({ length: n }, (_, i) => {
            // An image shows in its slot as soon as the browser can see it: a streamed partial frame while it
            // renders, then the finished image (demo images carry no position: none until the shoot is done)
            const im = shoot?.images.find((x) => x.position === i);
            const busy = !im || im.status === "pending" || im.status === "generating";
            return (
              <div key={i} className={cx("relative aspect-[3/4] overflow-hidden rounded-[20px]", !im && "sk")}>
                {im && <Image src={im.url} alt={`Photo ${i + 1}${busy ? ", still rendering" : ""}`} fill sizes="(max-width: 768px) 50vw, 280px" className="object-cover" />}
                <span className="absolute bottom-3 left-3 flex items-center gap-1.5 rounded-full bg-white/90 px-2.5 py-1 text-[11.5px] font-semibold">
                  {busy ? <Loader2 size={12} className="animate-spin" aria-hidden /> : <Check size={12} aria-hidden />}
                  {starting ? "Starting" : `Photo ${i + 1}${busy ? ` · ${elapsed}s` : " · ready"}`}
                </span>
              </div>
            );
          })}
        </div>
      )}

      {done && shoot && (
        shoot.images.length === 0 ? (
          <Problem text="No photo passed our quality checks. Try again with a different scene." action={<button type="button" onClick={onRetry} className={btnPrimary}>Try again</button>} />
        ) : (
          <>
            <div className="grid grid-cols-2 gap-3 md:grid-cols-4 md:gap-4">
              {shoot.images.map((im, i) => (
                <Link key={im.id} href={`/looks/${shoot.id}?image=${im.id}`} aria-label={`Open photo ${i + 1}`}
                  className="group relative block aspect-[3/4] overflow-hidden rounded-[20px] bg-[#F3F3F1]">
                  <Image src={im.url} alt={`Photo ${i + 1}`} fill sizes="(max-width: 768px) 50vw, 280px" className="object-cover transition-transform duration-500 group-hover:scale-[1.03]" />
                  {im.accepted === false && (
                    <span className="absolute bottom-3 left-3 rounded-full bg-white/90 px-2.5 py-1 text-[11.5px] font-semibold text-[#8A2A14]">
                      Not verified · can&apos;t download
                    </span>
                  )}
                </Link>
              ))}
            </div>
            <Link href={`/looks/${shoot.id}`} className="mt-8 inline-flex items-center gap-2 text-[14px] font-semibold underline-offset-4 hover:underline">
              Open all in My looks <ArrowRight size={16} aria-hidden />
            </Link>
          </>
        )
      )}
    </>
  );
}
