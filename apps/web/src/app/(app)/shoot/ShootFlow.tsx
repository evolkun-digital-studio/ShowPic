"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Check } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { GarmentDetail, useGarment } from "@/components/workspace/GarmentDetail";
import { GenerationLoading } from "@/components/GenerationLoading";
import { GarmentUpload } from "@/components/workspace/GarmentUpload";
import { EmptyState, LoadingCards, ReferenceImage, useGarments, useLibrary, WorkspaceError, WorkspaceHeading, WorkspaceSection } from "@/components/workspace/Workspace";
import { PHOTO_COUNTS, referencePreset } from "@/config/shoot-flow";
import { api, newIdempotencyKey } from "@/lib/api";
import { scanCheck } from "@/lib/garment-scan";
import { lockedShootBody } from "@/lib/locked-shoot";
import { shootHref } from "@/lib/workspace";

export function ShootFlow() {
  const search = useSearchParams();
  const router = useRouter();
  const qc = useQueryClient();
  const garmentId = search.get("garment");
  const referenceId = search.get("reference");
  const [count, setCount] = useState<number>(1);
  const [upload, setUpload] = useState(false);
  const attempt = useRef<{ payload: string; key: string } | null>(null);
  const garments = useGarments();
  const garment = useGarment(garmentId);
  const ready = !!garment.data && scanCheck(garment.data).status === "ready";
  const library = useLibrary();
  const presets = useQuery({ queryKey: ["presets"], queryFn: api.presets });
  const credits = useQuery({ queryKey: ["credits"], queryFn: api.credits });
  const compatibility = useQuery({
    queryKey: ["reference-compatibility", garmentId],
    queryFn: () => api.referenceCompatibility(garmentId!),
    enabled: ready,
    staleTime: 30_000,
  });
  const reference = library.data?.find((entry) => entry.id === referenceId);
  const verdict = compatibility.data?.find((item) => item.style_id === referenceId);
  const preset = reference && referencePreset(presets.data ?? [], reference.id);
  const cost = preset ? preset.credits_per_image * count : undefined;
  const low = credits.data !== undefined && cost !== undefined && credits.data.balance < cost;
  const valid = ready && !!reference && verdict?.compatible === true && !!preset &&
    !compatibility.isError && !library.isError && !presets.isError && !credits.isError && credits.data !== undefined && !low;
  const submit = useMutation({
    mutationFn: () => {
      if (!valid || !garmentId || !reference || !preset) throw new Error("Choose a ready garment and compatible model.");
      const body = lockedShootBody({ apparelId: garmentId, styleId: reference.id, presetId: preset.id, shots: count });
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

  function chooseGarment(id: string) {
    setUpload(false);
    window.history.replaceState(null, "", shootHref(id || undefined, referenceId ?? undefined));
  }

  return <>
    <WorkspaceHeading title="Create photoshoot" description="Choose a garment and a compatible Drapecam model reference."
      action={!starting && <Link href="/shoot/model" className="dc-secondary">Choose a model</Link>} />
    {starting && <WorkspaceSection title="Photos">
      <p role="status" className="sr-only">Starting photoshoot</p>
      <div className="dc-output-grid">
        {Array.from({ length: count }, (_, i) => <div key={i} className="dc-card content-surface"><div className="dc-output-image relative aspect-[4/5]"><GenerationLoading active reference={reference} /></div></div>)}
      </div>
    </WorkspaceSection>}
    <fieldset disabled={starting} hidden={starting} className="min-w-0">
      <WorkspaceSection title="Garment">
        <div className="mb-3 flex flex-wrap items-center gap-3">
          {garments.data && garments.data.length > 0 && (
            <label className="grid min-w-0 gap-1 text-sm">From your garment library
              <select className="min-h-11 max-w-full rounded-lg border border-line bg-white px-3" value={garmentId ?? ""} onChange={(e) => chooseGarment(e.target.value)}>
                <option value="">Choose garment</option>
                {garments.data.map((g) => <option key={g.id} value={g.id}>{g.name}</option>)}
              </select>
            </label>
          )}
          <button type="button" className="dc-secondary self-end" aria-expanded={upload} onClick={() => setUpload(!upload)}>{upload ? "Close upload" : "Upload garment"}</button>
        </div>
        {garments.isError && <WorkspaceError retry={garments.refetch}>Could not load the garment library.</WorkspaceError>}
        {upload && <GarmentUpload onUploaded={(g) => chooseGarment(g.id)} />}
        {garmentId && !upload && (garment.isPending ? <LoadingCards label="Loading garment" /> : garment.isError ? <WorkspaceError retry={garment.refetch}>{garment.error.message}</WorkspaceError> : <GarmentDetail key={garmentId} garment={garment.data} />)}
      </WorkspaceSection>
      <WorkspaceSection title="Model reference">
        {reference && <p role="status" className="mb-3">{reference.name} · {verdict?.compatible ? "Compatible" : verdict ? verdict.message || "Incompatible with this garment" : ready ? "Checking compatibility…" : "Choose a garment to check compatibility"}</p>}
        {referenceId && !reference && library.isSuccess && <WorkspaceError>The selected reference is unavailable. Choose another model.</WorkspaceError>}
        {compatibility.isError && <WorkspaceError retry={compatibility.refetch}>Could not check compatibility.</WorkspaceError>}
        {library.isPending ? <LoadingCards label="Loading model references" /> : library.isError ? <WorkspaceError retry={library.refetch}>Could not load the model library.</WorkspaceError> :
          !library.data.length ? <EmptyState title="No model references available" /> : (
            <div className="dc-grid">
              {library.data.map((entry) => {
                const result = compatibility.data?.find((item) => item.style_id === entry.id);
                const selected = entry.id === referenceId;
                return <button key={entry.id} type="button" aria-pressed={selected} disabled={ready && result?.compatible === false && !selected} className="dc-card dc-picker content-surface"
                  onClick={() => window.history.replaceState(null, "", shootHref(garmentId ?? undefined, entry.id))}>
                  <ReferenceImage entry={entry} />
                  <div className="dc-card-body"><span className="flex items-start justify-between gap-1 font-semibold">{entry.name}{selected && <Check size={17} className="shrink-0" aria-hidden />}</span>
                    {ready && <p>{result?.compatible ? "Compatible" : result ? result.message || "Incompatible" : compatibility.isError ? "Compatibility unavailable" : "Checking compatibility…"}</p>}
                  </div>
                </button>;
              })}
            </div>
          )}
      </WorkspaceSection>
      <div className="dc-flow-footer mt-6 flex flex-wrap items-end justify-between gap-3 py-3">
        <div>
          <label className="flex items-center gap-2 text-sm font-semibold">Photos
            <select className="min-h-11 rounded-lg border border-line bg-white px-3" value={count} onChange={(e) => setCount(Number(e.target.value))}>
              {PHOTO_COUNTS.map((n) => <option key={n}>{n}</option>)}
            </select>
          </label>
          {low && <p className="mt-2 text-sm">Available balance is too low. <Link href="/credits" className="underline">View credits</Link></p>}
          {credits.isError && <WorkspaceError retry={credits.refetch}>Could not load credits.</WorkspaceError>}
          {presets.isError && <WorkspaceError retry={presets.refetch}>Could not load generation pricing.</WorkspaceError>}
          {reference && presets.isSuccess && !preset && <WorkspaceError>Generation pricing is unavailable for this reference.</WorkspaceError>}
          {submit.isError && <WorkspaceError>{submit.error.message}</WorkspaceError>}
        </div>
        <button className="dc-primary" type="button" disabled={!valid || starting} onClick={() => submit.mutate()}>
          {starting ? "Starting photoshoot…" : cost === undefined ? "Generate" : `Generate · ${cost} ${cost === 1 ? "credit" : "credits"}`}
        </button>
      </div>
    </fieldset>
  </>;
}
