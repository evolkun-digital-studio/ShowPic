"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api, type Apparel } from "@/lib/api";
import { FramedImage, WorkspaceError } from "./Workspace";

export function useGarment(id?: string | null) {
  return useQuery({
    queryKey: ["garment", id], queryFn: () => api.Apparel(id!), enabled: !!id,
    refetchInterval: (q) => q.state.data && ["uploaded", "analysing"].includes(q.state.data.status) ? 2000 : false,
  });
}

export function GarmentDetail({ garment }: { garment: Apparel }) {
  const qc = useQueryClient();
  const refresh = (g: Apparel) => {
    qc.setQueryData(["garment", garment.id], g);
    void qc.invalidateQueries({ queryKey: ["Apparels"] });
    void qc.invalidateQueries({ queryKey: ["reference-compatibility", garment.id] });
  };
  const check = useMutation({ mutationFn: () => api.reanalyse(garment.id), onSuccess: refresh });
  const [open, setOpen] = useState(false);
  const saved = garment.Apparel_json?.confirmed;
  const confirm = useMutation({
    mutationFn: (data: Parameters<typeof api.confirmApparel>[1]) => api.confirmApparel(garment.id, data),
    onSuccess: (g) => { refresh(g); setOpen(false); },
  });
  return <div className="dc-card content-surface grid grid-cols-[minmax(76px,28%)_minmax(0,1fr)] gap-3 p-3 sm:grid-cols-[minmax(100px,160px)_1fr] sm:p-4">
    <FramedImage src={garment.image_url} alt={garment.name} />
    <div className="min-w-0 space-y-2 p-1">
      <p className="break-words text-lg font-semibold">{garment.name}</p>
      <p className="text-sm capitalize text-ink-soft">{garment.category}</p>
      <p className="text-sm font-semibold" role="status">{garment.status === "ready" ? "Analysis complete" : garment.status === "rejected" ? "Analysis needs attention" : "Analysing garment…"}</p>
      {[...(garment.input_quality?.issues ?? []), ...(garment.input_quality?.warnings ?? [])].map((issue, i) => <p key={issue + i} className="text-sm capitalize text-ink-soft">{issue.replaceAll("_", " ")}</p>)}
      {garment.status === "rejected" && <button type="button" className="dc-secondary" disabled={check.isPending} onClick={() => check.mutate()}>{check.isPending ? "Requesting analysis…" : "Analyse again"}</button>}
      {check.isError && <WorkspaceError>{check.error.message}</WorkspaceError>}
      {garment.status === "ready" && <details open={open} onToggle={(e) => setOpen(e.currentTarget.open)}>
        <summary className="dc-textlink cursor-pointer">{garment.confirmed ? "Edit garment details" : "Confirm details (optional)"}</summary>
        {open && <form className="grid gap-2 text-sm" onSubmit={(e) => {
          e.preventDefault();
          const data = new FormData(e.currentTarget);
          const text = (key: string) => String(data.get(key) ?? "").trim();
          const list = (key: string) => text(key).split(",").map((item) => item.trim()).filter(Boolean);
          confirm.mutate({ colour_names: list("colours"), material: text("material") || undefined, pattern: text("pattern") || undefined, must_keep: list("mustKeep"), notes: text("notes") || undefined });
        }}>
          <label>Colours (comma separated)<input name="colours" className="mt-1 min-h-11 w-full rounded-lg border border-line bg-white px-3 py-2" defaultValue={saved?.colour_names?.join(", ")} /></label>
          <label>Material<input name="material" className="mt-1 min-h-11 w-full rounded-lg border border-line bg-white px-3 py-2" defaultValue={saved?.material} /></label>
          <label>Pattern<input name="pattern" className="mt-1 min-h-11 w-full rounded-lg border border-line bg-white px-3 py-2" defaultValue={saved?.pattern} /></label>
          <label>Details to preserve (comma separated)<input name="mustKeep" className="mt-1 min-h-11 w-full rounded-lg border border-line bg-white px-3 py-2" defaultValue={saved?.must_keep?.join(", ")} /></label>
          <label>Notes<textarea name="notes" maxLength={500} className="mt-1 min-h-11 w-full rounded-lg border border-line bg-white px-3 py-2" defaultValue={saved?.notes} /></label>
          <button className="dc-secondary w-fit" type="submit" disabled={confirm.isPending}>Save details</button>
          {confirm.isError && <WorkspaceError>{confirm.error.message}</WorkspaceError>}
        </form>}
      </details>}
    </div>
  </div>;
}
