"use client";

import { useState } from "react";
import { useAdmin } from "@/components/admin/AdminAccess";
import { ActionDialog, field, Head, Panel, primary, Search, small, Table, Tag, usePage, type Column } from "@/components/admin/kit";
import { adminApi } from "@/lib/admin-client";
import { instant, when } from "@/lib/when";

type Entry = { id: string; email: string; reason: string; created_by: string | null; created_at: string; expires_at: string | null; active: boolean; removed_at: string | null; removed_by: string | null; removal_reason: string | null };

export default function BlacklistPage() {
  const { can } = useAdmin();
  const [filters, setFilters] = useState<Record<string, string | boolean>>({});
  const [adding, setAdding] = useState(false);
  const [removing, setRemoving] = useState<Entry | null>(null);
  const [email, setEmail] = useState("");
  const [until, setUntil] = useState("");
  const list = usePage<Entry>("/blacklist", filters);
  const columns: Column<Entry>[] = [
    { title: "Email", cell: (row) => <span className="font-medium">{row.email}</span> }, { title: "Reason", cell: (row) => row.reason, className: "max-w-72 break-words" }, { title: "Added", cell: (row) => <>{when(row.created_at)}<span className="block text-ink-soft">{row.created_by}</span></>, className: "whitespace-nowrap" },
    { title: "Until", cell: (row) => row.active ? when(row.expires_at, "No end") : <><Tag value="ended" label={row.removed_by ? "Removed" : "Expired"} /><span className="block text-ink-soft">{row.removed_by && `${row.removed_by}: ${row.removal_reason}`}</span></> },
    { title: "Remove", cell: (row) => row.active && can("blacklist.manage") ? <button type="button" className={small} onClick={() => setRemoving(row)}>Remove</button> : "—" },
  ];
  return <div className="space-y-5">
    <Head title="Email blacklist" text="These addresses cannot register, log in, use Google or accept an invitation. Visitors see a general message, never the reason.">{can("blacklist.manage") && <button type="button" className={primary} onClick={() => { setEmail(""); setUntil(""); setAdding(true); }}>Add email</button>}</Head>
    <Panel><div className="mb-4 flex flex-wrap items-center gap-4"><Search label="Search by email" onChange={(q) => setFilters((current) => ({ ...current, q }))} />
      <label className="flex items-center gap-2 text-sm"><input type="checkbox" className="h-4 w-4" checked={!!filters.history} onChange={(event) => setFilters((current) => ({ ...current, history: event.target.checked }))} />Show removed and expired</label></div>
      <Table list={list} columns={columns} empty="No email is blacklisted." /></Panel>
    {adding && <ActionDialog title="Blacklist an email" action="Blacklist" destructive close={() => setAdding(false)} text="If an account uses this address, its sessions end now." run={async (reason) => { await adminApi("/blacklist", "POST", { email, reason, expires_at: instant(until) }); await list.refetch(); }}>
      <label className="block space-y-1.5"><span>Email</span><input type="email" required className={field} value={email} onChange={(event) => setEmail(event.target.value)} /></label>
      <label className="block space-y-1.5"><span>Ends at, in your time. Leave empty for no end</span><input type="datetime-local" className={field} value={until} onChange={(event) => setUntil(event.target.value)} /></label></ActionDialog>}
    {removing && <ActionDialog title="Remove from the blacklist" action="Remove" close={() => setRemoving(null)} text={`${removing.email} can register and log in again. A block or suspension of the account is not lifted by this.`} run={async (reason) => { await adminApi(`/blacklist/${removing.id}/remove`, "POST", { reason }); await list.refetch(); }} />}
  </div>;
}
