"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Plus, X } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { ACCEPTED_TYPES, BACKEND_CATEGORY, CATEGORIES, CATEGORY_REQUIRED, MAX_UPLOAD_MB } from "@/config/studio";
import { api, uploadFiles, type Apparel } from "@/lib/api";
import { garmentUploadFiles } from "@/lib/workspace";
import { WorkspaceError } from "./Workspace";

type PhotoSide = "front" | "back";
export type GarmentType = { label: string; backend: string };

/** Every UI garment type with its back-end category. */
export const GARMENT_TYPES: GarmentType[] = CATEGORIES.map((c) => ({ label: c, backend: BACKEND_CATEGORY[c] }));

function usePreview(file?: File) {
  const url = useMemo(() => (file ? URL.createObjectURL(file) : null), [file]);
  useEffect(() => () => { if (url) URL.revokeObjectURL(url); }, [url]);
  return url;
}

function PhotoSlot({ side, file, disabled, onSelect, onRemove }: {
  side: PhotoSide; file?: File; disabled: boolean; onSelect: (file?: File) => void; onRemove: () => void;
}) {
  const input = useRef<HTMLInputElement>(null);
  const [over, setOver] = useState(false);
  const preview = usePreview(file);
  const label = side === "front" ? "Front" : "Back";
  return (
    <div className="gu-slot" data-over={over || undefined}
      onDragOver={(e) => { e.preventDefault(); if (!disabled) setOver(true); }}
      onDragLeave={() => setOver(false)}
      onDrop={(e) => { e.preventDefault(); setOver(false); if (!disabled) onSelect(e.dataTransfer.files[0]); }}>
      <input ref={input} type="file" aria-label={`${label} photo${side === "back" ? " (optional)" : ""}`} accept={ACCEPTED_TYPES.join(",")}
        disabled={disabled} hidden onChange={(e) => { onSelect(e.target.files?.[0]); e.target.value = ""; }} />
      {preview ? <>
        {/* eslint-disable-next-line @next/next/no-img-element -- an object URL cannot go through the optimizer */}
        <img src={preview} alt={`${label} of the garment`} />
        <span className="gu-slot-tag">{label}</span>
        <span className="gu-slot-actions">
          <button type="button" disabled={disabled} onClick={() => input.current?.click()}>Replace</button>
          <button type="button" disabled={disabled} onClick={onRemove} aria-label={`Remove the ${side} photo`}><X size={14} aria-hidden /></button>
        </span>
      </> : (
        <button type="button" className="gu-slot-empty" disabled={disabled} onClick={() => input.current?.click()}>
          <Plus size={18} aria-hidden />
          <strong>{label}</strong>
          <span>{side === "front" ? "Required" : "Optional, for shots from behind"}</span>
        </button>
      )}
    </div>
  );
}

/** Upload one garment (front, optional back) and create it. `types` limits the choice, e.g. to bottoms only. */
export function GarmentUpload({ onUploaded, onCancel, types = GARMENT_TYPES, typeLabel = "What is it?", submitLabel = "Upload and analyse" }: {
  onUploaded: (garment: Apparel) => void;
  onCancel?: () => void;
  types?: GarmentType[];
  typeLabel?: string;
  submitLabel?: string;
}) {
  const qc = useQueryClient();
  const [front, setFront] = useState<File>();
  const [back, setBack] = useState<File>();
  // No default: a garment sent as the wrong type is dressed as that type
  const [type, setType] = useState<GarmentType | null>(types.length === 1 ? types[0] : null);
  const [error, setError] = useState<string | null>(null);
  const upload = useMutation({
    mutationFn: async () => {
      if (!type) throw new Error(CATEGORY_REQUIRED);
      if (!front) throw new Error("Add a photo of the front.");
      const keys = await uploadFiles(garmentUploadFiles(front, back));
      return api.createApparel({ name: front.name.replace(/\.[^.]+$/, "") || type.label, category: type.backend, source_keys: keys });
    },
    onSuccess: (g) => {
      qc.setQueryData(["garment", g.id], g);
      void qc.invalidateQueries({ queryKey: ["Apparels"] });
      onUploaded(g);
    },
  });
  function select(side: PhotoSide, file?: File) {
    if (!file || upload.isPending) return;
    if (!ACCEPTED_TYPES.includes(file.type) || file.size > MAX_UPLOAD_MB * 1024 * 1024) {
      return setError(`Use a JPG, PNG or WebP photo up to ${MAX_UPLOAD_MB} MB.`);
    }
    setError(null);
    (side === "front" ? setFront : setBack)(file);
  }
  const busy = upload.isPending;
  return (
    <form className="gu" onSubmit={(e) => { e.preventDefault(); if (type && front && !busy) upload.mutate(); }}>
      <div>
        <p className="gu-label" id="gu-type">{typeLabel}</p>
        <div role="group" aria-labelledby="gu-type" className="gu-types">
          {types.map((t) => (
            <button key={t.backend + t.label} type="button" aria-pressed={type?.label === t.label} disabled={busy}
              onClick={() => setType(t)}>{t.label}</button>
          ))}
        </div>
      </div>
      <div className="gu-slots">
        <PhotoSlot side="front" file={front} disabled={busy} onSelect={(f) => select("front", f)} onRemove={() => { setFront(undefined); setBack(undefined); }} />
        <PhotoSlot side="back" file={back} disabled={busy || !front} onSelect={(f) => select("back", f)} onRemove={() => setBack(undefined)} />
      </div>
      <p className="gu-hint">Lay it flat or hang it, show the whole piece. JPG, PNG or WebP up to {MAX_UPLOAD_MB} MB.</p>
      {(error || upload.isError) && <WorkspaceError>{error || upload.error?.message}</WorkspaceError>}
      <div className="gu-actions">
        <button type="submit" className="dc-primary" disabled={!type || !front || busy}>{busy ? "Uploading…" : submitLabel}</button>
        {onCancel && <button type="button" className="dc-textlink" disabled={busy} onClick={onCancel}>Cancel</button>}
      </div>
      {busy && <span role="status" className="sr-only">Uploading garment</span>}
    </form>
  );
}
