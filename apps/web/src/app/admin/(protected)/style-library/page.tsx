"use client";

import Image from "next/image";
import { useEffect, useMemo, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { Archive, Check, ImagePlus, LoaderCircle, Plus, Search, Shirt, X } from "lucide-react";
import { ApiError } from "@/lib/api";
import { libraryPhoto, libraryRequest, metadataOnly, type AdminEntry, type LibrarySchema, type Metadata } from "@/lib/style-library-admin";

const inputClass = "mt-1 w-full rounded-lg border border-[#E4E4E0] bg-white px-3 py-2.5 text-sm outline-none transition focus:border-[#777770]";
const buttonClass = "inline-flex min-h-10 items-center justify-center gap-2 rounded-full border border-[#E3E3DF] px-4 text-sm font-medium transition hover:bg-[#F7F7F5] disabled:cursor-not-allowed disabled:opacity-50";
const title = (key: string) => key.replaceAll("_", " ");
type Filter = "active" | "retired" | "all";

function PhotoThumb({ entry, className }: { entry: AdminEntry; className: string }) {
  const [src, setSrc] = useState("");
  useEffect(() => {
    let active = true;
    let objectUrl = "";
    void libraryPhoto(entry.image_url).then((url) => {
      objectUrl = url;
      if (active) setSrc(url); else URL.revokeObjectURL(url);
    }).catch(() => { if (active) setSrc(""); });
    return () => { active = false; if (objectUrl) URL.revokeObjectURL(objectUrl); };
  }, [entry.image_url]);
  return <div className={`relative overflow-hidden bg-[#F1F1EE] ${className}`}>
    {src ? <Image src={src} alt={`${entry.name} style reference`} fill unoptimized sizes="(max-width: 640px) 50vw, (max-width: 1024px) 33vw, 240px" className="object-cover" /> : <div className="absolute inset-0 grid place-items-center text-[#AAA9A2]"><Shirt size={25} strokeWidth={1.4} /></div>}
  </div>;
}

export default function StyleLibraryAdmin() {
  const qc = useQueryClient();
  const [entries, setEntries] = useState<AdminEntry[]>([]);
  const [schema, setSchema] = useState<LibrarySchema>();
  const [draft, setDraft] = useState<Metadata>();
  const [editing, setEditing] = useState<string>();
  const [file, setFile] = useState<File>();
  const [photo, setPhoto] = useState("");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [message, setMessage] = useState("Loading library…");
  const [busy, setBusy] = useState(false);
  const [filter, setFilter] = useState<Filter>("active");
  const [search, setSearch] = useState("");

  useEffect(() => {
    let active = true;
    Promise.all([libraryRequest<AdminEntry[]>(), libraryRequest<LibrarySchema>("/schema")])
      .then(([list, controls]) => { if (active) { setEntries(list); setSchema(controls); setMessage(""); } })
      .catch((err: Error) => { if (active) setMessage(err.message); });
    return () => { active = false; };
  }, []);
  useEffect(() => () => { if (photo) URL.revokeObjectURL(photo); }, [photo]);
  useEffect(() => {
    let active = true;
    let objectUrl = "";
    setPhoto("");
    if (file) { objectUrl = URL.createObjectURL(file); setPhoto(objectUrl); return () => URL.revokeObjectURL(objectUrl); }
    const entry = entries.find((item) => item.id === editing);
    if (entry) void libraryPhoto(entry.image_url).then((url) => {
      if (active) { objectUrl = url; setPhoto(url); } else URL.revokeObjectURL(url);
    }).catch((err: Error) => { if (active) setMessage(err.message); });
    return () => { active = false; if (objectUrl) URL.revokeObjectURL(objectUrl); };
  }, [file, editing, entries]);

  const filtered = useMemo(() => {
    const query = search.trim().toLowerCase();
    return entries.filter((entry) => (filter === "all" || (filter === "retired" ? entry.retired : !entry.retired)) && (!query || `${entry.name} ${entry.id} ${entry.tags.join(" ")}`.toLowerCase().includes(query)));
  }, [entries, filter, search]);
  const activeCount = entries.filter((entry) => !entry.retired).length;
  const retiredCount = entries.length - activeCount;

  function report(err: unknown) {
    setMessage(err instanceof Error ? err.message : "Could not save entry");
    const fields: Record<string, string> = {};
    if (err instanceof ApiError) {
      const details = err.details?.errors as { loc: string[]; msg: string }[] | undefined;
      details?.forEach((item) => { fields[item.loc.filter((part) => part !== "body").join(".")] = item.msg; });
    }
    setErrors(fields);
  }
  async function refresh() {
    setEntries(await libraryRequest<AdminEntry[]>());
    await qc.invalidateQueries({ queryKey: ["style-references"] });
    await qc.invalidateQueries({ queryKey: ["reference-compatibility"] });
  }
  function closeEditor() {
    setDraft(undefined); setEditing(undefined); setFile(undefined); setErrors({});
  }
  function select(entry?: AdminEntry) {
    if (!schema || entry?.retired) return;
    setDraft(structuredClone(entry ? metadataOnly(entry, schema) : { ...schema.template, id: "", file: "upload" }));
    setEditing(entry?.id); setFile(undefined); setErrors({}); setMessage("");
  }
  async function save(event: React.FormEvent) {
    event.preventDefault();
    if (!draft || !schema) return;
    if (!editing && !file) { setErrors({ file: "Choose a reference photo" }); return; }
    setBusy(true); setMessage(""); setErrors({});
    try {
      let metadata = metadataOnly(draft, schema);
      if (editing) {
        await libraryRequest(`/${editing}`, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(metadata) });
        if (file) {
          const body = new FormData(); body.append("file", file);
          const updated = await libraryRequest<AdminEntry>(`/${editing}/image`, { method: "PUT", body });
          metadata = metadataOnly(updated, schema);
        }
      } else {
        const body = new FormData(); body.append("metadata", JSON.stringify(metadata)); body.append("file", file!);
        const created = await libraryRequest<AdminEntry>("", { method: "POST", body });
        metadata = metadataOnly(created, schema); setEditing(created.id);
      }
      setDraft(metadata); setFile(undefined); await refresh(); setMessage("Entry saved.");
    } catch (err) { report(err); } finally { setBusy(false); }
  }
  async function retire(entry: AdminEntry) {
    if (!window.confirm(`Retire “${entry.name}”? Existing shoots will keep using it.`)) return;
    setBusy(true); setMessage("");
    try { await libraryRequest(`/${entry.id}`, { method: "DELETE" }); await refresh(); setMessage("Reference retired. Existing shoots can still use it."); if (editing === entry.id) closeEditor(); }
    catch (err) { report(err); } finally { setBusy(false); }
  }
  function field(path: string, value: string | number | boolean, change: (value: string | number | boolean) => void, disabled = false) {
    const options = schema?.choices[path];
    const errorId = `error-${path}`;
    return <label key={path} className="block text-sm capitalize">{title(path.split(".").at(-1)!)}
      {typeof value === "boolean" ? <input type="checkbox" checked={value} disabled={disabled} className="ml-3 accent-[#171715]" onChange={(event) => change(event.target.checked)} />
        : options ? <select className={inputClass} value={String(value)} disabled={disabled} aria-invalid={!!errors[path]} aria-describedby={errors[path] ? errorId : undefined} onChange={(event) => change(event.target.value)}>{options.map((option) => <option key={option}>{option}</option>)}</select>
          : <input className={inputClass} value={String(value)} disabled={disabled} type={typeof value === "number" ? "number" : "text"} aria-invalid={!!errors[path]} aria-describedby={errors[path] ? errorId : undefined} onChange={(event) => change(typeof value === "number" ? Number(event.target.value) : event.target.value)} />}
      {errors[path] && <span id={errorId} className="mt-1 block text-red-700 normal-case">{errors[path]}</span>}
    </label>;
  }

  return <div className="space-y-7">
    <header className="flex flex-wrap items-end justify-between gap-4">
      <div><p className="text-xs uppercase tracking-[.16em] text-ink-mute">Creative assets</p><h1 className="mt-1 text-2xl font-medium">Style Library</h1><p className="mt-2 max-w-xl text-sm leading-6 text-ink-soft">Manage the reference photographs and style metadata used to guide model shoots.</p></div>
      <button type="button" className={`${buttonClass} border-[#171715] bg-[#171715] text-white hover:bg-[#343431]`} disabled={!schema || busy} onClick={() => select()}><Plus size={15} /> Add reference</button>
    </header>
    {message && <p role="status" className={`rounded-xl px-4 py-3 text-sm ${message.includes("saved") || message.includes("retired") ? "bg-[#F0F5F0] text-[#376047]" : "bg-[#F6F6F3] text-ink-soft"}`}>{message}</p>}
    <div className="grid gap-3 sm:grid-cols-3">
      {[{ label: "Total references", value: entries.length, icon: Shirt }, { label: "Active in picker", value: activeCount, icon: Check }, { label: "Retired", value: retiredCount, icon: Archive }].map(({ label, value, icon: Icon }) => <div key={label} className="flex items-center gap-3 rounded-xl border border-[#EAEAE6] bg-white px-4 py-3.5"><span className="grid size-9 place-items-center rounded-lg bg-[#F5F5F3] text-ink-soft"><Icon size={16} strokeWidth={1.7} /></span><div><p className="text-xs text-ink-mute">{label}</p><p className="mt-0.5 text-lg font-medium tabular-nums">{value}</p></div></div>)}
    </div>
    <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
      <div className="flex w-fit gap-1 rounded-xl bg-[#F1F1EE] p-1">{(["active", "retired", "all"] as const).map((item) => <button key={item} type="button" onClick={() => setFilter(item)} aria-pressed={filter === item} className={`rounded-lg px-3.5 py-2 text-sm capitalize ${filter === item ? "bg-white font-medium shadow-sm" : "text-ink-soft"}`}>{item === "active" ? "Active" : item === "retired" ? "Retired" : "All"}</button>)}</div>
      <label className="relative block w-full sm:max-w-[280px]"><Search size={15} className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-ink-mute" /><span className="sr-only">Search references</span><input value={search} onChange={(event) => setSearch(event.target.value)} type="search" placeholder="Search name or tags" className="w-full rounded-lg border border-[#E4E4E0] bg-white py-2.5 pl-9 pr-3 text-sm outline-none focus:border-[#777770]" /></label>
    </div>
    {filtered.length ? <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">{filtered.map((entry) => <article key={entry.id} className={`group overflow-hidden rounded-xl border bg-white transition ${entry.retired ? "border-dashed border-[#D8D8D3] opacity-75" : "border-[#E8E8E4] hover:border-[#C9C9C2] hover:shadow-[0_8px_24px_rgba(0,0,0,.05)]"}`}>
      <button type="button" disabled={entry.retired || busy} onClick={() => select(entry)} className="block w-full text-left"><PhotoThumb entry={entry} className="aspect-[4/3] w-full" /><div className="space-y-2.5 p-4"><div className="flex items-start justify-between gap-2"><div className="min-w-0"><h2 className="truncate text-sm font-medium">{entry.name}</h2><p className="mt-1 truncate font-mono text-[11px] text-ink-mute">{entry.id}</p></div><span className={`shrink-0 rounded-full px-2 py-1 text-[10px] font-medium ${entry.retired ? "bg-[#F0F0ED] text-ink-mute" : "bg-[#EEF4EF] text-[#41644B]"}`}>{entry.retired ? "Retired" : "Active"}</span></div><div className="flex flex-wrap gap-1.5">{[entry.framing, entry.angle, entry.setting].filter(Boolean).slice(0, 3).map((tag) => <span key={tag} className="rounded-md bg-[#F6F6F4] px-2 py-1 text-[10px] capitalize text-ink-soft">{tag.replaceAll("_", " ")}</span>)}</div>{entry.tags.length > 0 && <p className="truncate text-xs text-ink-mute">{entry.tags.map((tag) => `#${tag}`).join("  ")}</p>}</div></button>
      {!entry.retired && <div className="flex items-center justify-between border-t border-[#F0F0ED] px-4 py-2"><button type="button" disabled={busy} onClick={() => select(entry)} className="text-xs font-medium text-ink-soft underline underline-offset-4">Edit reference</button><button type="button" disabled={busy} onClick={() => void retire(entry)} className="text-xs text-ink-mute hover:text-red-700">Retire</button></div>}
    </article>)}</div> : <div className="rounded-2xl border border-dashed border-[#DCDCD7] bg-white px-6 py-14 text-center"><span className="mx-auto grid size-11 place-items-center rounded-full bg-[#F4F4F1] text-ink-soft"><ImagePlus size={18} /></span><h2 className="mt-4 text-base font-medium">{search ? "No matching references" : filter === "retired" ? "No retired references" : "No style references yet"}</h2><p className="mt-1 text-sm text-ink-soft">{search ? "Try another name or tag." : "Add reference photos to make them available during model shoots."}</p>{!search && filter !== "retired" && <button type="button" disabled={!schema} onClick={() => select()} className="mt-4 text-sm font-medium underline underline-offset-4">Add your first reference</button>}</div>}

    {draft && schema && <div className="fixed inset-0 z-50 flex items-end justify-center bg-[#10100F]/40 p-0 backdrop-blur-[2px] sm:items-center sm:p-5" role="dialog" aria-modal="true" aria-labelledby="style-editor-title"><form onSubmit={save} className="flex max-h-[96dvh] w-full max-w-[960px] flex-col overflow-hidden rounded-t-2xl bg-white shadow-xl sm:max-h-[92dvh] sm:rounded-2xl">
      <header className="flex items-center justify-between gap-4 border-b border-[#EAEAE6] px-4 py-3.5 sm:px-6"><div className="min-w-0"><p className="text-[10px] uppercase tracking-[.15em] text-ink-mute">Style Library</p><h2 id="style-editor-title" className="mt-0.5 truncate text-base font-medium">{editing ? `Edit ${editing}` : "Add a reference"}</h2></div><div className="flex items-center gap-2"><button type="button" onClick={closeEditor} className="grid size-9 place-items-center rounded-lg text-ink-soft hover:bg-[#F3F3F1]" aria-label="Close editor"><X size={18} /></button><button type="submit" disabled={busy} className={`${buttonClass} border-[#171715] bg-[#171715] text-white hover:bg-[#343431]`}>{busy ? <><LoaderCircle size={15} className="animate-spin" /> Saving</> : <><Check size={15} /> Save reference</>}</button></div></header>
      <div className="grid min-h-0 flex-1 overflow-y-auto lg:grid-cols-[minmax(0,1fr)_300px]"><div className="space-y-6 p-4 sm:p-6">
        <fieldset disabled={busy} className="grid gap-4 sm:grid-cols-2"><legend className="mb-3 text-sm font-medium">Reference details</legend>{(["id", "framing", "angle", "setting", "light", "subject_gender", "match_strict"] as const).map((key) => field(key, draft[key], (value) => setDraft({ ...draft, [key]: value }), key === "id" && !!editing))}{field("tags", draft.tags.join(", "), (value) => setDraft({ ...draft, tags: String(value).split(",").map((tag) => tag.trim()).filter(Boolean) }))}<p className="text-xs leading-5 text-ink-mute sm:col-span-2">Separate tags with commas. Include “front” or “back” to identify the view.</p></fieldset>
        <fieldset disabled={busy} className="grid gap-4 border-t border-[#EEEEEB] pt-5 sm:grid-cols-2"><legend className="mb-3 text-sm font-medium">Photography</legend>{Object.entries(draft.photography).map(([key, value]) => field(`photography.${key}`, value, (next) => setDraft({ ...draft, photography: { ...draft.photography, [key]: next } })))}</fieldset>
        <fieldset disabled={busy} className="space-y-4 border-t border-[#EEEEEB] pt-5"><legend className="text-sm font-medium">Subject styling</legend><p className="text-xs leading-5 text-ink-mute">Describe the look, not the person. Avoid age, ethnicity, skin tone and body descriptions. Describe garments by shape and colour only, without logos or lettering.</p>{schema.subject.map((key) => field(`subject.${key}`, draft.subject[key], (value) => setDraft({ ...draft, subject: { ...draft.subject, [key]: String(value) } })))}</fieldset>
      </div><aside className="border-t border-[#EAEAE6] bg-[#FAFAF9] p-4 sm:p-6 lg:border-l lg:border-t-0"><h3 className="text-sm font-medium">Reference photo</h3><p className="mt-1 text-xs leading-5 text-ink-mute">Use a clear image that shows the framing, lighting and styling you want the model shoot to follow.</p><div className="relative mt-4 grid aspect-[4/5] place-items-center overflow-hidden rounded-xl bg-[#EEEEEB]">{photo ? <Image src={photo} alt="Selected style reference" fill unoptimized className="object-contain" /> : <span className="grid size-11 place-items-center rounded-full bg-white text-ink-mute"><Shirt size={19} /></span>}</div><label className="mt-4 block text-xs font-medium">{editing ? "Replace photo" : "Choose reference photo"}<input type="file" accept="image/jpeg,image/png,image/webp" disabled={busy} className="mt-2 block w-full text-xs file:mr-2 file:rounded-lg file:border-0 file:bg-[#EDEDEA] file:px-3 file:py-2 file:text-xs file:font-medium" onChange={(event) => setFile(event.target.files?.[0])} />{errors.file && <span className="mt-1 block text-red-700">{errors.file}</span>}</label>{message && <p role="status" className={`mt-4 text-xs leading-5 ${message === "Entry saved." ? "text-[#376047]" : "text-ink-soft"}`}>{message}</p>}</aside></div>
    </form></div>}
  </div>;
}
