"use client";

import { useQuery } from "@tanstack/react-query";
import Image from "next/image";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useEffect, useMemo, useRef, useState } from "react";
import { ArrowLeft, ArrowRight, Check, ImagePlus, Loader2, RotateCcw, X } from "lucide-react";
import { ACCEPTED_TYPES, CATEGORIES, MAX_UPLOAD_MB } from "@/config/studio";
import {
  CAMERA_ANGLES, GENDERS, LIGHTS, PHOTO_COUNTS, SCENE_GROUPS, SITUATIONS, TONE_IMAGES, TONES, UPLOAD_EXAMPLES,
  type CameraAngle, type Gender, type Light, type SceneGroup, type SkinTone,
} from "@/config/shoot-flow";
import {
  createShoot, fromLive, getApparelSummary, getCredits, getShoot, isMockShoot, retryApparelAnalysis, uploadApparel,
  waitForApparel,
} from "@/lib/studio-api";
import { api } from "@/lib/api";
import { modeFromSearch, type StudioMode } from "@/lib/studio-mode";
import { loginHref, useSession } from "@/lib/use-session";
import { FALLBACK_POLL_MS, useShootEvents } from "@/lib/shoot-events";
import type { ApparelCategory, ApparelCheck, UploadedApparel } from "@/lib/types";

const cx = (...c: (string | false | null | undefined)[]) => c.filter(Boolean).join(" ");
const STEPS = ["Upload", "Model", "Scene", "Photos"] as const;
type Step = 0 | 1 | 2 | 3;

/* ------------------------------------------------------------------ building blocks */

/** Photo choice: image fills a soft tile, the label sits under it. Selected = black ring + accent check. */
function Tile({
  image, label, selected, onClick, ratio = "4/5", swatch, sub, position = "center 25%", className,
}: {
  image: string | null; label: string; selected: boolean; onClick: () => void; ratio?: string;
  swatch?: string; sub?: string; position?: string; className?: string;
}) {
  return (
    <button type="button" aria-pressed={selected} onClick={onClick} className={cx("group flex flex-col gap-2 text-left", className)}>
      <span
        className={cx(
          "relative block w-full overflow-hidden rounded-[18px] bg-[#F3F3F1] transition-[box-shadow,transform] duration-200",
          selected ? "shadow-[0_0_0_2px_#FFFFFF,0_0_0_4px_#0A0A0A]" : "group-hover:-translate-y-0.5",
        )}
        style={{ aspectRatio: ratio }}
      >
        {image ? (
          <Image
            src={image}
            alt=""
            fill
            sizes="(max-width: 768px) 45vw, 240px"
            className="object-cover transition-transform duration-500 group-hover:scale-[1.03]"
            style={{ objectPosition: position }}
          />
        ) : (
          <span className="absolute inset-0" style={{ background: swatch ?? "#F3F3F1" }} />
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

function Segmented<T extends string | number>({ options, value, onChange, label }: {
  options: { id: T; label: string }[]; value: T; onChange: (v: T) => void; label: string;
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

function Section({ title, hint, children, action }: { title: string; hint?: string; children: React.ReactNode; action?: React.ReactNode }) {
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

function Heading({ title, text }: { title: string; text: string }) {
  return (
    <header className="mb-8 md:mb-10">
      <h1 className="text-[28px] font-semibold leading-[1.1] tracking-[-0.03em] text-[#0A0A0A] md:text-[40px]">{title}</h1>
      <p className="mt-2 max-w-xl text-[15px] text-[#6B6B6B]">{text}</p>
    </header>
  );
}

/** Horizontal strip that scrolls on small screens and wraps into a grid on large ones. */
function Rail({ children }: { children: React.ReactNode }) {
  return (
    <div className="sp-scroll -mx-5 flex gap-3 overflow-x-auto px-5 pb-1 md:mx-0 md:grid md:grid-cols-5 md:overflow-visible md:px-0 lg:grid-cols-9">
      {children}
    </div>
  );
}

function Problem({ text, action }: { text: string; action?: React.ReactNode }) {
  return (
    <div role="alert" className="flex flex-wrap items-center gap-3 rounded-2xl bg-[#FDF0EC] px-4 py-3 text-[14px] text-[#8A2A14]">
      <span className="flex-1">{text}</span>
      {action}
    </div>
  );
}

const ghostBtn =
  "inline-flex min-h-[48px] items-center justify-center gap-2 rounded-full px-5 text-[14px] font-semibold text-[#0A0A0A] transition-colors hover:bg-[#F3F3F1] disabled:opacity-40";
const solidBtn =
  "inline-flex min-h-[48px] items-center justify-center gap-2 rounded-full bg-[#0A0A0A] px-7 text-[14px] font-semibold text-white transition-colors hover:bg-[#2A2A2A] disabled:cursor-not-allowed disabled:bg-[#D6D6D2] disabled:text-white";

/* ------------------------------------------------------------------ the flow */

export function ShootFlow() {
  const params = useSearchParams();
  // Demo is an explicit choice (?demo=1). Otherwise this is the real flow and needs a valid session: a missing or
  // expired token shows the sign-in / session-expired screen below, never sample results.
  const mode: StudioMode = modeFromSearch(params);
  const demo = mode === "demo";
  const session = useSession(); // live: any 401 anywhere (e.g. the credits poll) flips this to "expired"
  const signedIn = session === "authenticated";

  const [step, setStep] = useState<Step>(params.get("shoot") ? 3 : 0);

  // 1 · upload
  const [category, setCategory] = useState<ApparelCategory>("Top");
  const [preview, setPreview] = useState<string | null>(null);
  const [apparel, setApparel] = useState<UploadedApparel | null>(null);
  const [check, setCheck] = useState<ApparelCheck | null>(null);
  const [uploadError, setUploadError] = useState<string | null>(null);
  const [dragging, setDragging] = useState(false);
  const fileRef = useRef<HTMLInputElement>(null);
  const uploadRun = useRef(0);

  // 2 · model
  const [gender, setGender] = useState<Gender | null>(null);
  const [tone, setTone] = useState<SkinTone | null>(null);

  // 3 · scene
  const [group, setGroup] = useState<SceneGroup | "all">("all");
  const [situationId, setSituationId] = useState<string | null>(null);
  const [light, setLight] = useState<Light>("auto");
  const [camera, setCamera] = useState<CameraAngle>("auto");
  const [count, setCount] = useState<number>(2);

  // 4 · photos
  const [shootId, setShootId] = useState<string | null>(params.get("shoot"));
  const [starting, setStarting] = useState(false);
  const [startError, setStartError] = useState<string | null>(null);

  const situation = SITUATIONS.find((s) => s.id === situationId) ?? null;
  const cost = (situation?.credits ?? 1) * count;
  const credits = useQuery({
    queryKey: ["studio-credits"], queryFn: getCredits, enabled: signedIn && !demo, refetchInterval: 20_000,
  });
  const lowCredits = signedIn && !demo && credits.data !== undefined && credits.data < cost;

  // Live shoots: SSE patches the raw shoot (["shoot", id]); the garment is fetched once. Slow polling only while the
  // stream is down. Demo shoots (no back end) keep their local timer-based polling.
  const liveShoot = !!shootId && !isMockShoot(shootId) && signedIn;
  const streamLive = useRef(false);
  const rawShoot = useQuery({
    queryKey: ["shoot", shootId],
    queryFn: () => api.shoot(shootId!),
    enabled: liveShoot,
    refetchInterval: (q) =>
      !streamLive.current && !(q.state.data && ["done", "failed"].includes(q.state.data.status)) ? FALLBACK_POLL_MS : false,
  });
  const live = useShootEvents(
    liveShoot ? shootId : null,
    !rawShoot.data || !["done", "failed"].includes(rawShoot.data.status),
  );
  useEffect(() => {
    streamLive.current = live;
  }, [live]);
  const apparelSummary = useQuery({
    queryKey: ["apparel-summary", rawShoot.data?.Apparel_id ?? null],
    queryFn: () => getApparelSummary(rawShoot.data?.Apparel_id),
    enabled: liveShoot && !!rawShoot.data,
    staleTime: Infinity,
  });
  const demoShoot = useQuery({
    queryKey: ["studio-shoot", shootId],
    queryFn: () => getShoot(shootId!),
    enabled: !!shootId && !liveShoot,
    refetchInterval: (q) => (q.state.data && ["done", "failed"].includes(q.state.data.status) ? false : 1500),
  });
  const liveResult = useMemo(
    () => (rawShoot.data && apparelSummary.data ? fromLive(rawShoot.data, apparelSummary.data) : undefined),
    [rawShoot.data, apparelSummary.data],
  );
  const shoot = liveShoot
    ? { data: liveResult, error: rawShoot.error ?? apparelSummary.error }
    : { data: demoShoot.data, error: demoShoot.error };

  useEffect(() => {
    window.scrollTo({ top: 0, behavior: "smooth" });
  }, [step]);
  useEffect(() => () => { if (preview) URL.revokeObjectURL(preview); }, [preview]);

  async function handleFile(file: File) {
    setUploadError(null);
    if (!ACCEPTED_TYPES.includes(file.type)) return setUploadError("Use a JPG, PNG or WebP photo.");
    if (file.size > MAX_UPLOAD_MB * 1024 * 1024) return setUploadError(`Photos must be under ${MAX_UPLOAD_MB} MB.`);
    const run = ++uploadRun.current;
    setPreview(URL.createObjectURL(file));
    setApparel(null);
    setCheck(null);
    setStep(1); // the model screen shows as a skeleton while the garment uploads and is read
    try {
      const a = await uploadApparel(file, category, mode);
      if (run !== uploadRun.current) return;
      setApparel(a);
      const c = await waitForApparel(a.id);
      if (run === uploadRun.current) setCheck(c);
    } catch (e) {
      if (run !== uploadRun.current) return;
      setUploadError(e instanceof Error ? e.message : "Upload failed. Try again.");
      setStep(0); // an auth failure also lands here; the session gate below takes over the screen
    }
  }

  async function generate() {
    if (!apparel || !gender || !tone || !situation) return;
    setStartError(null);
    setStarting(true);
    setShootId(null);
    setStep(3);
    try {
      const { shootId: id } = await createShoot({
        apparelId: apparel.id, apparelUrl: apparel.url, apparelName: apparel.name, category,
        modelId: "mock-model-1", modelName: `${gender === "woman" ? "Woman" : "Man"} model`,
        scene: situation.group === "studio" ? "Studio" : "Street", shots: count, tool: "try-on",
        presetSlug: situation.preset, styleId: situation.styleId, camera, light, gender, skinTone: tone,
        sceneLabel: situation.label,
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
    setStep(0); setPreview(null); setApparel(null); setCheck(null); setShootId(null); setStartError(null);
    setGender(null); setTone(null); setSituationId(null); setLight("auto"); setCamera("auto");
    window.history.replaceState(null, "", demo ? "/shoot?demo=1" : "/shoot");
  }

  async function retryAnalysis() {
    if (!apparel) return;
    const run = ++uploadRun.current;
    setCheck(null);
    try {
      const c = check?.status === "timed_out" ? await waitForApparel(apparel.id) : await retryApparelAnalysis(apparel.id);
      if (run === uploadRun.current) setCheck(c);
    } catch (e) {
      if (run !== uploadRun.current) return;
      setCheck({ status: "analysis_failed", issues: ["analysis_failed"], warnings: [] });
      setUploadError(e instanceof Error ? e.message : null);
    }
  }

  const ready = check?.status === "ready";
  const canContinue = step === 0 ? false : step === 1 ? ready && !!gender && !!tone : step === 2 ? !!situation && !lowCredits : false;

  const summary = useMemo(() => {
    const parts: string[] = [];
    if (gender) parts.push(gender === "woman" ? "Woman" : "Man");
    if (tone) parts.push(TONES.find((t) => t.id === tone)!.label);
    if (situation) parts.push(situation.label);
    if (light !== "auto") parts.push(LIGHTS.find((l) => l.id === light)!.label);
    if (camera !== "auto") parts.push(CAMERA_ANGLES.find((c) => c.id === camera)!.label);
    return parts.join(" · ");
  }, [gender, tone, situation, light, camera]);

  if (!demo && session !== "authenticated") {
    return <SessionGate status={session} next={typeof window === "undefined" ? "/shoot" : window.location.pathname + window.location.search} />;
  }

  return (
    <div className="flex min-h-[100dvh] flex-col bg-white font-jakarta text-[#0A0A0A]">
      <TopBar
        step={step}
        onBack={step > 0 && step < 3 ? () => setStep((step - 1) as Step) : undefined}
        credits={demo ? undefined : credits.data}
        demo={demo}
      />
      {demo && (
        <div role="note" className="bg-[#FFF4E5] px-5 py-2.5 text-center text-[13px] font-semibold text-[#7A4B00]">
          Demo mode: every result is a sample image. Nothing is generated from your photo.{" "}
          <Link href="/shoot" className="underline underline-offset-2">Use the real studio</Link>
        </div>
      )}

      <main className="mx-auto w-full max-w-[1120px] flex-1 px-5 pb-40 pt-8 md:px-8 md:pt-12">
        {step === 0 && (
          <UploadStep
            category={category}
            setCategory={setCategory}
            dragging={dragging}
            setDragging={setDragging}
            onPick={() => fileRef.current?.click()}
            onFile={handleFile}
            error={uploadError}
          />
        )}

        {step === 1 && (
          !ready ? (
            <ModelSkeleton preview={preview} check={check} onRetry={restart} onRetryAnalysis={retryAnalysis} />
          ) : (
            <>
              <Heading title="Who should wear it?" text="Pick a model and skin tone. Every model is generated fresh, never a real person." />
              <div className="grid gap-10 lg:grid-cols-[260px_minmax(0,1fr)] lg:gap-14">
                <GarmentCard preview={preview} warnings={check.warnings} />
                <div>
                  <Section title="Model">
                    <div className="grid max-w-[520px] grid-cols-2 gap-3 md:gap-4">
                      {GENDERS.map((g) => (
                        <Tile key={g.id} image={g.image} label={g.label} selected={gender === g.id} onClick={() => setGender(g.id)} ratio="4/5" />
                      ))}
                    </div>
                  </Section>
                  <Section title="Skin tone" hint={gender ? undefined : "Choose a model first"}>
                    <div className={cx("grid grid-cols-3 gap-3 sm:grid-cols-6", !gender && "pointer-events-none opacity-35")} aria-disabled={!gender}>
                      {TONES.map((t) => (
                        <Tile
                          key={t.id}
                          image={TONE_IMAGES[gender ?? "woman"][t.id]}
                          swatch={t.swatch}
                          label={t.label}
                          ratio="3/4"
                          position="center 15%"
                          selected={tone === t.id}
                          onClick={() => setTone(t.id)}
                        />
                      ))}
                    </div>
                  </Section>
                </div>
              </div>
            </>
          )
        )}

        {step === 2 && (
          <>
            <Heading title="Set the scene" text="Choose where it's shot, the light and the camera angle. Every option comes from the ShowPic library." />
            <Section title="Situation" action={<Segmented label="Scene type" options={SCENE_GROUPS} value={group} onChange={setGroup} />}>
              <div className="grid grid-cols-2 gap-x-3 gap-y-5 sm:grid-cols-3 md:gap-x-4 lg:grid-cols-5">
                {SITUATIONS.filter((s) => group === "all" || s.group === group).map((s) => (
                  <Tile
                    key={s.id}
                    image={s.image}
                    label={s.label}
                    sub={`${s.credits} credit${s.credits > 1 ? "s" : ""} / photo`}
                    selected={situationId === s.id}
                    onClick={() => setSituationId(s.id)}
                  />
                ))}
              </div>
            </Section>
            <Section title="Lighting" hint="Match scene keeps the light of the situation">
              <Rail>
                {LIGHTS.map((l) => (
                  <Tile key={l.id} className="w-[128px] shrink-0 md:w-auto" image={l.image ?? situation?.image ?? null} label={l.label} ratio="3/4" selected={light === l.id} onClick={() => setLight(l.id)} />
                ))}
              </Rail>
            </Section>
            <Section title="Camera angle">
              <Rail>
                {CAMERA_ANGLES.map((c) => (
                  <Tile key={c.id} className="w-[128px] shrink-0 md:w-auto" image={c.image ?? situation?.image ?? null} label={c.label} ratio="3/4" selected={camera === c.id} onClick={() => setCamera(c.id)} />
                ))}
              </Rail>
            </Section>
            <Section title="How many photos?">
              <Segmented label="Number of photos" options={PHOTO_COUNTS.map((n) => ({ id: n as number, label: String(n) }))} value={count} onChange={setCount} />
            </Section>
          </>
        )}

        {step === 3 && (
          <ResultStep
            starting={starting}
            startError={startError}
            shoot={shoot.data}
            shootError={shoot.error}
            count={count}
            summary={summary}
            onRetry={generate}
            demo={demo}
          />
        )}
      </main>

      <input ref={fileRef} type="file" accept={ACCEPTED_TYPES.join(",")} className="hidden"
        onChange={(e) => { const f = e.target.files?.[0]; if (f) handleFile(f); e.target.value = ""; }} />

      {step > 0 && (
        <BottomBar>
          <div className="flex min-w-0 flex-1 items-center gap-3">
            {preview && !(demo && step === 3) && (
              <span className="relative hidden h-12 w-12 shrink-0 overflow-hidden rounded-xl bg-[#F3F3F1] sm:block">
                <Image src={preview} alt="" fill sizes="48px" className="object-contain" />
              </span>
            )}
            <div className="min-w-0">
              <p className="truncate text-[14px] font-semibold">{step === 3 ? (demo ? "Sample photoshoot" : "Your photoshoot") : apparel?.name ?? "Your garment"}</p>
              <p className="truncate text-[12.5px] text-[#8A8A86]">
                {lowCredits && step === 2 ? (
                  <>Needs {cost} credits, you have {credits.data}. <Link href="/credits" className="font-semibold text-[var(--accent)] underline-offset-2 hover:underline">Get credits</Link></>
                ) : summary || "Make your choices to continue"}
              </p>
            </div>
          </div>
          {step === 1 && <button type="button" disabled={!canContinue} onClick={() => setStep(2)} className={solidBtn}>Continue <ArrowRight size={16} aria-hidden /></button>}
          {step === 2 && (
            <button type="button" disabled={!canContinue} onClick={generate} className={solidBtn}>
              {demo ? "Show samples" : <>Generate<span className="hidden sm:inline"> · {cost} credit{cost > 1 ? "s" : ""}</span></>}
            </button>
          )}
          {step === 3 && (
            <>
              <button type="button" onClick={() => setStep(2)} disabled={starting} className={cx(ghostBtn, "hidden sm:inline-flex")}>Change scene</button>
              <button type="button" onClick={restart} className={solidBtn}><RotateCcw size={16} aria-hidden /> New shoot</button>
            </>
          )}
        </BottomBar>
      )}
    </div>
  );
}

/* ------------------------------------------------------------------ session gate */

/** Shown instead of the studio when there is no valid session. Never falls back to sample results: the demo is a
 * separate, clearly labelled choice. */
function SessionGate({ status, next }: { status: "loading" | "unauthenticated" | "expired"; next: string }) {
  if (status === "loading") {
    return (
      <div className="flex min-h-[100dvh] items-center justify-center bg-white" aria-busy="true">
        <Loader2 className="animate-spin text-[#8A8A86]" aria-label="Loading" />
      </div>
    );
  }
  const expired = status === "expired";
  return (
    <div className="flex min-h-[100dvh] items-center justify-center bg-white px-6 font-jakarta text-[#0A0A0A]">
      <div className="w-full max-w-md text-center" role={expired ? "alert" : undefined}>
        <h1 className="text-[28px] font-bold tracking-tight">{expired ? "Your session expired" : "Sign in to start a shoot"}</h1>
        <p className="mt-3 text-[15px] text-[#5C5C58]">
          {expired
            ? "Sign in again to continue. Nothing was generated or charged while you were signed out."
            : "Your photos are generated from your own garment, so the studio needs your account."}
        </p>
        <div className="mt-8 flex flex-col items-center gap-3">
          <Link href={loginHref(next, expired)} className={solidBtn}>Sign in{expired ? " again" : ""}</Link>
          {!expired && <Link href={`/signup?next=${encodeURIComponent(next)}`} className={ghostBtn}>Create an account</Link>}
          <Link href="/shoot?demo=1" className="mt-2 text-[13.5px] font-semibold text-[#5C5C58] underline underline-offset-4">
            Or try the demo with sample images
          </Link>
        </div>
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ chrome */

function TopBar({ step, onBack, credits, demo }: { step: Step; onBack?: () => void; credits?: number; demo: boolean }) {
  return (
    <header className="sticky top-0 z-30 bg-white/90 pt-[env(safe-area-inset-top)] backdrop-blur-md">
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
          {STEPS.map((label, i) => (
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
              {i < STEPS.length - 1 && <span aria-hidden className={cx("h-px w-3 md:w-6", i < step ? "bg-[#0A0A0A]" : "bg-[#E2E2DE]")} />}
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
        <div className="h-full bg-[var(--accent)] transition-[width] duration-500 ease-out" style={{ width: `${((step + 1) / STEPS.length) * 100}%` }} />
      </div>
    </header>
  );
}

function BottomBar({ children }: { children: React.ReactNode }) {
  return (
    <div className="fixed inset-x-0 bottom-0 z-30 bg-white/95 pb-[env(safe-area-inset-bottom)] shadow-[0_-12px_32px_rgba(0,0,0,0.06)] backdrop-blur-md">
      <div className="mx-auto flex w-full max-w-[1120px] items-center gap-3 px-5 py-3 md:px-8 md:py-4">{children}</div>
    </div>
  );
}

/* ------------------------------------------------------------------ steps */

function UploadStep({ category, setCategory, dragging, setDragging, onPick, onFile, error }: {
  category: ApparelCategory; setCategory: (c: ApparelCategory) => void; dragging: boolean; setDragging: (d: boolean) => void;
  onPick: () => void; onFile: (f: File) => void; error: string | null;
}) {
  return (
    <>
      <Heading title="Upload your garment" text="Snap it lying on the floor, on a bed or on a hanger. We'll put it on a model in the next steps." />
      <div className="grid gap-10 lg:grid-cols-[minmax(0,1fr)_300px] lg:gap-14">
        <div>
          <p className="mb-3 text-[13px] font-semibold text-[#6B6B6B]">What is it?</p>
          <Segmented label="Garment type" options={CATEGORIES.map((c) => ({ id: c, label: c }))} value={category} onChange={setCategory} />
          <button
            type="button"
            onClick={onPick}
            onDragOver={(e) => { e.preventDefault(); setDragging(true); }}
            onDragLeave={() => setDragging(false)}
            onDrop={(e) => { e.preventDefault(); setDragging(false); const f = e.dataTransfer.files[0]; if (f) onFile(f); }}
            className={cx(
              "mt-5 flex aspect-[4/3] w-full flex-col items-center justify-center gap-4 rounded-[28px] px-6 text-center transition-colors sm:aspect-[16/9]",
              dragging ? "bg-[#ECECE8]" : "bg-[#F5F5F3] hover:bg-[#F0F0ED]",
            )}
          >
            <span className="flex h-16 w-16 items-center justify-center rounded-full bg-[#0A0A0A] text-white">
              <ImagePlus size={26} aria-hidden />
            </span>
            <span>
              <span className="block text-[18px] font-semibold">{dragging ? "Drop to upload" : "Drop a photo or browse"}</span>
              <span className="mt-1 block text-[13px] text-[#8A8A86]">JPG, PNG or WebP · up to {MAX_UPLOAD_MB} MB</span>
            </span>
          </button>
          {error && <div className="mt-4"><Problem text={error} /></div>}
        </div>
        <aside>
          <p className="mb-3 text-[13px] font-semibold text-[#6B6B6B]">Photos that work well</p>
          <ul className="grid grid-cols-3 gap-3 lg:grid-cols-1">
            {UPLOAD_EXAMPLES.map((ex) => (
              <li key={ex.label} className="flex flex-col gap-2 lg:flex-row lg:items-center lg:gap-4">
                <span className="relative block aspect-square w-full overflow-hidden rounded-[16px] bg-[#F3F3F1] lg:w-20 lg:shrink-0">
                  <Image src={ex.image} alt="" fill sizes="120px" className="object-cover" />
                </span>
                <span className="text-[13px] font-medium text-[#3A3A3A]">{ex.label}</span>
              </li>
            ))}
          </ul>
          <p className="mt-5 text-[13px] leading-relaxed text-[#8A8A86]">Lay it flat, show the whole piece and keep prints facing the camera.</p>
        </aside>
      </div>
    </>
  );
}

function GarmentCard({ preview, warnings }: { preview: string | null; warnings: string[] }) {
  return (
    <aside className="lg:sticky lg:top-28 lg:self-start">
      <div className="relative aspect-[4/5] w-full max-w-[260px] overflow-hidden rounded-[22px] bg-[#F3F3F1]">
        {preview && <Image src={preview} alt="Your garment" fill sizes="260px" className="object-contain p-4" />}
        <span className="absolute left-3 top-3 flex items-center gap-1.5 rounded-full bg-white px-3 py-1 text-[12px] font-semibold">
          <span aria-hidden className="h-1.5 w-1.5 rounded-full bg-[var(--accent)]" /> Garment ready
        </span>
      </div>
      {warnings.length > 0 && (
        <p className="mt-3 max-w-[260px] text-[12.5px] text-[#8A8A86]">Heads up: {warnings.join(", ").replaceAll("_", " ")}</p>
      )}
    </aside>
  );
}

/** Shown in place of the model screen while the upload and garment check run. */
function ModelSkeleton({ preview, check, onRetry, onRetryAnalysis }: {
  preview: string | null; check: ApparelCheck | null; onRetry: () => void; onRetryAnalysis: () => void;
}) {
  if (check?.status === "analysis_failed" || check?.status === "timed_out") {
    const timedOut = check.status === "timed_out";
    return (
      <>
        <Heading
          title={timedOut ? "This is taking longer than usual" : "Garment analysis couldn't finish"}
          text={timedOut ? "We're still reading your garment. You can keep waiting or try another photo." : "Something went wrong on our side while reading your garment. Nothing was charged."}
        />
        <Problem
          text={timedOut ? "Still working on it." : "Try again, or upload another photo."}
          action={
            <span className="flex flex-wrap gap-2">
              <button type="button" onClick={onRetryAnalysis} className={solidBtn}>{timedOut ? "Keep waiting" : "Try again"}</button>
              <button type="button" onClick={onRetry} className={ghostBtn}>Upload another photo</button>
            </span>
          }
        />
      </>
    );
  }
  if (check?.status === "rejected") {
    return (
      <>
        <Heading title="Let's try another photo" text="We couldn't read this garment clearly enough to put it on a model." />
        <Problem
          text={check.issues.length ? check.issues.join(", ").replaceAll("_", " ") : "The photo didn't pass our checks."}
          action={<button type="button" onClick={onRetry} className={solidBtn}>Upload another photo</button>}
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
            <Loader2 size={13} className="animate-spin" aria-hidden /> Reading your garment…
          </span>
        </div>
        <div>
          <div className="sk mb-4 h-5 w-20 rounded-md" />
          <div className="grid max-w-[520px] grid-cols-2 gap-3 md:gap-4">
            {[0, 1].map((i) => <div key={i} className="sk aspect-[4/5] rounded-[18px]" />)}
          </div>
          <div className="sk mb-4 mt-10 h-5 w-24 rounded-md" />
          <div className="grid grid-cols-3 gap-3 sm:grid-cols-6">
            {Array.from({ length: 6 }, (_, i) => <div key={i} className="sk aspect-[3/4] rounded-[18px]" />)}
          </div>
        </div>
      </div>
    </div>
  );
}

function ResultStep({ starting, startError, shoot, shootError, count, summary, onRetry, demo }: {
  starting: boolean; startError: string | null; shoot?: Awaited<ReturnType<typeof getShoot>>; shootError: unknown;
  count: number; summary: string; onRetry: () => void; demo: boolean;
}) {
  const done = shoot?.status === "done";
  const failed = shoot?.status === "failed";
  const working = !startError && !failed && !shootError && !done;
  const n = shoot?.shots ?? count;
  return (
    <>
      <Heading
        title={
          demo ? (done ? "Sample photos" : "Loading sample photos")
          : done ? "Your photos are ready" : failed || startError ? "Something went wrong" : "Shooting your photos"
        }
        text={
          demo ? "These are sample images from our gallery. They were not generated from your garment. Sign in to shoot your own."
          : done ? "Tap a photo to open it, edit or download." : summary || "This usually takes under a minute."
        }
      />
      {startError && <Problem text={startError} action={<button type="button" onClick={onRetry} className={solidBtn}>Try again</button>} />}
      {failed && <Problem text={shoot?.error || "The shoot failed. Your credits were returned."} action={<button type="button" onClick={onRetry} className={solidBtn}>Try again</button>} />}
      {!!shootError && <Problem text={shootError instanceof Error ? shootError.message : "Could not load the shoot."} />}

      {working && (
        <div aria-busy="true" className="grid grid-cols-2 gap-3 md:grid-cols-4 md:gap-4">
          {Array.from({ length: n }, (_, i) => (
            <div key={i} className="sk relative aspect-[3/4] rounded-[20px]">
              <span className="absolute bottom-3 left-3 flex items-center gap-1.5 rounded-full bg-white/90 px-2.5 py-1 text-[11.5px] font-semibold">
                <Loader2 size={12} className="animate-spin" aria-hidden /> {starting ? "Starting" : `Photo ${i + 1}`}
              </span>
            </div>
          ))}
        </div>
      )}

      {done && shoot && (
        shoot.images.length === 0 ? (
          <Problem text="No photo passed our quality checks. Try again with a different scene." action={<button type="button" onClick={onRetry} className={solidBtn}>Try again</button>} />
        ) : (
          <>
            <div className="grid grid-cols-2 gap-3 md:grid-cols-4 md:gap-4">
              {shoot.images.map((im, i) => (
                <Link key={im.id} href={`/looks/${shoot.id}?image=${im.id}`} aria-label={`Open photo ${i + 1}`}
                  className="group relative block aspect-[3/4] overflow-hidden rounded-[20px] bg-[#F3F3F1]">
                  <Image src={im.url} alt={demo ? `Sample photo ${i + 1}` : `Photo ${i + 1}`} fill sizes="(max-width: 768px) 50vw, 280px" className="object-cover transition-transform duration-500 group-hover:scale-[1.03]" />
                  {demo && (
                    <span className="absolute left-3 top-3 rounded-full bg-black/70 px-2.5 py-1 text-[11px] font-bold uppercase tracking-wide text-white">Sample</span>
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
