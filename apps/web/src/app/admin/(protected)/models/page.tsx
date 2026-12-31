"use client";

import { useCallback, useEffect, useState } from "react";
import { ArrowDown, ArrowUp, Plus } from "lucide-react";
import { modelRequest, sendJson, type AdminModel, type AdminModelDetail } from "@/lib/model-identities-admin";
import { ModelEditor } from "./ModelEditor";
import { PrivatePhoto } from "./PrivatePhoto";
import { buttonClass, darkButton, inputClass } from "./styles";

const STATE_TEXT: Record<AdminModel["state"], string> = {
  processing: "Processing", ready: "Ready", needs_review: "Needs review", failed: "Failed", inactive: "Inactive", archived: "Archived",
};
const SHOW = [{ id: "all", label: "All" }, { id: "female", label: "Female" }, { id: "male", label: "Male" }, { id: "archived", label: "Archived" }] as const;

export default function ModelsAdmin() {
  const [models, setModels] = useState<AdminModel[] | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const [show, setShow] = useState<(typeof SHOW)[number]["id"]>("all");
  const [message, setMessage] = useState("");
  const load = useCallback(async () => {
    try { setModels(await modelRequest<AdminModel[]>()); } catch (e) { setMessage(e instanceof Error ? e.message : "Could not load the models"); }
  }, []);
  useEffect(() => {
    let live = true;
    modelRequest<AdminModel[]>().then((m) => { if (live) setModels(m); }).catch((e: Error) => { if (live) setMessage(e.message); });
    return () => { live = false; };
  }, []);

  if (open) return <ModelEditor id={open} onClose={() => { setOpen(null); void load(); }} />;
  const list = (models ?? []).filter((m) => (show === "archived" ? m.archived : !m.archived && (show === "all" || m.collection === show)));

  async function move(i: number, by: number) {
    const next = [...list];
    [next[i], next[i + by]] = [next[i + by], next[i]];
    const rest = (models ?? []).filter((m) => !next.includes(m));
    setModels([...next, ...rest]);
    try { await sendJson("PUT", "/order", { ids: [...next, ...rest].map((m) => m.id) }); } catch (e) { setMessage(e instanceof Error ? e.message : "Could not save the order"); void load(); }
  }

  return (
    <div className="space-y-6">
      <header className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-2xl font-medium">Models</h1>
          <p className="mt-2 max-w-xl text-sm leading-6 text-ink-soft">The people customers can choose. Reference photographs are managed in the Style Library.</p>
        </div>
        <button type="button" className={darkButton} onClick={() => setAdding(true)}><Plus size={15} aria-hidden /> Add model</button>
      </header>
      {message && <p role="alert" className="rounded-xl bg-[#FDF0EC] px-4 py-3 text-sm text-[#8A2A14]">{message}</p>}
      {adding && <AddModel onCancel={() => setAdding(false)} onAdded={(m) => { setAdding(false); setOpen(m.id); }} />}
      <div role="group" aria-label="Show" className="flex w-fit gap-1 rounded-xl bg-[#F1F1EE] p-1">
        {SHOW.map((o) => (
          <button key={o.id} type="button" aria-pressed={show === o.id} onClick={() => setShow(o.id)}
            className={`rounded-lg px-3.5 py-2 text-sm ${show === o.id ? "bg-white shadow-sm" : "text-ink-soft"}`}>{o.label}</button>
        ))}
      </div>
      {models === null ? <p role="status" className="text-sm">Loading…</p> : list.length === 0 ? (
        <p className="rounded-xl border border-dashed border-[#DCDCD7] px-6 py-12 text-center text-sm text-ink-soft">No models here yet.</p>
      ) : (
        <ul className="grid grid-cols-2 gap-4 sm:grid-cols-3 lg:grid-cols-5">
          {list.map((m, i) => (
            <li key={m.id}>
              <button type="button" onClick={() => setOpen(m.id)} className="block w-full text-left">
                <PrivatePhoto path={m.thumbnail_url} alt="" className="aspect-[4/5] w-full rounded-xl" />
                <span className="mt-2 block truncate text-sm font-medium">{m.name}</span>
                <span className="block text-xs text-ink-soft">
                  {STATE_TEXT[m.state]}{m.asset_version > 0 && m.draft_version ? " · new photos to review" : ""}
                </span>
              </button>
              {show !== "archived" && (
                <span className="mt-1 flex gap-1">
                  <button type="button" aria-label={`Move ${m.name} earlier`} disabled={i === 0} onClick={() => void move(i, -1)} className="p-1.5 disabled:opacity-30"><ArrowUp size={14} aria-hidden /></button>
                  <button type="button" aria-label={`Move ${m.name} later`} disabled={i === list.length - 1} onClick={() => void move(i, 1)} className="p-1.5 disabled:opacity-30"><ArrowDown size={14} aria-hidden /></button>
                </span>
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function AddModel({ onAdded, onCancel }: { onAdded: (m: AdminModelDetail) => void; onCancel: () => void }) {
  const [name, setName] = useState("");
  const [collection, setCollection] = useState<"" | "female" | "male">("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true); setError("");
    try { onAdded(await sendJson<AdminModelDetail>("POST", "", { name, collection })); }
    catch (err) { setError(err instanceof Error ? err.message : "Could not add the model"); setBusy(false); }
  }
  return (
    <form onSubmit={submit} className="grid max-w-xl gap-4 rounded-xl border border-line p-5 sm:grid-cols-2">
      <label className="text-sm">Name<input required maxLength={100} autoFocus value={name} onChange={(e) => setName(e.target.value)} className={inputClass} /></label>
      <label className="text-sm">Collection
        <select required value={collection} onChange={(e) => setCollection(e.target.value as "female" | "male")} className={inputClass}>
          <option value="" disabled>Choose</option><option value="female">Female</option><option value="male">Male</option>
        </select>
      </label>
      {error && <p role="alert" className="text-sm text-red-700 sm:col-span-2">{error}</p>}
      <div className="flex gap-2 sm:col-span-2">
        <button type="submit" disabled={busy || !name.trim() || !collection} className={darkButton}>Continue to photos</button>
        <button type="button" onClick={onCancel} className={buttonClass}>Cancel</button>
      </div>
    </form>
  );
}
