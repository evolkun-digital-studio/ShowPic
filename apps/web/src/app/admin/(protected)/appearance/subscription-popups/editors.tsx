"use client";

import { useRef, useState } from "react";
import { Frame, IMAGE_TYPES, PictureSliders } from "@/components/admin/PictureEditor";
import { Button, ErrorNote } from "@/components/ui";
import type { Picture } from "@/lib/auth-page";
import { pictureFor, type Content, type Device, type Group, type Sections } from "@/lib/subscription-popup";
import { Count, Limit, Panel, Pick, Rows, Text, Toggle, rowInput } from "./fields";
import { DEVICES, FEATURES, GROUPS, UPLOADS, call, send, type Choices, type Config, type Promotion } from "./types";

type Edit<T> = { value: T; onChange: (value: T) => void };

const SECTIONS: { id: keyof Sections; name: string }[] = [
  { id: "label", name: "Label" }, { id: "credits", name: "Credits" }, { id: "days", name: "Days" }, { id: "progress", name: "Credit progress bar" },
  { id: "features", name: "Feature list" }, { id: "plan", name: "Paid plan" }, { id: "secondary", name: "Second button" }, { id: "compare", name: "Compare plans link" }, { id: "footnote", name: "Small print" },
];

export function ContentEditor({ value: c, onChange }: Edit<Content>) {
  const set = (part: Partial<Content>) => onChange({ ...c, ...part });
  return (
    <div className="space-y-5">
      <div className="grid gap-4 sm:grid-cols-2">
        <Text label="Label" value={c.label} onChange={(label) => set({ label })} />
        <Text label="Heading" value={c.heading} onChange={(heading) => set({ heading })} />
      </div>
      <Text label="Description" long max={400} value={c.description} onChange={(description) => set({ description })} />
      <div className="grid gap-4 sm:grid-cols-2">
        <Text label="Credits title" value={c.credits_title} onChange={(credits_title) => set({ credits_title })} />
        <Text label="Credits text" max={400} value={c.credits_text} onChange={(credits_text) => set({ credits_text })} />
        <Text label="Days title" value={c.days_title} onChange={(days_title) => set({ days_title })} />
        <Text label="Days text" max={400} value={c.days_text} onChange={(days_text) => set({ days_text })} />
      </div>
      <div className="space-y-3">
        <Text label="Feature list title" value={c.features_title} onChange={(features_title) => set({ features_title })} />
        <Rows items={c.features} name="feature" add={() => ({ text: "", feature: null })} onChange={(features) => set({ features })}>
          {(item, change, i) => <>
            <input aria-label={`Feature ${i + 1}`} maxLength={120} value={item.text} onChange={(e) => change({ ...item, text: e.target.value })} className={rowInput} />
            <select aria-label={`When feature ${i + 1} is shown`} value={item.feature ?? ""} onChange={(e) => change({ ...item, feature: (e.target.value || null) as typeof item.feature })} className={`${rowInput} sm:max-w-[190px]`}>
              <option value="">Always shown</option>
              {FEATURES.map((f) => <option key={f.id} value={f.id}>Needs {f.name}</option>)}
            </select>
          </>}
        </Rows>
        <p className="text-xs text-ink-soft">A feature that needs something is hidden when the trial does not include it.</p>
      </div>
      <div className="grid gap-4 sm:grid-cols-2">
        <Text label="Main button" value={c.primary.label} onChange={(label) => set({ primary: { ...c.primary, label } })} />
        <Text label="Opens" max={500} hint="A page like /credits, or an https:// address" value={c.primary.href} onChange={(href) => set({ primary: { ...c.primary, href } })} />
        <Text label="Second button" value={c.secondary.label} onChange={(label) => set({ secondary: { ...c.secondary, label } })} />
        <Text label="Opens" max={500} hint="Empty closes the popup" value={c.secondary.href} onChange={(href) => set({ secondary: { ...c.secondary, href } })} />
        <Text label="Compare plans link" value={c.compare.label} onChange={(label) => set({ compare: { ...c.compare, label } })} />
        <Text label="Opens" max={500} hint="Hidden until this is filled in" value={c.compare.href} onChange={(href) => set({ compare: { ...c.compare, href } })} />
      </div>
      <Text label="Small print" max={400} value={c.footnote} onChange={(footnote) => set({ footnote })} />
      <fieldset>
        <legend className="text-sm">Show</legend>
        <div className="grid gap-x-6 sm:grid-cols-3">
          {SECTIONS.map((s) => <Toggle key={s.id} label={s.name} checked={c.sections[s.id]} onChange={(on) => set({ sections: { ...c.sections, [s.id]: on } })} />)}
        </div>
      </fieldset>
      <p className="text-xs text-ink-soft">These are replaced with each person’s own numbers: {"{credits}"} left, {"{trial_credits}"}, {"{trial_days}"}, {"{days_left}"}, {"{plan}"}.</p>
    </div>
  );
}

export function PlanEditor({ value: plan, onChange }: Edit<Config["plan"]>) {
  return (
    <Panel title="Paid plan" note="Shown where “Paid plan” is switched on. It stays hidden until it has a name, so nobody sees a price that is not real.">
      <div className="grid gap-4 sm:grid-cols-3">
        <Text label="Name" value={plan.name} onChange={(name) => onChange({ ...plan, name })} />
        <Text label="Price" hint="With its currency" value={plan.price} onChange={(price) => onChange({ ...plan, price })} />
        <Text label="Billing cycle" hint="For example: per month" value={plan.billing_cycle} onChange={(billing_cycle) => onChange({ ...plan, billing_cycle })} />
      </div>
      <Rows items={plan.features} name="benefit" add={() => ""} onChange={(features) => onChange({ ...plan, features })}>
        {(item, change, i) => <input aria-label={`Benefit ${i + 1}`} maxLength={120} value={item} onChange={(e) => change(e.target.value)} className={rowInput} />}
      </Rows>
    </Panel>
  );
}

const RATIO: Record<Device, string> = { desktop: "538/616", tablet: "596/300", mobile: "370/168" };

export function ImagesEditor({ value: images, defaults, uploading, onChange, onUpload }: Edit<Config["images"]> & { defaults: Config["images"]; uploading: Device | null; onUpload: (device: Device, file: File) => void }) {
  return (
    <div className="grid gap-6 lg:grid-cols-3">
      {DEVICES.map(({ id, name }) => <ImageEditor key={id} device={id} name={name} own={images[id]} picture={pictureFor(images, id)} fallback={defaults.desktop}
        busy={uploading !== null} loading={uploading === id} onUpload={(file) => onUpload(id, file)}
        onChange={(picture) => onChange({ ...images, [id]: id === "desktop" ? picture ?? defaults.desktop : picture })} />)}
    </div>
  );
}

function ImageEditor({ device, name, own, picture, fallback, busy, loading, onUpload, onChange }: {
  device: Device; name: string; own: Picture | null; picture: Picture; fallback: Picture; busy: boolean; loading: boolean; onUpload: (file: File) => void; onChange: (picture: Picture | null) => void;
}) {
  const file = useRef<HTMLInputElement>(null);
  return (
    <Panel title={name} note={own ? "Drag the photo to choose what stays in view." : "Uses the desktop photo. Drag it or upload another to change only this size."}>
      <Frame base={UPLOADS} picture={picture} label={picture.image === "none" ? "No photo" : picture.image === "default" ? "Default photo" : "Your photo"} ratio={RATIO[device]} className="w-full" disabled={busy} onChange={onChange} />
      <PictureSliders picture={picture} disabled={busy} onChange={onChange} />
      <input ref={file} type="file" accept={IMAGE_TYPES.join(",")} hidden onChange={(e) => { if (e.target.files?.[0]) onUpload(e.target.files[0]); e.target.value = ""; }} />
      <div className="flex flex-wrap gap-2">
        <Button type="button" variant="secondary" loading={loading} disabled={busy} onClick={() => file.current?.click()}>Upload photo</Button>
        {device !== "desktop" && own && <Button type="button" variant="ghost" disabled={busy} onClick={() => onChange(null)}>Use desktop photo</Button>}
        {device === "desktop" && picture.image !== "default" && <Button type="button" variant="ghost" disabled={busy} onClick={() => onChange(fallback)}>Restore default</Button>}
        {picture.image !== "none" && <Button type="button" variant="ghost" disabled={busy} onClick={() => onChange({ ...fallback, image: "none" })}>No photo</Button>}
      </div>
      <p className="text-xs text-ink-soft">JPEG, PNG or WebP up to 20 MB. It is resized and compressed for you.</p>
    </Panel>
  );
}

export function TrialEditor({ value: t, onChange, choices, onPriceSaved }: Edit<Config["trial"]> & { choices: Choices; onPriceSaved: (id: string, credits: number) => void }) {
  const set = (part: Partial<Config["trial"]>) => onChange({ ...t, ...part });
  const [domains, setDomains] = useState<string | null>(null);
  return (
    <div className="space-y-6">
      <Panel title="New trials" note="Credits and days are fixed when an account is created. Changing them here never alters an account that already exists.">
        <Toggle label="Give new accounts a free trial" hint="Switched off, new accounts start with no credits." checked={t.enabled} onChange={(enabled) => set({ enabled })} />
        <div className="grid gap-4 sm:grid-cols-2">
          <Count label="Free credits" min={0} max={1000} value={t.credits} onChange={(credits) => set({ credits })} />
          <Count label="Trial length in days" min={1} max={365} value={t.days} onChange={(days) => set({ days })} />
        </div>
        <Text label="Email domains without a trial" long max={4000} placeholder="example.com, example.org" hint="Separate them with commas or new lines. These accounts can still sign up."
          value={domains ?? t.blocked_domains.join(", ")}
          onChange={(text) => { setDomains(text); set({ blocked_domains: [...new Set(text.toLowerCase().split(/[\s,]+/).map((d) => d.replace(/^@/, "")).filter(Boolean))] }); }} />
      </Panel>
      <Panel title="What the trial includes" note="Checked by the server, and applied to every running trial as soon as you publish. Paid accounts and free accounts older than trials are not limited.">
        <div className="grid gap-x-6 sm:grid-cols-2">
          <Toggle label="Photoshoots" checked={t.photoshoots} onChange={(photoshoots) => set({ photoshoots })} />
          <Toggle label="Garment uploads" checked={t.uploads} onChange={(uploads) => set({ uploads })} />
          <Toggle label="Image downloads" checked={t.downloads} onChange={(downloads) => set({ downloads })} />
          <Toggle label="Stop new work when the trial ends" hint="Images, downloads and projects stay available." checked={t.block_after_expiry} onChange={(block_after_expiry) => set({ block_after_expiry })} />
        </div>
        <div className="grid gap-6 lg:grid-cols-3">
          <Limit label="Image tools" choices={choices.tools} value={t.tools} onChange={(tools) => set({ tools })} />
          <Limit label="Photography styles" choices={choices.styles} value={t.styles} onChange={(styles) => set({ styles })} />
          <Limit label="AI models" choices={choices.models} value={t.models} onChange={(models) => set({ models })} />
        </div>
      </Panel>
      <Prices presets={choices.presets} onSaved={onPriceSaved} />
      <GivePlan />
    </div>
  );
}

function Prices({ presets, onSaved }: { presets: Choices["presets"]; onSaved: (id: string, credits: number) => void }) {
  const [edited, setEdited] = useState<Record<string, number>>({});
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState("");
  const [error, setError] = useState<unknown>(null);
  const changed = presets.filter((p) => edited[p.id] !== undefined && edited[p.id] !== p.credits_per_image);
  async function save() {
    setBusy(true); setError(null); setNote("");
    try {
      for (const p of changed) { await call(`/presets/${p.id}`, send("PATCH", { credits_per_image: edited[p.id] })); onSaved(p.id, edited[p.id]); }
      setNote("Saved. New photoshoots use these prices.");
    } catch (reason) { setError(reason); } finally { setBusy(false); }
  }
  return (
    <Panel title="Credits per image" note="What one image costs, for trial and paid accounts alike. This is saved on its own and applies at once, without publishing.">
      <div className="grid grid-cols-2 gap-4 sm:grid-cols-3 lg:grid-cols-5">
        {presets.map((p) => <Count key={p.id} label={p.name} min={1} max={50} value={edited[p.id] ?? p.credits_per_image} onChange={(n) => { setNote(""); setEdited({ ...edited, [p.id]: n }); }} />)}
      </div>
      <ErrorNote error={error} />
      <div className="flex flex-wrap items-center gap-3"><Button type="button" variant="secondary" loading={busy} disabled={busy || !changed.length} onClick={() => void save()}>Save prices</Button><p role="status" className="text-sm">{note}</p></div>
    </Panel>
  );
}

function GivePlan() {
  const [email, setEmail] = useState("");
  const [busy, setBusy] = useState<"pro" | "free" | null>(null);
  const [note, setNote] = useState("");
  const [error, setError] = useState<unknown>(null);
  async function give(plan: "pro" | "free") {
    setBusy(plan); setError(null); setNote("");
    try {
      const done = await call<{ workspace: string }>("/plan", send("POST", { email: email.trim(), plan }));
      setNote(plan === "pro" ? `${done.workspace} is now on Pro. The trial limits and the popup no longer apply.` : `${done.workspace} is back on the free plan.`);
    } catch (reason) { setError(reason); } finally { setBusy(null); }
  }
  return (
    <Panel title="Change someone’s plan" note="There is no online checkout yet, so a customer who has paid you is moved to Pro here. It applies at once and does not add credits or take a payment.">
      <div className="max-w-[440px]"><Text label="Account email" type="email" max={254} value={email} onChange={(v) => { setEmail(v); setNote(""); }} /></div>
      <ErrorNote error={error} />
      <div className="flex flex-wrap items-center gap-2">
        <Button type="button" variant="secondary" loading={busy === "pro"} disabled={!!busy || !email.includes("@")} onClick={() => void give("pro")}>Move to Pro</Button>
        <Button type="button" variant="ghost" loading={busy === "free"} disabled={!!busy || !email.includes("@")} onClick={() => void give("free")}>Move to free</Button>
        <p role="status" className="text-sm">{note}</p>
      </div>
    </Panel>
  );
}

function Groups({ value, onChange }: Edit<Group[]>) {
  return (
    <fieldset>
      <legend className="text-sm">Who sees it</legend>
      <div className="grid gap-x-6 sm:grid-cols-2">{GROUPS.map((g) => <Toggle key={g.id} label={g.name} checked={value.includes(g.id)} onChange={(on) => onChange(on ? [...value, g.id] : value.filter((id) => id !== g.id))} />)}</div>
      <p className="mt-1 text-xs text-ink-soft">Accounts on a paid plan never see the popup.</p>
    </fieldset>
  );
}

export function DisplayEditor({ value: d, onChange }: Edit<Config["display"]>) {
  const set = (part: Partial<Config["display"]>) => onChange({ ...d, ...part });
  return (
    <div className="grid items-start gap-6 lg:grid-cols-2">
      <Panel title="When and to whom">
        <Toggle label="Show subscription popups" checked={d.enabled} onChange={(enabled) => set({ enabled })} />
        <Pick label="How often" value={d.frequency} onChange={(frequency) => set({ frequency })} options={[
          { id: "visit", name: "After every login and page refresh" }, { id: "session", name: "Once per login" }, { id: "first_login", name: "Only once, after the first login" }, { id: "daily", name: "At most once a day" }, { id: "custom", name: "Every few days" }]} />
        {d.frequency === "custom" && <Count label="Days between popups" min={1} max={365} value={d.every_days} onChange={(every_days) => set({ every_days })} />}
        <Toggle label="Also remind people after generating images" hint="Shows the credits left, once per generation." checked={d.after_generation} onChange={(after_generation) => set({ after_generation })} />
        <Groups value={d.groups} onChange={(groups) => set({ groups })} />
      </Panel>
      <Panel title="Look">
        <Toggle label="Close button and Escape key" hint="Always available when the second button is hidden." checked={d.dismissible} onChange={(dismissible) => set({ dismissible })} />
        <Toggle label="Blur the page behind" checked={d.blur} onChange={(blur) => set({ blur })} />
        <Count label="Background dimming in percent" min={0} max={90} value={d.overlay} onChange={(overlay) => set({ overlay })} />
        <Pick label="Entrance" value={d.animation} onChange={(animation) => set({ animation })} options={[{ id: "rise", name: "Rise and fade" }, { id: "fade", name: "Fade" }, { id: "none", name: "None" }]} />
      </Panel>
    </div>
  );
}

const local = (iso: string) => { const d = new Date(iso); return new Date(d.getTime() - d.getTimezoneOffset() * 60_000).toISOString().slice(0, 16); };

export function PromotionsEditor({ value: list, onChange, selected, onSelect, start }: Edit<Promotion[]> & { selected: string | null; onSelect: (id: string | null) => void; start: Content }) {
  const current = list.find((p) => p.id === selected);
  const set = (part: Partial<Promotion>) => onChange(list.map((p) => (p.id === selected ? { ...p, ...part } : p)));
  const date = (key: "starts_at" | "ends_at") => (value: string) => { if (value) set({ [key]: new Date(value).toISOString() }); };
  function add() {
    const now = Date.now();
    const made: Promotion = { id: crypto.randomUUID(), name: "New promotion", enabled: true, starts_at: new Date(now).toISOString(), ends_at: new Date(now + 7 * 86_400_000).toISOString(), groups: ["new", "trial", "exhausted", "expired", "existing"], content: structuredClone(start) };
    onChange([...list, made]);
    onSelect(made.id);
  }
  return (
    <Panel title="Promotions" note="Between its dates a promotion replaces the usual content for the people you choose. If two overlap, the first one is used.">
      {!!list.length && <ul className="divide-y divide-line border-y border-line">
        {list.map((p) => (
          <li key={p.id} className="flex flex-wrap items-center justify-between gap-x-4 py-1 text-sm">
            <span>{p.name}<span className="ml-3 text-ink-soft">{new Date(p.starts_at).toLocaleDateString()} to {new Date(p.ends_at).toLocaleDateString()}{!p.enabled && ", off"}</span></span>
            <span className="flex gap-4">
              <button type="button" aria-expanded={p.id === selected} className="min-h-[44px] underline underline-offset-4" onClick={() => onSelect(p.id === selected ? null : p.id)}>{p.id === selected ? "Done" : "Edit"}</button>
              <button type="button" aria-label={`Remove ${p.name}`} className="min-h-[44px] underline underline-offset-4" onClick={() => { onChange(list.filter((x) => x.id !== p.id)); if (p.id === selected) onSelect(null); }}>Remove</button>
            </span>
          </li>
        ))}
      </ul>}
      {list.length < 10 && <Button type="button" variant="secondary" onClick={add}>Add promotion</Button>}
      {current && <div className="space-y-5 pt-2">
        <div className="grid gap-4 sm:grid-cols-3">
          <Text label="Name" hint="Only you see this" value={current.name} onChange={(name) => set({ name })} />
          <Text label="Starts" type="datetime-local" value={local(current.starts_at)} onChange={date("starts_at")} />
          <Text label="Ends" type="datetime-local" value={local(current.ends_at)} onChange={date("ends_at")} />
        </div>
        <Toggle label="Switched on" checked={current.enabled} onChange={(enabled) => set({ enabled })} />
        <Groups value={current.groups} onChange={(groups) => set({ groups })} />
        <ContentEditor value={current.content} onChange={(content) => set({ content })} />
      </div>}
    </Panel>
  );
}
