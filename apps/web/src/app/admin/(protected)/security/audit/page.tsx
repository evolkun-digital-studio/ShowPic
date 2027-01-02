"use client";

import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useAdmin } from "@/components/admin/AdminAccess";
import { Choice, field, Head, Panel, Search, small, Table, usePage, words, type Column } from "@/components/admin/kit";
import { ErrorNote } from "@/components/ui";
import { adminApi, adminDownload, query } from "@/lib/admin-client";
import { when } from "@/lib/when";

type Entry = { id: string; by: string | null; action: string; entity: string; entity_id: string | null; before: unknown; after: unknown; reason: string | null; request_id: string | null; created_at: string };

const columns: Column<Entry>[] = [
  { title: "When", cell: (row) => when(row.created_at), className: "whitespace-nowrap" }, { title: "Who", cell: (row) => row.by ?? "System" },
  { title: "Action", cell: (row) => <span className="font-medium">{words(row.action)}{row.reason && <span className="block font-normal text-ink-soft">{row.reason}</span>}</span> },
  { title: "On", cell: (row) => <>{words(row.entity)}<span className="block max-w-40 truncate text-ink-soft" title={row.entity_id ?? undefined}>{row.entity_id}</span></> },
  { title: "Change", cell: (row) => row.before || row.after ? <details><summary className="cursor-pointer underline underline-offset-2">Show</summary><pre className="mt-1 max-w-80 whitespace-pre-wrap break-words text-xs">{row.before ? `Before: ${JSON.stringify(row.before, null, 1)}\n` : ""}{row.after ? `After: ${JSON.stringify(row.after, null, 1)}\n` : ""}Request: {row.request_id ?? "—"}</pre></details> : "—" },
];

export default function AuditPage() {
  const { can } = useAdmin();
  const [filters, setFilters] = useState<Record<string, string>>({});
  const [error, setError] = useState<unknown>(null);
  const set = (name: string) => (value: string) => setFilters((current) => ({ ...current, [name]: value }));
  const list = usePage<Entry>("/audit-logs", filters);
  const actions = useQuery({ queryKey: ["audit-actions"], queryFn: () => adminApi<string[]>("/audit-logs/actions") });
  return <div className="space-y-5">
    <Head title="Audit log" text="Who changed what, and why. Entries cannot be edited or deleted.">{can("audit_logs.export") && <button type="button" className={small} onClick={() => { setError(null); adminDownload(`/audit-logs/export${query(filters)}`).catch(setError); }}>Export this list (CSV)</button>}</Head>
    <ErrorNote error={error} />
    <Panel><div className="mb-4 flex flex-wrap items-end gap-3"><Search label="Search by administrator email" onChange={set("q")} />
      <Choice label="Action" value={filters.action ?? ""} onChange={set("action")} options={[["", "Any"], ...(actions.data ?? []).map((key): [string, string] => [key, words(key)])]} />
      <label className="grid gap-1 text-xs text-ink-soft">From (UTC day)<input type="date" className={field} value={filters.since ?? ""} onChange={(event) => set("since")(event.target.value)} /></label>
      <label className="grid gap-1 text-xs text-ink-soft">until<input type="date" className={field} value={filters.until ?? ""} onChange={(event) => set("until")(event.target.value)} /></label></div>
      <Table list={list} columns={columns} empty="No entries match these filters." /></Panel>
  </div>;
}
