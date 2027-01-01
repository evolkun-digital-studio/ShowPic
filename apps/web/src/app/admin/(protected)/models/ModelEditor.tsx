"use client";

import { useEffect, useRef, useState } from "react";
import { ArrowLeft, LoaderCircle, RotateCw, Trash2 } from "lucide-react";
import { drawnBox, dragBox, type Box, type Handle } from "@/lib/crop-editor";
import {
  FLAG_TEXT, PROBLEM_TEXT, modelPhoto, modelRequest, roleText, sendJson, type AdminModelDetail, type ModelAsset,
} from "@/lib/model-identities-admin";
import { buttonClass, darkButton, inputClass } from "./styles";

type Rotation = 0 | 90 | 180 | 270;
type Region = {
  key: string; id?: string; source: string; role: string; box: Box; rotation: Rotation; primary: boolean; thumb: boolean;
  reviewed: boolean; flags: string[]; confidence: number | null;
};
const NEEDS_CHECK = ["different_person", "several_faces"];

const toRegion = (a: ModelAsset): Region => ({
  key: a.id, id: a.id, source: a.source_asset_id!, role: a.role, box: { x: a.box!.x, y: a.box!.y, w: a.box!.w, h: a.box!.h },
  rotation: a.box!.rotation, primary: a.is_primary, thumb: a.is_thumbnail, reviewed: a.flags.includes("checked"),
  flags: a.flags.filter((f) => f !== "checked"), confidence: a.confidence,
});

/** One model: who it is, its uploads, the views cut out of them, and approval. */
export function ModelEditor({ id, onClose }: { id: string; onClose: () => void }) {
  const [model, setModel] = useState<AdminModelDetail | null>(null);
  const [regions, setRegions] = useState<Region[]>([]);
  const [dirty, setDirty] = useState(false);
  const [selected, setSelected] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ text: string; bad: boolean } | null>(null);
  const [same, setSame] = useState(false);

  function show(m: AdminModelDetail) {
    setModel(m);
    setRegions(m.assets.filter((a) => a.asset_type === "crop" && a.box && a.source_asset_id).map(toRegion));
    setDirty(false); setSame(false);
  }
  useEffect(() => {
    let live = true;
    modelRequest<AdminModelDetail>(`/${id}`).then((m) => { if (live) show(m); })
      .catch((e: Error) => { if (live) setMessage({ text: e.message, bad: true }); });
    return () => { live = false; };
  }, [id]);
  const processing = model?.draft_status === "processing";
  useEffect(() => {
    if (!processing) return;
    const t = window.setInterval(() => {
      modelRequest<AdminModelDetail>(`/${id}`).then((m) => { if (m.draft_status !== "processing") show(m); }).catch(() => undefined);
    }, 2000);
    return () => window.clearInterval(t);
  }, [processing, id]);

  async function act(work: () => Promise<AdminModelDetail>, done = "") {
    setBusy(true); setMessage(null);
    try { show(await work()); if (done) setMessage({ text: done, bad: false }); return true; }
    catch (e) { setMessage({ text: e instanceof Error ? e.message : "Something went wrong", bad: true }); return false; }
    finally { setBusy(false); }
  }
  function change(key: string, patch: Partial<Region>) {
    setDirty(true);
    setRegions((all) => all.map((r) => (r.key === key ? { ...r, ...patch }
      : { ...r, primary: patch.primary ? false : r.primary, thumb: patch.thumb ? false : r.thumb })));
  }
  const upload = (file: File, role: string) => act(() => {
    const body = new FormData();
    body.append("role", role); body.append("file", file);
    return modelRequest<AdminModelDetail>(`/${id}/uploads`, { method: "POST", body });
  });
  const patch = (body: object, done = "Saved.") => act(() => sendJson<AdminModelDetail>("PATCH", `/${id}`, body), done);
  const save = () => act(() => sendJson<AdminModelDetail>("PUT", `/${id}/regions`, {
    draft_version: model!.draft_version,
    regions: regions.map((r) => ({
      id: r.id, source_asset_id: r.source, role: r.role, box: r.box, rotation: r.rotation, is_primary: r.primary,
      is_thumbnail: r.thumb, reviewed: r.reviewed,
    })),
  }), "Views saved.");

  if (!model) return <p role="status" className="text-sm">{message?.text ?? "Loading…"}</p>;
  const editing = model.draft_version !== null;
  const originals = model.assets.filter((a) => a.asset_type === "original");
  const current = regions.find((r) => r.key === selected) ?? null;

  return (
    <div className="space-y-8">
      <header className="flex flex-wrap items-center gap-3">
        <button type="button" onClick={() => { if (!dirty || window.confirm("Leave without saving the views?")) onClose(); }} aria-label="Back to models" className="rounded-full p-2 hover:bg-[#F3F3F1]"><ArrowLeft size={18} aria-hidden /></button>
        <h1 className="text-2xl font-medium">{model.name}</h1>
        <span className="rounded-full bg-[#F1F1EE] px-3 py-1 text-xs font-medium">{model.shown_to_customers ? "Shown to customers" : model.state.replaceAll("_", " ")}</span>
      </header>
      {message && <p role={message.bad ? "alert" : "status"} className={`rounded-xl px-4 py-3 text-sm ${message.bad ? "bg-[#FDF0EC] text-[#8A2A14]" : "bg-[#F0F5F0] text-[#376047]"}`}>{message.text}</p>}

      <Details key={`${model.id}-${model.name}-${model.collection}-${model.authorization_status}`} model={model} busy={busy} onPatch={patch}
        onPurge={() => act(() => modelRequest<AdminModelDetail>(`/${id}/photos`, { method: "DELETE" }), "All photos were deleted.")} />

      {!model.archived && (
        <section aria-label="Photos" className="space-y-5">
          <h2 className="text-lg font-medium">Photos</h2>
          <Uploads busy={busy || processing} roles={model.roles} onUpload={upload} hasPhotos={originals.length > 0} />
          {processing && <p role="status" className="flex items-center gap-2 text-sm"><LoaderCircle size={16} className="animate-spin" aria-hidden /> Finding the views…</p>}
          {!processing && model.draft_error && <p role="alert" className="rounded-xl bg-[#FFF7E8] px-4 py-3 text-sm text-[#7A4B00]">{model.draft_error}</p>}

          {!processing && originals.length > 0 && (
            <>
              <Sheet originals={originals} regions={regions} selected={selected} editable={editing} onSelect={setSelected}
                onBox={(key, box) => change(key, { box, flags: [] })}
                onDraw={(source, box) => {
                  const key = `new-${Date.now()}`;
                  setDirty(true);
                  setRegions((all) => [...all, { key, source, role: "other", box, rotation: 0, primary: false, thumb: false, reviewed: false, flags: [], confidence: null }]);
                  setSelected(key);
                }}>
                {current && editing && (
                  <RegionControls region={current} roles={model.roles} onChange={(p) => change(current.key, p)}
                    onRemove={() => { setDirty(true); setRegions((all) => all.filter((r) => r.key !== current.key)); setSelected(null); }} />
                )}
              </Sheet>
              {!editing && <button type="button" disabled={busy} className={buttonClass} onClick={() => void act(() => modelRequest<AdminModelDetail>(`/${id}/draft`, { method: "POST" }))}>Edit photos</button>}
            </>
          )}

          {editing && !processing && originals.length > 0 && (
            <div className="space-y-4 border-t border-line pt-5">
              <div className="flex flex-wrap gap-2">
                <button type="button" disabled={busy || !dirty} onClick={() => void save()} className={dirty ? darkButton : buttonClass}>Save views</button>
                <button type="button" disabled={busy} className={buttonClass} onClick={() => { if (window.confirm("Find the views again? Your changes to them are replaced.")) void act(() => modelRequest<AdminModelDetail>(`/${id}/reprocess`, { method: "POST" })); }}>Find views again</button>
                <button type="button" disabled={busy} className={buttonClass} onClick={() => { if (window.confirm("Discard these photos? The approved ones stay.")) void act(() => modelRequest<AdminModelDetail>(`/${id}/draft`, { method: "DELETE" }), "Discarded."); }}>Discard</button>
              </div>
              {dirty ? <p className="text-sm text-ink-soft">Save the views to check them.</p> : model.problems.length > 0 ? (
                <ul className="space-y-1 text-sm text-[#7A4B00]">{model.problems.map((p) => <li key={p}>{PROBLEM_TEXT[p] ?? p.replaceAll("_", " ")}</li>)}</ul>
              ) : (
                <>
                  <label className="flex max-w-xl items-start gap-2.5 text-sm">
                    <input type="checkbox" checked={same} onChange={(e) => setSame(e.target.checked)} className="mt-0.5 h-4 w-4 accent-[#171715]" />
                    <span>I checked that every view shows the same person.{!model.comparison_available && " Faces are not compared automatically on this server."}</span>
                  </label>
                  <button type="button" disabled={busy || !same} className={darkButton}
                    onClick={() => void act(() => sendJson<AdminModelDetail>("POST", `/${id}/approve`, { draft_version: model.draft_version, same_person_confirmed: true }), "Approved. Customers can choose this model.")}>
                    Approve and show to customers
                  </button>
                </>
              )}
            </div>
          )}
        </section>
      )}
    </div>
  );
}

function Details({ model, busy, onPatch, onPurge }: {
  model: AdminModelDetail; busy: boolean; onPatch: (b: object, done?: string) => Promise<boolean>; onPurge: () => void;
}) {
  const [name, setName] = useState(model.name);
  const [collection, setCollection] = useState(model.collection);
  const [auth, setAuth] = useState(model.authorization_status);
  const [note, setNote] = useState(model.authorization_note ?? "");
  return (
    <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); void onPatch({ name, collection, authorization_status: auth, authorization_note: note }); }}>
      <div className="grid gap-4 sm:grid-cols-2">
        <label className="text-sm">Name<input required maxLength={100} value={name} onChange={(e) => setName(e.target.value)} className={inputClass} /></label>
        <label className="text-sm">Collection
          <select value={collection} onChange={(e) => setCollection(e.target.value as "female" | "male")} className={inputClass}><option value="female">Female</option><option value="male">Male</option></select>
        </label>
        <label className="text-sm">Permission to use this person
          <select value={auth} onChange={(e) => setAuth(e.target.value as typeof auth)} className={inputClass}>
            <option value="pending">Not recorded</option><option value="authorized">Agreed</option><option value="revoked">Withdrawn</option>
          </select>
        </label>
        <label className="text-sm">Where the agreement is kept<input maxLength={500} value={note} onChange={(e) => setNote(e.target.value)} placeholder="Contract number or file" className={inputClass} /></label>
      </div>
      <div className="flex flex-wrap gap-2">
        <button type="submit" disabled={busy || !name.trim()} className={buttonClass}>Save details</button>
        {!model.archived && model.asset_version > 0 && (
          <button type="button" disabled={busy} className={buttonClass} onClick={() => void onPatch({ is_active: !model.is_active })}>{model.is_active ? "Hide from customers" : "Show to customers"}</button>
        )}
        <button type="button" disabled={busy} className={buttonClass} onClick={() => {
          if (model.archived || window.confirm(`Archive ${model.name}? Finished shoots stay.`)) void onPatch({ archived: !model.archived }, model.archived ? "Restored." : "Archived.");
        }}>{model.archived ? "Restore" : "Archive"}</button>
        {model.archived && model.authorization_status === "revoked" && model.asset_version > 0 && (
          <button type="button" disabled={busy} className={`${buttonClass} text-[#8A2A14]`} onClick={() => { if (window.confirm(`Delete every photo of ${model.name}? This cannot be undone.`)) onPurge(); }}>Delete all photos</button>
        )}
      </div>
    </form>
  );
}

function Uploads({ roles, busy, hasPhotos, onUpload }: { roles: string[]; busy: boolean; hasPhotos: boolean; onUpload: (f: File, role: string) => void }) {
  const [role, setRole] = useState("face_closeup");
  const pick = (r: string) => (e: React.ChangeEvent<HTMLInputElement>) => {
    const f = e.target.files?.[0];
    e.target.value = "";
    if (f) onUpload(f, r);
  };
  const cls = (dark: boolean) => `${dark ? darkButton : buttonClass} ${busy ? "pointer-events-none opacity-50" : "cursor-pointer"} focus-within:ring-2 focus-within:ring-[#171715] focus-within:ring-offset-2`;
  return (
    <div className="flex flex-wrap items-end gap-x-6 gap-y-4">
      <label className={cls(!hasPhotos)}>
        {hasPhotos ? "Replace with a new sheet" : "Upload model sheet"}
        <input type="file" accept="image/jpeg,image/png,image/webp" disabled={busy} onChange={pick("sheet")} className="sr-only" />
      </label>
      <div className="flex flex-wrap items-end gap-2">
        <label className="text-xs text-ink-soft">Or one photo at a time
          <select value={role} onChange={(e) => setRole(e.target.value)} className={inputClass}>{roles.map((r) => <option key={r} value={r}>{roleText(r)}</option>)}</select>
        </label>
        <label className={cls(false)}>Add photo<input type="file" accept="image/jpeg,image/png,image/webp" disabled={busy} onChange={pick(role)} className="sr-only" /></label>
      </div>
    </div>
  );
}

function RegionControls({ region, roles, onChange, onRemove }: {
  region: Region; roles: string[]; onChange: (p: Partial<Region>) => void; onRemove: () => void;
}) {
  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-3 rounded-xl bg-[#F7F7F5] p-4 text-sm" aria-label="Selected view">
      <label className="flex items-center gap-2">Shows
        <select value={region.role} onChange={(e) => onChange({ role: e.target.value, flags: [] })} className="rounded-lg border border-[#E4E4E0] bg-white px-2 py-2">{roles.map((r) => <option key={r} value={r}>{roleText(r)}</option>)}</select>
      </label>
      <label className="flex items-center gap-2"><input type="radio" name="primary" checked={region.primary} onChange={() => onChange({ primary: true })} className="accent-[#171715]" />Main portrait</label>
      <label className="flex items-center gap-2"><input type="radio" name="thumb" checked={region.thumb} onChange={() => onChange({ thumb: true })} className="accent-[#171715]" />Customer photo</label>
      {region.flags.some((f) => NEEDS_CHECK.includes(f)) && (
        <label className="flex items-center gap-2"><input type="checkbox" checked={region.reviewed} onChange={(e) => onChange({ reviewed: e.target.checked })} className="accent-[#171715]" />Checked: same person</label>
      )}
      <button type="button" onClick={() => onChange({ rotation: ((region.rotation + 90) % 360) as Rotation })} className={buttonClass}><RotateCw size={14} aria-hidden /> Rotate</button>
      <button type="button" onClick={onRemove} className={buttonClass}><Trash2 size={14} aria-hidden /> Remove</button>
    </div>
  );
}

/** The uploads at any zoom with their boxes, and the resulting crops. Drag a box or its corners; "Draw a view" adds
 *  one. Arrow keys move the focused box, with Shift they resize it. */
function Sheet({ originals, regions, selected, editable, onSelect, onBox, onDraw, children }: {
  originals: ModelAsset[]; regions: Region[]; selected: string | null; editable: boolean; onSelect: (key: string) => void;
  onBox: (key: string, box: Box) => void; onDraw: (source: string, box: Box) => void; children: React.ReactNode;
}) {
  const [open, setOpen] = useState(originals[0].id);
  const original = originals.find((o) => o.id === open) ?? originals[0];
  const [urls, setUrls] = useState<Record<string, string>>({});
  const [zoom, setZoom] = useState(1);
  const [drawing, setDrawing] = useState(false);
  const [draft, setDraft] = useState<Box | null>(null);
  const area = useRef<HTMLDivElement>(null);
  const drag = useRef<{ key: string | null; handle: Handle; x: number; y: number; box: Box } | null>(null);
  const paths = originals.map((o) => `${o.id} ${o.image_url}`).join("\n");

  useEffect(() => {
    let live = true;
    const made: string[] = [];
    void Promise.all(paths.split("\n").map(async (line) => {
      const [key, path] = line.split(" ");
      const url = await modelPhoto(path).catch(() => "");
      if (url) made.push(url);
      return [key, url] as const;
    })).then((pairs) => { if (live) setUrls(Object.fromEntries(pairs)); else made.forEach((u) => URL.revokeObjectURL(u)); });
    return () => { live = false; made.forEach((u) => URL.revokeObjectURL(u)); };
  }, [paths]);

  const at = (e: React.PointerEvent) => {
    const r = area.current!.getBoundingClientRect();
    return { x: (e.clientX - r.left) / r.width, y: (e.clientY - r.top) / r.height };
  };
  function down(e: React.PointerEvent, key: string | null, handle: Handle, box: Box) {
    if (!editable) return;
    e.stopPropagation();
    area.current!.setPointerCapture(e.pointerId);
    drag.current = { key, handle, ...at(e), box };
  }
  function movePointer(e: React.PointerEvent) {
    const d = drag.current;
    if (!d) return;
    const p = at(e);
    if (d.key) onBox(d.key, dragBox(d.box, d.handle, p.x - d.x, p.y - d.y));
    else setDraft(drawnBox(d.x, d.y, p.x, p.y));
  }
  function up() {
    if (drag.current && !drag.current.key) {
      if (draft) onDraw(original.id, draft);
      setDraft(null); setDrawing(false);
    }
    drag.current = null;
  }
  function keys(e: React.KeyboardEvent, r: Region) {
    const d = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[e.key];
    if (!d || !editable) return;
    e.preventDefault();
    onBox(r.key, dragBox(r.box, e.shiftKey ? "se" : "move", d[0] * 0.003, d[1] * 0.003));
  }
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-3 text-sm">
        {originals.length > 1 && originals.map((o, i) => (
          <button key={o.id} type="button" aria-pressed={o.id === original.id} onClick={() => setOpen(o.id)} className={`rounded-full px-3 py-1.5 ${o.id === original.id ? "bg-[#171715] text-white" : "bg-[#F1F1EE]"}`}>
            {o.role === "sheet" ? "Sheet" : roleText(o.role)}{originals.findIndex((x) => x.role === o.role) !== i ? ` ${i + 1}` : ""}
          </button>
        ))}
        <label className="flex items-center gap-2">Zoom<input type="range" min={1} max={5} step={0.25} value={zoom} onChange={(e) => setZoom(Number(e.target.value))} className="accent-[#171715]" /></label>
        {editable && <button type="button" aria-pressed={drawing} onClick={() => setDrawing(!drawing)} className={drawing ? darkButton : buttonClass}>{drawing ? "Drag over the view" : "Draw a view"}</button>}
      </div>
      <div className="max-h-[70vh] overflow-auto rounded-xl bg-[#F1F1EE]">
        <div ref={area} onPointerMove={movePointer} onPointerUp={up} onPointerCancel={up}
          onPointerDown={(e) => { if (drawing) down(e, null, "se", { x: 0, y: 0, w: 0, h: 0 }); }}
          className={`relative select-none ${drawing ? "cursor-crosshair touch-none" : ""}`} style={{ width: `${zoom * 100}%`, aspectRatio: `${original.width} / ${original.height}` }}>
          {/* a private object URL at its own size: nothing for the image optimizer to do */}
          {/* eslint-disable-next-line @next/next/no-img-element */}
          {urls[original.id] && <img src={urls[original.id]} alt="Uploaded photo" draggable={false} className="absolute inset-0 h-full w-full" />}
          {regions.filter((r) => r.source === original.id).map((r) => (
            <RegionBox key={r.key} region={r} on={r.key === selected} editable={editable} drawing={drawing} onSelect={onSelect} onDown={down} onKeys={keys} />
          ))}
          {draft && <div className="absolute border-2 border-dashed border-[#0A0A0A]" style={place(draft)} />}
        </div>
      </div>
      {children}
      <ul className="flex gap-3 overflow-x-auto pb-2" aria-label="Views">
        {regions.map((r) => {
          const from = originals.find((o) => o.id === r.source);
          return (
            <li key={r.key} className="w-[104px] shrink-0">
              <button type="button" aria-pressed={r.key === selected} onClick={() => { setOpen(r.source); onSelect(r.key); }} className="block w-full text-left">
                <span className={`flex h-[130px] items-center justify-center overflow-hidden rounded-lg bg-[#F1F1EE] ${r.key === selected ? "ring-2 ring-[#0A0A0A]" : ""}`}>
                  {from && urls[from.id] && <Crop url={urls[from.id]} width={from.width} height={from.height} box={r.box} rotation={r.rotation} />}
                </span>
                <span className="mt-1 block truncate text-xs font-medium">{roleText(r.role)}</span>
                <span className="block text-[11px] leading-4 text-ink-soft">
                  {[r.primary && "Main portrait", r.thumb && "Customer photo"].filter(Boolean).join(" · ")}
                </span>
                {r.flags.length > 0 && <span className="block text-[11px] leading-4 text-[#7A4B00]">{r.flags.map((f) => FLAG_TEXT[f] ?? "Check this view").filter((t, i, all) => all.indexOf(t) === i).join(", ")}</span>}
              </button>
            </li>
          );
        })}
      </ul>
    </div>
  );
}

const place = (b: Box) => ({ left: `${b.x * 100}%`, top: `${b.y * 100}%`, width: `${b.w * 100}%`, height: `${b.h * 100}%` });

function RegionBox({ region: r, on, editable, drawing, onSelect, onDown, onKeys }: {
  region: Region; on: boolean; editable: boolean; drawing: boolean; onSelect: (key: string) => void;
  onDown: (e: React.PointerEvent, key: string, handle: Handle, box: Box) => void; onKeys: (e: React.KeyboardEvent, r: Region) => void;
}) {
  return (
    <div role="button" tabIndex={0} aria-label={`${roleText(r.role)} view`} aria-pressed={on}
      onFocus={() => onSelect(r.key)} onKeyDown={(e) => onKeys(e, r)}
      onPointerDown={(e) => { if (drawing) return; onSelect(r.key); onDown(e, r.key, "move", r.box); }}
      className={`absolute outline-none ${drawing ? "pointer-events-none" : editable ? "cursor-move touch-none" : ""} ${on ? "z-10 border-2 border-[#0A0A0A] bg-white/10" : r.flags.length ? "border-2 border-[#D98A00]" : "border border-[#0A0A0A]/60"}`} style={place(r.box)}>
      <span className={`pointer-events-none absolute left-0 top-0 max-w-full truncate px-1 text-[10px] leading-4 ${on ? "bg-[#0A0A0A] text-white" : "bg-white/85"}`}>{roleText(r.role)}</span>
      {on && editable && (["nw", "ne", "sw", "se"] as const).map((h) => (
        <span key={h} onPointerDown={(e) => onDown(e, r.key, h, r.box)}
          className={`absolute h-4 w-4 rounded-full border-2 border-white bg-[#0A0A0A] ${h[0] === "n" ? "-top-2" : "-bottom-2"} ${h[1] === "w" ? "-left-2 " : "-right-2 "}${h === "nw" || h === "se" ? "cursor-nwse-resize" : "cursor-nesw-resize"}`} />
      ))}
    </div>
  );
}

/** The part of the picture inside the box, fitted into 104 x 130. */
function Crop({ url, width, height, box, rotation }: { url: string; width: number; height: number; box: Box; rotation: Rotation }) {
  const [w, h] = [box.w * width, box.h * height];
  const turned = rotation % 180 !== 0;
  const k = Math.min(104 / (turned ? h : w), 130 / (turned ? w : h));
  return (
    <span className="block shrink-0" style={{
      width: w * k, height: h * k, transform: `rotate(${rotation}deg)`, backgroundImage: `url(${url})`, backgroundRepeat: "no-repeat",
      backgroundSize: `${width * k}px ${height * k}px`, backgroundPosition: `${-box.x * width * k}px ${-box.y * height * k}px`,
    }} />
  );
}
