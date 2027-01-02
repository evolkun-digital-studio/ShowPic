"use client";

import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import { X } from "lucide-react";
import { ErrorNote, Spinner } from "@/components/ui";
import { adminApi, query } from "@/lib/admin-client";

/** Small parts shared by the user, administrator and security pages. */
export const field = "h-10 w-full rounded-lg border border-line bg-white px-3 text-sm text-[#0A0A0A]";
export const small = "inline-flex min-h-10 items-center justify-center gap-2 rounded-full border border-line bg-white px-4 text-[13px] font-medium text-[#0A0A0A] hover:border-[#0A0A0A] disabled:cursor-not-allowed disabled:opacity-45";
export const danger = `${small} !text-red-700 hover:!border-red-700`;
export const primary = "btn-dark inline-flex min-h-10 items-center justify-center gap-2 px-5 text-[13px] font-semibold disabled:opacity-45";

export function Head({ title, text, children }: { title: string; text?: string; children?: ReactNode }) {
  return (
    <header className="mb-5 flex flex-wrap items-end justify-between gap-3">
      <div><h1 className="text-2xl font-medium">{title}</h1>{text && <p className="mt-1 max-w-prose text-sm text-ink-soft">{text}</p>}</div>
      {children && <div className="flex flex-wrap gap-2">{children}</div>}
    </header>
  );
}

export const Panel = ({ title, children, action }: { title?: string; children: ReactNode; action?: ReactNode }) => (
  <section className="content-surface rounded-xl border p-5">
    {(title || action) && <div className="mb-3 flex flex-wrap items-center justify-between gap-3">{title && <h2 className="font-medium">{title}</h2>}{action}</div>}
    {children}
  </section>
);

const TONES: Record<string, string> = {
  active: "bg-[#E3F1E7] text-[#14532D]", resolved: "bg-[#E3F1E7] text-[#14532D]", yes: "bg-[#E3F1E7] text-[#14532D]",
  restricted: "bg-[#FFF1CC] text-[#6B4A00]", medium: "bg-[#FFF1CC] text-[#6B4A00]", under_review: "bg-[#FFF1CC] text-[#6B4A00]",
  suspended: "bg-[#FFE4D6] text-[#8A3209]", high: "bg-[#FFE4D6] text-[#8A3209]",
  blocked: "bg-[#FBDCDC] text-[#8C1D18]", critical: "bg-[#8C1D18] text-white", failed: "bg-[#FBDCDC] text-[#8C1D18]",
};
export const words = (value: string) => { const text = value.replace(/[_.]/g, " "); return text.charAt(0).toUpperCase() + text.slice(1); };
export const Tag = ({ value, label }: { value: string; label?: string }) => (
  <span className={`inline-block whitespace-nowrap rounded-full px-2.5 py-0.5 text-xs font-medium ${TONES[value] ?? "bg-[#ECECE8] text-[#2B2F33]"}`}>{label ?? words(value)}</span>
);

/** Native modal: focus stays inside and Escape closes it. */
export function Dialog({ title, close, children }: { title: string; close: () => void; children: ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => { const node = ref.current; if (node && !node.open) node.showModal(); return () => node?.close(); }, []);
  return (
    <dialog ref={ref} aria-label={title} onCancel={(event) => { event.preventDefault(); close(); }}
      className="content-surface m-auto max-h-[88dvh] w-[min(480px,calc(100vw-32px))] overflow-y-auto rounded-2xl border p-6 backdrop:bg-black/40">
      <div className="mb-4 flex items-start justify-between gap-4">
        <h2 className="text-lg font-medium">{title}</h2>
        <button type="button" aria-label="Close" onClick={close} className="-m-2 grid h-10 w-10 place-items-center rounded-full hover:bg-black/5"><X size={18} aria-hidden /></button>
      </div>
      {children}
    </dialog>
  );
}

/** Says what will happen, asks for the reason that goes into the audit log, and runs it. */
export function ActionDialog({ title, text, action, destructive, close, run, children, needsReason = true, ready = true }: {
  title: string; text: ReactNode; action: string; destructive?: boolean; close: () => void; run: (reason: string) => Promise<unknown>; children?: ReactNode; needsReason?: boolean; ready?: boolean;
}) {
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try { await run(reason.trim()); close(); } catch (problem) { setError(problem); setBusy(false); }
  }
  return (
    <Dialog title={title} close={close}>
      <form onSubmit={submit} className="space-y-4 text-sm">
        <div className="leading-6">{text}</div>
        {children}
        {needsReason && <label className="block space-y-1.5"><span>Reason, for the audit log</span>
          <textarea required minLength={3} maxLength={500} rows={3} value={reason} onChange={(event) => setReason(event.target.value)} className="w-full rounded-lg border border-line bg-white px-3 py-2" /></label>}
        <ErrorNote error={error} />
        <div className="flex justify-end gap-2">
          <button type="button" className={small} onClick={close}>Cancel</button>
          <button type="submit" disabled={busy || !ready} className={destructive ? danger : primary}>{busy && <Spinner />}{action}</button>
        </div>
      </form>
    </Dialog>
  );
}

export type Page<T> = { total: number; items: T[] };
export type Column<T> = { title: string; cell: (row: T) => ReactNode; className?: string };
export type Filters = Record<string, string | number | boolean | undefined>;

/** One page of a server-side list. The filters are part of the key, so nothing stale is shown for new ones. */
export function usePage<T>(path: string, filters: Filters, size = 25) {
  const key = JSON.stringify(filters);
  const [at, setAt] = useState({ key, page: 1 });
  const page = at.key === key ? at.page : 1; // new filters start at the first page again
  const result = useQuery({
    queryKey: [path, filters, page, size],
    queryFn: () => adminApi<Page<T>>(path + query({ ...filters, page, size })),
    placeholderData: keepPreviousData,
    staleTime: 0,
  });
  return { ...result, page, size, setPage: (next: number) => setAt({ key, page: next }) };
}

export function Table<T extends { id: string }>({ list, columns, empty }: { list: ReturnType<typeof usePage<T>>; columns: Column<T>[]; empty: string }) {
  if (list.isError) return <div className="space-y-3"><ErrorNote error={list.error} /><button type="button" className={small} onClick={() => list.refetch()}>Try again</button></div>;
  if (!list.data) return <div aria-busy className="space-y-2" role="status"><span className="sr-only">Loading</span>{Array.from({ length: 5 }, (_, i) => <div key={i} className="h-10 animate-pulse rounded-lg bg-black/5" />)}</div>;
  const { items, total } = list.data;
  if (!items.length) return <p className="py-6 text-center text-sm text-ink-soft">{empty}</p>;
  const last = Math.max(1, Math.ceil(total / list.size));
  return <>
    <div className={`overflow-x-auto transition-opacity ${list.isPlaceholderData ? "opacity-50" : ""}`}>
      <table className="w-full border-collapse text-left text-[13px]">
        <thead><tr>{columns.map((column) => <th key={column.title} scope="col" className="whitespace-nowrap border-b border-line px-2.5 py-2 font-medium text-ink-soft first:pl-0">{column.title}</th>)}</tr></thead>
        <tbody>{items.map((row) => <tr key={row.id} className="border-b border-line align-top last:border-0">{columns.map((column) => <td key={column.title} className={`px-2.5 py-2.5 first:pl-0 ${column.className ?? ""}`}>{column.cell(row)}</td>)}</tr>)}</tbody>
      </table>
    </div>
    <div className="mt-3 flex flex-wrap items-center justify-between gap-3 text-[13px] text-ink-soft">
      <span>{((list.page - 1) * list.size + 1).toLocaleString()}–{((list.page - 1) * list.size + items.length).toLocaleString()} of {total.toLocaleString()}</span>
      {last > 1 && <span className="flex gap-2">
        <button type="button" className={small} disabled={list.page === 1} onClick={() => list.setPage(list.page - 1)}>Previous</button>
        <button type="button" className={small} disabled={list.page >= last} onClick={() => list.setPage(list.page + 1)}>Next</button>
      </span>}
    </div>
  </>;
}

/** Waits for a pause in typing before the list is asked again. */
export function Search({ label, onChange }: { label: string; onChange: (value: string) => void }) {
  const [text, setText] = useState("");
  const latest = useRef(onChange);
  useEffect(() => { latest.current = onChange; });
  useEffect(() => { const timer = setTimeout(() => latest.current(text.trim()), 300); return () => clearTimeout(timer); }, [text]);
  return <label className="min-w-52 flex-1"><span className="sr-only">{label}</span><input type="search" className={field} placeholder={label} value={text} onChange={(event) => setText(event.target.value)} /></label>;
}

export function Choice({ label, value, options, onChange }: { label: string; value: string; options: [string, string][]; onChange: (value: string) => void }) {
  return <label className="grid gap-1 text-xs text-ink-soft">{label}<select className={`${field} min-w-32`} value={value} onChange={(event) => onChange(event.target.value)}>{options.map(([key, text]) => <option key={key} value={key}>{text}</option>)}</select></label>;
}

export function Facts({ items }: { items: [string, ReactNode][] }) {
  return <dl className="grid gap-x-8 gap-y-3 text-sm sm:grid-cols-2 lg:grid-cols-3">{items.map(([name, value]) => <div key={name}><dt className="text-xs text-ink-soft">{name}</dt><dd className="mt-0.5 break-words">{value}</dd></div>)}</dl>;
}
