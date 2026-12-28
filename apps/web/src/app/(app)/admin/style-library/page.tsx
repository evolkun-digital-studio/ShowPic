"use client";

import Image from "next/image";
import { useEffect, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { ApiError } from "@/lib/api";
import { libraryPhoto, libraryRequest, metadataOnly, type AdminEntry, type LibrarySchema, type Metadata } from "@/lib/style-library-admin";

const inputClass = "mt-1 w-full rounded-lg border border-neutral-300 bg-white px-3 py-2 text-sm";
const buttonClass = "rounded-lg border border-neutral-300 px-4 py-2 text-sm disabled:opacity-50";
const title = (key: string) => key.replaceAll("_", " ");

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
    setPhoto("");
    if (file) { setPhoto(URL.createObjectURL(file)); return; }
    const entry = entries.find((e) => e.id === editing);
    if (entry) libraryPhoto(entry.image_url).then((url) => {
      if (active) setPhoto(url); else URL.revokeObjectURL(url);
    }).catch((err: Error) => { if (active) setMessage(err.message); });
    return () => { active = false; };
  }, [file, editing, entries]);

  function report(err: unknown) {
    setMessage(err instanceof Error ? err.message : "Could not save entry");
    const fields: Record<string, string> = {};
    if (err instanceof ApiError) {
      const details = err.details?.errors as { loc: string[]; msg: string }[] | undefined;
      details?.forEach((e) => { fields[e.loc.filter((p) => p !== "body").join(".")] = e.msg; });
    }
    setErrors(fields);
  }
  async function refresh() {
    setEntries(await libraryRequest<AdminEntry[]>());
    await qc.invalidateQueries({ queryKey: ["style-references"] });
    await qc.invalidateQueries({ queryKey: ["reference-compatibility"] });
  }
  function select(entry?: AdminEntry) {
    if (!schema) return;
    setDraft(structuredClone(entry ? metadataOnly(entry, schema) : { ...schema.template, id: "", file: "upload" }));
    setEditing(entry?.id); setFile(undefined); setErrors({}); setMessage("");
  }
  async function save(event: React.FormEvent) {
    event.preventDefault();
    if (!draft || !schema) return;
    setBusy(true); setMessage(""); setErrors({});
    try {
      let metadata = metadataOnly(draft, schema);
      if (editing) {
        // Metadata is validated before replacing an image, so invalid fields never commit a new photo.
        await libraryRequest(`/${editing}`, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(metadata) });
        if (file) {
          const body = new FormData(); body.append("file", file);
          const updated = await libraryRequest<AdminEntry>(`/${editing}/image`, { method: "PUT", body });
          metadata = metadataOnly(updated, schema);
        }
      } else {
        if (!file) { setErrors({ file: "Choose a reference photo" }); return; }
        const body = new FormData(); body.append("metadata", JSON.stringify(metadata)); body.append("file", file);
        const created = await libraryRequest<AdminEntry>("", { method: "POST", body });
        metadata = metadataOnly(created, schema); setEditing(created.id);
      }
      setDraft(metadata); setFile(undefined); await refresh(); setMessage("Entry saved.");
    } catch (err) { report(err); } finally { setBusy(false); }
  }
  async function retire(entry: AdminEntry) {
    setBusy(true);
    try { await libraryRequest(`/${entry.id}`, { method: "DELETE" }); await refresh(); setMessage("Entry retired. Existing shoots can still use it."); }
    catch (err) { report(err); } finally { setBusy(false); }
  }
  function field(path: string, value: string | number | boolean, change: (value: string | number | boolean) => void, disabled = false) {
    const options = schema?.choices[path];
    const errorId = `error-${path}`;
    return <label key={path} className="block text-sm capitalize">{title(path.split(".").at(-1)!)}
      {typeof value === "boolean" ? <input type="checkbox" checked={value} disabled={disabled} className="ml-3" onChange={(e) => change(e.target.checked)} />
        : options ? <select className={inputClass} value={String(value)} disabled={disabled} aria-invalid={!!errors[path]} aria-describedby={errors[path] ? errorId : undefined} onChange={(e) => change(e.target.value)}>{options.map((option) => <option key={option}>{option}</option>)}</select>
          : <input className={inputClass} value={String(value)} disabled={disabled} type={typeof value === "number" ? "number" : "text"} aria-invalid={!!errors[path]} aria-describedby={errors[path] ? errorId : undefined} onChange={(e) => change(typeof value === "number" ? Number(e.target.value) : e.target.value)} />}
      {errors[path] && <span id={errorId} className="mt-1 block text-red-700 normal-case">{errors[path]}</span>}
    </label>;
  }

  return <div className="space-y-6">
    <div className="flex flex-wrap items-center justify-between gap-3"><h1 className="text-2xl font-medium">Style reference library</h1><button className={buttonClass} disabled={!schema || busy} onClick={() => select()}>Create entry</button></div>
    <p className="text-sm text-neutral-600">Manage private reference photographs and their style metadata. Retiring a reference removes it from the picker and preserves existing shoots.</p>
    {message && <p role="status" className="rounded-lg border p-3 text-sm">{message}</p>}
    <div className="grid gap-8 lg:grid-cols-[240px_1fr]">
      <nav aria-label="Library entries" className="space-y-2">{entries.map((entry) => <div key={entry.id} className="rounded-lg border p-3">
        <button className="text-left text-sm font-medium underline underline-offset-4" disabled={busy} onClick={() => select(entry)}>{entry.name}</button>
        <p className="mt-1 text-xs text-neutral-600">{entry.retired ? "Retired" : "Active"}</p>
        {!entry.retired && <button className="mt-2 text-xs underline" disabled={busy} onClick={() => void retire(entry)}>Retire entry</button>}
      </div>)}</nav>
      {draft && schema ? <form onSubmit={save} className="min-w-0 space-y-6">
        <h2 className="text-lg font-medium">{editing ? `Edit ${editing}` : "New reference"}</h2>
        {photo && <Image src={photo} alt="Selected style reference" width={480} height={600} className="max-h-96 w-auto max-w-full object-contain" unoptimized />}
        <label className="block text-sm">{editing ? "Replace photo" : "Reference photo"}<input type="file" accept="image/jpeg,image/png,image/webp" disabled={busy} className="mt-2 block w-full" onChange={(e) => setFile(e.target.files?.[0])} />{errors.file && <span className="block text-red-700">{errors.file}</span>}</label>
        <fieldset disabled={busy} className="grid gap-4 sm:grid-cols-2"><legend className="mb-3 font-medium">Reference</legend>
          {(["id", "framing", "angle", "setting", "light", "subject_gender", "match_strict"] as const).map((key) => field(key, draft[key], (value) => setDraft({ ...draft, [key]: value }), key === "id" && !!editing))}
          {field("tags", draft.tags.join(", "), (value) => setDraft({ ...draft, tags: String(value).split(",").map((t) => t.trim()).filter(Boolean) }))}
          <p className="text-xs text-neutral-600">Separate tags with commas. Include front or back to identify the view.</p>
        </fieldset>
        <fieldset disabled={busy} className="grid gap-4 sm:grid-cols-2"><legend className="mb-3 font-medium">Photography</legend>
          {Object.entries(draft.photography).map(([key, value]) => field(`photography.${key}`, value, (next) => setDraft({ ...draft, photography: { ...draft.photography, [key]: next } })))}
        </fieldset>
        <fieldset disabled={busy} className="space-y-4"><legend className="font-medium">Subject styling</legend>
          <p className="text-sm text-neutral-600">Describe a look, never a person: no ethnicity, skin tone, age or body descriptions. Describe garments by shape and colour only, without logos or lettering. Every field needs text; use “none” or “not in frame” where appropriate.</p>
          {schema.subject.map((key) => field(`subject.${key}`, draft.subject[key], (value) => setDraft({ ...draft, subject: { ...draft.subject, [key]: String(value) } })))}
        </fieldset>
        <p className="text-sm text-neutral-600">Review all metadata against the photograph before saving.</p>
        <button type="submit" disabled={busy} className={buttonClass}>{busy ? "Saving…" : "Confirm metadata and save"}</button>
      </form> : <p className="text-sm text-neutral-600">Select a reference to edit, or create an entry.</p>}
    </div>
  </div>;
}
