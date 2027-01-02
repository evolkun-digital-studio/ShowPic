"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Check, X } from "lucide-react";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { GarmentDetail, useGarment } from "@/components/workspace/GarmentDetail";
import { GenerationLoading } from "@/components/GenerationLoading";
import { GarmentUpload, type GarmentType } from "@/components/workspace/GarmentUpload";
import { EmptyState, FramedImage, LoadingCards, ReferenceImage, useGarments, useLibrary, WorkspaceError, WorkspaceHeading } from "@/components/workspace/Workspace";
import { PHOTO_COUNTS, referencePreset } from "@/config/shoot-flow";
import { api, newIdempotencyKey, type Apparel } from "@/lib/api";
import { scanCheck } from "@/lib/garment-scan";
import { lockedShootBody } from "@/lib/locked-shoot";
import { BOTTOM_TYPES, isBottomGarment, isTopGarment } from "@/lib/outfit";
import { shootHref } from "@/lib/workspace";

const SAVED_PREVIEW = 6;
const BOTTOM_UPLOAD_TYPES: GarmentType[] = BOTTOM_TYPES.map((t) => ({ label: t.id, backend: t.backend }));

export function ShootFlow() {
  const search = useSearchParams();
  const router = useRouter();
  const qc = useQueryClient();
  const garmentId = search.get("garment");
  const referenceId = search.get("reference");
  const bottomId = search.get("bottom");
  const [count, setCount] = useState<number>(1);
  const [onlyFits, setOnlyFits] = useState(false);
  const attempt = useRef<{ payload: string; key: string } | null>(null);

  const garments = useGarments();
  const garment = useGarment(garmentId);
  const bottom = useGarment(bottomId);
  const ready = !!garment.data && scanCheck(garment.data).status === "ready";
  // The bottom can be added at any point, before or after the top. It is used only when the top is a top or
  // jacket (shown as a note otherwise), and it may be added while either garment's check is still running.
  const withBottom = isTopGarment(garment.data?.category);
  const bottomRefused = !!garment.data && !withBottom;
  const bottomState = !bottomId ? "none" : !bottom.data ? "loading" : scanCheck(bottom.data).status;
  const bottomOk = bottomState === "none" || bottomState === "ready";
  const sendBottom = withBottom && bottomState === "ready" ? bottomId : null;

  const library = useLibrary();
  const presets = useQuery({ queryKey: ["presets"], queryFn: api.presets });
  const credits = useQuery({ queryKey: ["credits"], queryFn: api.credits });
  const compatibility = useQuery({
    queryKey: ["reference-compatibility", garmentId, sendBottom],
    queryFn: () => api.referenceCompatibility(garmentId!, sendBottom),
    enabled: ready && (!withBottom || bottomOk),
    staleTime: 30_000,
  });
  const verdictFor = (id: string) => compatibility.data?.find((item) => item.style_id === id);
  const reference = library.data?.find((entry) => entry.id === referenceId);
  const verdict = referenceId ? verdictFor(referenceId) : undefined;
  const preset = reference && referencePreset(presets.data ?? [], reference.id);
  const cost = preset ? preset.credits_per_image * count : undefined;
  const low = credits.data !== undefined && cost !== undefined && credits.data.balance < cost;
  const valid = ready && (!withBottom || bottomOk) && !(bottomRefused && bottomId) && !!reference && verdict?.compatible === true && !!preset &&
    !compatibility.isError && !library.isError && !presets.isError && !credits.isError && credits.data !== undefined && !low;

  const submit = useMutation({
    mutationFn: () => {
      if (!valid || !garmentId || !reference || !preset) throw new Error("Choose a ready garment and compatible model.");
      const body = lockedShootBody({ apparelId: garmentId, styleId: reference.id, presetId: preset.id, shots: count, bottomApparelId: sendBottom });
      const payload = JSON.stringify(body);
      if (attempt.current?.payload !== payload) attempt.current = { payload, key: newIdempotencyKey() };
      return api.createShoot(body, attempt.current.key);
    },
    onSuccess: (shoot) => {
      qc.setQueryData(["shoot", shoot.id], shoot);
      void qc.invalidateQueries({ queryKey: ["shoots"] });
      void qc.invalidateQueries({ queryKey: ["credits"] });
    },
  });
  const id = submit.data?.id;
  useEffect(() => { if (id) router.replace(`/shoots/${id}`); }, [id, router]);
  const starting = submit.isPending || submit.isSuccess;

  const go = (g: string | null, r: string | null, b: string | null) =>
    window.history.replaceState(null, "", shootHref(g ?? undefined, r ?? undefined, b ?? undefined));
  const tops = garments.data?.filter((g) => !isBottomGarment(g.category)) ?? [];
  const bottoms = garments.data?.filter((g) => isBottomGarment(g.category)) ?? [];

  const fits = library.data?.filter((e) => verdictFor(e.id)?.compatible).length ?? 0;
  const shown = library.data?.filter((e) => !onlyFits || !compatibility.data || verdictFor(e.id)?.compatible || e.id === referenceId) ?? [];

  const blocker = !garmentId ? "Choose a garment to start."
    : !ready ? "Waiting for the garment check."
      : bottomRefused && bottomId ? "Remove the bottom: it can't be worn with this garment."
      : withBottom && !bottomOk ? (bottomState === "rejected" ? "Remove or replace the bottom to continue." : "Waiting for the bottom check.")
        : !referenceId ? "Pick a reference photo."
          : verdict && !verdict.compatible ? "This photo doesn't fit the outfit. Pick another."
            : low ? "Not enough credits." : null;

  const generate = (
    <div className="sf-generate">
      <div className="sf-count">
        <span id="sf-count-label">Photos</span>
        <div role="group" aria-labelledby="sf-count-label" className="sf-seg">
          {PHOTO_COUNTS.map((n) => <button key={n} type="button" aria-pressed={n === count} onClick={() => setCount(n)}>{n}</button>)}
        </div>
      </div>
      <button className="dc-primary sf-go" type="button" disabled={!valid || starting} onClick={() => submit.mutate()}>
        {starting ? "Starting photoshoot…" : cost === undefined ? "Generate" : `Generate · ${cost} ${cost === 1 ? "credit" : "credits"}`}
      </button>
      {blocker && !starting && <p className="sf-note" role="status">{blocker}</p>}
      {low && <p className="sf-note"><Link href="/credits" className="underline">Get credits</Link> · you have {credits.data?.balance}</p>}
      {credits.isError && <WorkspaceError retry={credits.refetch}>Could not load credits.</WorkspaceError>}
      {presets.isError && <WorkspaceError retry={presets.refetch}>Could not load generation pricing.</WorkspaceError>}
      {reference && presets.isSuccess && !preset && <WorkspaceError>Generation pricing is unavailable for this reference.</WorkspaceError>}
      {submit.isError && <WorkspaceError>{submit.error.message}</WorkspaceError>}
    </div>
  );

  return <>
    <WorkspaceHeading title="Create photoshoot" description="Build the outfit, pick a photo from the library. Only the clothes change: model, pose and light stay as shot."
      action={!starting && <Link href="/shoot/model" className="dc-secondary">Choose a model instead</Link>} />

    {starting && <section className="dc-section" aria-label="Photos">
      <p role="status" className="sr-only">Starting photoshoot</p>
      <div className="dc-output-grid">
        {Array.from({ length: count }, (_, i) => <div key={i} className="dc-card content-surface"><div className="dc-output-image relative aspect-[4/5]"><GenerationLoading active reference={reference} /></div></div>)}
      </div>
    </section>}

    <fieldset disabled={starting} hidden={starting} className="sf min-w-0">
      <aside className="sf-panel" aria-label="Outfit">
        <Step n="01" title="Garment" done={ready}>
          <GarmentSlot
            id={garmentId} query={garment} library={tops} libraryError={garments.isError} retryLibrary={garments.refetch}
            emptyText="Upload the piece you want to shoot."
            onChoose={(g) => go(g, referenceId, null)}
            onClear={() => go(null, referenceId, null)}
          />
        </Step>

        <Step n="02" title="Bottom" optional done={withBottom && bottomState === "ready"}>
          {bottomRefused ? <p className="sf-muted">
            A bottom can only be worn with a top, shirt, knit or jacket, not with {garment.data?.category === "other" ? "this garment" : `a ${garment.data?.category}`}.
            {bottomId && <> <button type="button" className="sf-clear" onClick={() => go(garmentId, referenceId, null)}>Remove bottom</button></>}
          </p> : (
            <GarmentSlot
              id={bottomId} query={bottom} library={bottoms} libraryError={garments.isError} retryLibrary={garments.refetch}
              emptyText="Add the trousers, jeans or skirt worn with your top. Both are changed on the photo."
              uploadTypes={BOTTOM_UPLOAD_TYPES} uploadTypeLabel="What kind of bottom?" uploadLabel="Add bottom"
              onChoose={(b) => go(garmentId, referenceId, b)}
              onClear={() => go(garmentId, referenceId, null)}
              clearLabel="Remove bottom"
            />
          )}
        </Step>

        <div className="sf-panel-generate">{generate}</div>
      </aside>

      <section className="sf-refs" aria-labelledby="sf-refs-title">
        <div className="sf-refs-head">
          <div>
            <h2 id="sf-refs-title"><span className="sf-num">03</span> Reference photo</h2>
            <p role="status">
              {!ready ? "Choose a garment to see which photos fit it."
                : compatibility.isPending ? "Checking which photos fit…"
                  : compatibility.data ? `${fits} of ${library.data?.length ?? 0} photos fit this ${sendBottom ? "outfit" : "garment"}.` : ""}
            </p>
          </div>
          {compatibility.data && (
            <div role="group" aria-label="Show" className="sf-seg">
              <button type="button" aria-pressed={onlyFits} onClick={() => setOnlyFits(true)}>Fits</button>
              <button type="button" aria-pressed={!onlyFits} onClick={() => setOnlyFits(false)}>All</button>
            </div>
          )}
        </div>
        {referenceId && !reference && library.isSuccess && <WorkspaceError>The selected reference is unavailable. Choose another photo.</WorkspaceError>}
        {compatibility.isError && <WorkspaceError retry={compatibility.refetch}>Could not check which photos fit.</WorkspaceError>}
        {library.isPending ? <LoadingCards label="Loading reference photos" /> : library.isError ? <WorkspaceError retry={library.refetch}>Could not load the reference library.</WorkspaceError> :
          !library.data.length ? <EmptyState title="No reference photos available" /> : (
            <div className="sf-grid">
              {shown.map((entry) => {
                const result = verdictFor(entry.id);
                const selected = entry.id === referenceId;
                const refused = ready && result?.compatible === false;
                return <button key={entry.id} type="button" aria-pressed={selected} disabled={refused && !selected} className="sf-ref"
                  onClick={() => go(garmentId, entry.id, bottomId)}>
                  <ReferenceImage entry={entry} />
                  {selected && <span className="sf-ref-check" aria-hidden><Check size={14} strokeWidth={3} /></span>}
                  <span className="sf-ref-body">
                    <span className="sf-ref-name">{entry.name}</span>
                    {ready && <span className="sf-ref-fit">{result?.compatible ? "Fits" : result ? result.message || "Doesn't fit" : compatibility.isError ? "Fit unknown" : "Checking…"}</span>}
                  </span>
                </button>;
              })}
            </div>
          )}
      </section>

      <div className="sf-mobile-bar">{generate}</div>
    </fieldset>
  </>;
}

function Step({ n, title, optional, done, children }: { n: string; title: string; optional?: boolean; done?: boolean; children: ReactNode }) {
  return (
    <section className="sf-step" data-done={done || undefined}>
      <h2><span className="sf-num">{done ? <Check size={15} strokeWidth={3} aria-label="Done" /> : n}</span> {title}{optional && <small>optional</small>}</h2>
      {children}
    </section>
  );
}

/** One garment in the outfit: chosen (its check and details), or a pick from the library / an upload. */
function GarmentSlot({ id, query, library, libraryError, retryLibrary, emptyText, uploadTypes, uploadTypeLabel, uploadLabel, onChoose, onClear, clearLabel = "Change" }: {
  id: string | null;
  query: ReturnType<typeof useGarment>;
  library: Apparel[];
  libraryError: boolean;
  retryLibrary: () => void;
  emptyText: string;
  uploadTypes?: GarmentType[];
  uploadTypeLabel?: string;
  uploadLabel?: string;
  onChoose: (id: string) => void;
  onClear: () => void;
  clearLabel?: string;
}) {
  const [browse, setBrowse] = useState(false);
  const [all, setAll] = useState(false);
  if (id) {
    return <div className="sf-chosen">
      {query.isPending ? <LoadingCards label="Loading garment" /> : query.isError
        ? <WorkspaceError retry={query.refetch}>{query.error.message}</WorkspaceError>
        : <GarmentDetail key={id} garment={query.data} />}
      <button type="button" className="sf-clear" onClick={onClear}>{clearLabel === "Change" ? null : <X size={14} aria-hidden />}{clearLabel}</button>
    </div>;
  }
  // Upload first. Saved garments only on request, newest first, ready ones only (a rejected one can't be used),
  // in a wrapping grid: no sideways scrolling.
  const saved = library.filter((g) => scanCheck(g).status === "ready")
    .sort((a, b) => b.created_at.localeCompare(a.created_at));
  const visible = all ? saved : saved.slice(0, SAVED_PREVIEW);
  return <div className="sf-pick">
    <p>{emptyText}</p>
    {browse ? <>
      <div className="sf-saved-head">
        <span>Your garments</span>
        <button type="button" className="sf-clear" onClick={() => { setBrowse(false); setAll(false); }}>Upload a new one instead</button>
      </div>
      <div className="sf-saved">
        {visible.map((g) => <button key={g.id} type="button" className="sf-pick-item" onClick={() => onChoose(g.id)} title={g.name}>
          <FramedImage src={g.image_url} alt="" />
          <span>{g.name}</span>
        </button>)}
      </div>
      {saved.length > SAVED_PREVIEW && <button type="button" className="sf-clear" onClick={() => setAll(!all)}>
        {all ? "Show fewer" : `Show all ${saved.length}`}</button>}
    </> : <>
      <GarmentUpload types={uploadTypes} typeLabel={uploadTypeLabel} submitLabel={uploadLabel ? `${uploadLabel} and analyse` : undefined}
        onUploaded={(g) => onChoose(g.id)} />
      {libraryError && <WorkspaceError retry={retryLibrary}>Could not load your garments.</WorkspaceError>}
      {saved.length > 0 && <button type="button" className="sf-use-saved" onClick={() => setBrowse(true)}>
        <span className="sf-use-saved-thumbs" aria-hidden>
          {saved.slice(0, 3).map((g) => <FramedImage key={g.id} src={g.image_url} alt="" />)}
        </span>
        <span>Use a saved garment <small>{saved.length} ready</small></span>
      </button>}
    </>}
  </div>;
}
