"use client";

import { ArrowDown, ArrowUp, Trash2 } from "lucide-react";
import { useId, useState, type ReactNode } from "react";
import { cx } from "@/components/studio/StudioShell";
import type { Choice } from "./types";

const box = "w-full rounded-xl border border-line bg-white px-3.5 py-2.5 text-sm text-ink placeholder:text-ink-mute focus:border-ink focus:outline-none disabled:opacity-50";

export function Panel({ title, note, children }: { title: string; note?: ReactNode; children: ReactNode }) {
  return (
    <section className="content-surface space-y-4 rounded-[22px] border p-4 sm:p-6">
      <div><h2 className="text-lg font-medium">{title}</h2>{note && <p className="mt-1 max-w-[65ch] text-sm text-ink-soft">{note}</p>}</div>
      {children}
    </section>
  );
}

export function Text({ label, hint, value, onChange, long, max = 120, type = "text", ...rest }: {
  label: string; hint?: string; value: string; onChange: (value: string) => void; long?: boolean; max?: number; type?: string; placeholder?: string; disabled?: boolean;
}) {
  return (
    <label className="block min-w-0 text-sm">
      <span className="mb-1.5 block">{label}</span>
      {long ? <textarea rows={2} maxLength={max} value={value} onChange={(e) => onChange(e.target.value)} className={box} {...rest} />
        : <input type={type} maxLength={max} value={value} onChange={(e) => onChange(e.target.value)} className={cx(box, "min-h-[44px]")} {...rest} />}
      {hint && <span className="mt-1 block text-xs text-ink-soft">{hint}</span>}
    </label>
  );
}

/** Keeps what is typed until it is a whole number in range, so clearing the field does not jump to the minimum. */
export function Count({ label, hint, value, min, max, onChange, disabled }: { label: string; hint?: string; value: number; min: number; max: number; onChange: (value: number) => void; disabled?: boolean }) {
  const [typed, setTyped] = useState<string | null>(null);
  return (
    <label className="block min-w-0 text-sm">
      <span className="mb-1.5 block">{label}</span>
      <input type="number" inputMode="numeric" min={min} max={max} disabled={disabled} value={typed ?? value} className={cx(box, "min-h-[44px] tabular-nums")}
        onChange={(e) => { setTyped(e.target.value); const n = Number(e.target.value); if (e.target.value && Number.isInteger(n) && n >= min && n <= max) onChange(n); }}
        onBlur={() => setTyped(null)} />
      <span className="mt-1 block text-xs text-ink-soft">{hint ?? `${min} to ${max}`}</span>
    </label>
  );
}

export function Pick<T extends string>({ label, value, options, onChange }: { label: string; value: T; options: { id: T; name: string }[]; onChange: (value: T) => void }) {
  return (
    <label className="block min-w-0 text-sm">
      <span className="mb-1.5 block">{label}</span>
      <select value={value} onChange={(e) => onChange(e.target.value as T)} className={cx(box, "min-h-[44px]")}>{options.map((o) => <option key={o.id} value={o.id}>{o.name}</option>)}</select>
    </label>
  );
}

export function Toggle({ label, hint, checked, onChange }: { label: string; hint?: string; checked: boolean; onChange: (checked: boolean) => void }) {
  return (
    <label className="flex min-h-[44px] cursor-pointer items-start gap-3 py-1.5 text-sm lg:min-h-[36px]">
      <input type="checkbox" checked={checked} onChange={(e) => onChange(e.target.checked)} className="mt-0.5 h-[18px] w-[18px] shrink-0 accent-[#FF0049]" />
      <span>{label}{hint && <span className="block text-xs text-ink-soft">{hint}</span>}</span>
    </label>
  );
}

export function Segments<T extends string>({ label, value, options, onChange }: { label: string; value: T; options: { id: T; name: string }[]; onChange: (value: T) => void }) {
  return (
    <div role="group" aria-label={label} className="flex flex-wrap gap-1">
      {options.map((o) => (
        <button key={o.id} type="button" aria-pressed={o.id === value} onClick={() => onChange(o.id)}
          className={cx("min-h-[44px] rounded-full px-4 text-sm lg:min-h-[38px]", o.id === value ? "bg-[#16151a] text-white" : "text-ink-soft hover:bg-black/5")}>{o.name}</button>
      ))}
    </div>
  );
}

/** Everything, or a chosen few. */
export function Limit({ label, choices, value, onChange }: { label: string; choices: Choice[]; value: string[] | null; onChange: (value: string[] | null) => void }) {
  const name = useId();
  const [find, setFind] = useState("");
  const shown = choices.filter((c) => c.name.toLowerCase().includes(find.toLowerCase()));
  return (
    <fieldset className="min-w-0 text-sm">
      <legend className="mb-1">{label}</legend>
      <div className="flex flex-wrap gap-x-6">
        {[true, false].map((all) => (
          <label key={String(all)} className="flex min-h-[44px] items-center gap-2 lg:min-h-[34px]">
            <input type="radio" name={name} checked={(value === null) === all} onChange={() => onChange(all ? null : [])} className="h-[18px] w-[18px] accent-[#FF0049]" />
            {all ? "All" : `Only selected${value ? ` (${value.length})` : ""}`}
          </label>
        ))}
      </div>
      {value && <>
        {choices.length > 8 && <input type="search" aria-label={`Search ${label.toLowerCase()}`} placeholder="Search" value={find} onChange={(e) => setFind(e.target.value)} className={cx(box, "mt-1")} />}
        <div className="mt-2 max-h-56 overflow-y-auto rounded-xl border border-line px-3 py-1">
          {shown.map((c) => <Toggle key={c.id} label={c.name} checked={value.includes(c.id)} onChange={(on) => onChange(on ? [...value, c.id] : value.filter((id) => id !== c.id))} />)}
          {!shown.length && <p className="py-3 text-ink-soft">{choices.length ? "No match." : "There is nothing to choose from yet."}</p>}
        </div>
      </>}
    </fieldset>
  );
}

const icon = "grid h-11 w-9 shrink-0 place-items-center rounded-lg text-ink-soft hover:bg-black/5 disabled:opacity-30 lg:h-9";

/** Add, edit, remove and reorder rows. */
export function Rows<T>({ items, name, max = 12, add, onChange, children }: {
  items: T[]; name: string; max?: number; add: () => T; onChange: (items: T[]) => void; children: (item: T, set: (item: T) => void, index: number) => ReactNode;
}) {
  const swap = (a: number, b: number) => { const next = [...items]; [next[a], next[b]] = [next[b], next[a]]; onChange(next); };
  return (
    <div className="space-y-2">
      {items.map((item, i) => (
        <div key={i} className="flex items-center gap-1">
          <div className="grid min-w-0 flex-1 gap-2 sm:flex">{children(item, (next) => onChange(items.map((old, at) => (at === i ? next : old))), i)}</div>
          <button type="button" aria-label={`Move ${name} ${i + 1} up`} disabled={!i} onClick={() => swap(i, i - 1)} className={icon}><ArrowUp size={16} aria-hidden /></button>
          <button type="button" aria-label={`Move ${name} ${i + 1} down`} disabled={i === items.length - 1} onClick={() => swap(i, i + 1)} className={icon}><ArrowDown size={16} aria-hidden /></button>
          <button type="button" aria-label={`Remove ${name} ${i + 1}`} onClick={() => onChange(items.filter((_, at) => at !== i))} className={icon}><Trash2 size={16} aria-hidden /></button>
        </div>
      ))}
      {items.length < max && <button type="button" onClick={() => onChange([...items, add()])} className="min-h-[44px] text-sm underline underline-offset-4 lg:min-h-[36px]">Add {name}</button>}
    </div>
  );
}
export const rowInput = cx(box, "min-h-[44px] min-w-0 sm:flex-1");
