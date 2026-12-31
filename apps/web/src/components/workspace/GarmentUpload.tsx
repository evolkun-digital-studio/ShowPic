"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ImagePlus } from "lucide-react";
import { useRef, useState } from "react";
import { ACCEPTED_TYPES, BACKEND_CATEGORY, CATEGORIES, MAX_UPLOAD_MB } from "@/config/studio";
import { api, uploadFiles, type Apparel } from "@/lib/api";
import type { ApparelCategory } from "@/lib/types";
import { garmentUploadFiles } from "@/lib/workspace";
import { WorkspaceError } from "./Workspace";

type PhotoSide = "front" | "back";

function PhotoSlot({ side, file, disabled, onSelect }: {
  side: PhotoSide;
  file?: File;
  disabled: boolean;
  onSelect: (file?: File) => void;
}) {
  const input = useRef<HTMLInputElement>(null);
  const label = side === "front" ? "Front photo" : "Back photo (optional)";
  return <>
    <input ref={input} type="file" aria-label={label} accept={ACCEPTED_TYPES.join(",")} disabled={disabled} hidden
      onChange={(e) => { onSelect(e.target.files?.[0]); e.target.value = ""; }} />
    <button type="button" disabled={disabled} onClick={() => input.current?.click()}
      onDragOver={(e) => e.preventDefault()} onDrop={(e) => { e.preventDefault(); onSelect(e.dataTransfer.files[0]); }}
      className="flex min-h-32 min-w-0 w-full flex-col items-center justify-center gap-2 self-start rounded-lg border border-dashed border-[#b6b4a8] bg-[#f5f3ef] p-4 text-center text-sm">
      <ImagePlus size={22} aria-hidden />
      <strong>{label}</strong>
      <span className="max-w-full text-ink-soft [overflow-wrap:anywhere]">{file?.name ?? "Choose or drop a photo"}</span>
    </button>
  </>;
}

export function GarmentUpload({ onUploaded }: { onUploaded: (garment: Apparel) => void }) {
  const qc = useQueryClient();
  const [front, setFront] = useState<File>();
  const [back, setBack] = useState<File>();
  const [category, setCategory] = useState<ApparelCategory>("Top");
  const [errors, setErrors] = useState<Partial<Record<PhotoSide, string>>>({});
  const error = errors.front || errors.back;
  const upload = useMutation({
    mutationFn: async () => {
      if (!front) throw new Error("Choose a front photo.");
      const keys = await uploadFiles(garmentUploadFiles(front, back));
      return api.createApparel({ name: front.name.replace(/\.[^.]+$/, "") || "Garment", category: BACKEND_CATEGORY[category], source_keys: keys });
    },
    onSuccess: (g) => {
      qc.setQueryData(["garment", g.id], g);
      void qc.invalidateQueries({ queryKey: ["Apparels"] });
      onUploaded(g);
    },
  });
  function select(side: PhotoSide, file?: File) {
    if (!file || upload.isPending) return;
    const valid = ACCEPTED_TYPES.includes(file.type) && file.size <= MAX_UPLOAD_MB * 1024 * 1024;
    const setPhoto = side === "front" ? setFront : setBack;
    setPhoto(valid ? file : undefined);
    setErrors((current) => ({ ...current, [side]: valid ? undefined : `Choose a JPG, PNG or WebP up to ${MAX_UPLOAD_MB} MB for the ${side} photo.` }));
  }
  return (
    <form className="dc-card content-surface space-y-4 p-4 sm:p-6" onSubmit={(e) => { e.preventDefault(); if (front && !error && !upload.isPending) upload.mutate(); }}>
      <label className="grid max-w-xs gap-2 text-sm font-semibold">Garment type
        <select value={category} disabled={upload.isPending} className="min-h-11 rounded-lg border border-line bg-white px-3" onChange={(e) => setCategory(e.target.value as ApparelCategory)}>
          {CATEGORIES.map((item) => <option key={item}>{item}</option>)}
        </select>
      </label>
      <div className="grid gap-3 sm:grid-cols-2">
        <PhotoSlot side="front" file={front} disabled={upload.isPending} onSelect={(file) => select("front", file)} />
        <div className="min-w-0">
          <PhotoSlot side="back" file={back} disabled={upload.isPending} onSelect={(file) => select("back", file)} />
          {(back || errors.back) && <button type="button" className="dc-textlink" disabled={upload.isPending}
            onClick={() => { setBack(undefined); setErrors((current) => ({ ...current, back: undefined })); }}>Remove back photo</button>}
        </div>
      </div>
      <span className="block text-sm text-ink-soft">JPG, PNG or WebP · up to {MAX_UPLOAD_MB} MB per photo</span>
      {(error || upload.isError) && <WorkspaceError>{error || upload.error?.message}</WorkspaceError>}
      <button type="submit" className="dc-primary block" disabled={!front || !!error || upload.isPending}>{upload.isPending ? "Uploading…" : "Upload and analyse"}</button>
      {upload.isPending && <span role="status" className="sr-only">Uploading garment</span>}
    </form>
  );
}
