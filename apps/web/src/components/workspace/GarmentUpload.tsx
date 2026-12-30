"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ImagePlus } from "lucide-react";
import { useRef, useState } from "react";
import { ACCEPTED_TYPES, BACKEND_CATEGORY, CATEGORIES, MAX_UPLOAD_MB } from "@/config/studio";
import { api, uploadFiles, type Apparel } from "@/lib/api";
import type { ApparelCategory } from "@/lib/types";
import { garmentUploadFiles } from "@/lib/workspace";
import { WorkspaceError } from "./Workspace";

export function GarmentUpload({ onUploaded }: { onUploaded: (garment: Apparel) => void }) {
  const qc = useQueryClient();
  const frontInput = useRef<HTMLInputElement>(null);
  const [front, setFront] = useState<File>();
  const [back, setBack] = useState<File>();
  const [showBack, setShowBack] = useState(false);
  const [category, setCategory] = useState<ApparelCategory>("Top");
  const [error, setError] = useState("");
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
  function select(file: File | undefined, isBack = false) {
    if (!file || upload.isPending) return;
    if (!ACCEPTED_TYPES.includes(file.type) || file.size > MAX_UPLOAD_MB * 1024 * 1024) {
      if (isBack) setBack(undefined);
      else setFront(undefined);
      setError(`Choose a JPG, PNG or WebP under ${MAX_UPLOAD_MB} MB.`);
      return;
    }
    setError("");
    if (isBack) setBack(file);
    else setFront(file);
  }
  return (
    <form className="dc-card space-y-4 p-4 sm:p-6" onSubmit={(e) => { e.preventDefault(); if (front && !upload.isPending) upload.mutate(); }}>
      <label className="grid max-w-xs gap-2 text-sm font-semibold">Garment type
        <select value={category} disabled={upload.isPending} className="min-h-11 rounded-lg border border-line bg-white px-3" onChange={(e) => setCategory(e.target.value as ApparelCategory)}>
          {CATEGORIES.map((item) => <option key={item}>{item}</option>)}
        </select>
      </label>
      <input ref={frontInput} type="file" accept={ACCEPTED_TYPES.join(",")} hidden onChange={(e) => { select(e.target.files?.[0]); e.target.value = ""; }} />
      <button type="button" disabled={upload.isPending} onClick={() => frontInput.current?.click()}
        onDragOver={(e) => e.preventDefault()} onDrop={(e) => { e.preventDefault(); select(e.dataTransfer.files[0]); }}
        className="flex min-h-32 w-full flex-col items-center justify-center gap-2 rounded-lg border border-dashed border-[#b6b4a8] bg-[#f5f3ef] p-4 text-center text-sm">
        <ImagePlus size={22} aria-hidden /><strong className="max-w-full break-all">{front?.name ?? "Choose or drop a front photo"}</strong>
        <span className="text-ink-soft">JPG, PNG or WebP · up to {MAX_UPLOAD_MB} MB</span>
      </button>
      {showBack ? <div className="space-y-2">
        <label className="block text-sm font-semibold">Back photo <span className="font-normal">(optional)</span>
          <input type="file" accept={ACCEPTED_TYPES.join(",")} disabled={upload.isPending} className="mt-2 block w-full text-sm" onChange={(e) => select(e.target.files?.[0], true)} />
        </label>
        <button type="button" className="dc-textlink" disabled={upload.isPending} onClick={() => { setBack(undefined); setShowBack(false); setError(""); }}>Remove back photo</button>
      </div> : <button type="button" className="dc-textlink" disabled={upload.isPending} onClick={() => setShowBack(true)}>Add a back photo</button>}
      {(error || upload.isError) && <WorkspaceError>{error || upload.error?.message}</WorkspaceError>}
      <button type="submit" className="dc-primary block" disabled={!front || !!error || upload.isPending}>{upload.isPending ? "Uploading…" : "Upload and analyse"}</button>
      {upload.isPending && <span role="status" className="sr-only">Uploading garment</span>}
    </form>
  );
}
