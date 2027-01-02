"use client";

import Link from "next/link";
import { useState } from "react";
import { useAdmin } from "@/components/admin/AdminAccess";
import { ActionDialog, Choice, Head, Panel, Search, small, Table, Tag, usePage, type Column } from "@/components/admin/kit";
import type { AccountSession } from "@/lib/api";
import { adminApi } from "@/lib/admin-client";
import { deviceName, when } from "@/lib/when";

type Row = AccountSession & { user_id: string; email: string };

export default function SessionsPage() {
  const { can } = useAdmin();
  const [filters, setFilters] = useState<Record<string, string>>({});
  const [ending, setEnding] = useState<Row | null>(null);
  const list = usePage<Row>("/sessions", filters);
  const columns: Column<Row>[] = [
    { title: "Account", cell: (row) => can("users.view") ? <Link className="underline underline-offset-2" href={`/admin/users/${row.user_id}`}>{row.email}</Link> : row.email },
    { title: "Where", cell: (row) => row.kind === "admin" ? <Tag value="admin" label="Admin panel" /> : "Website" },
    { title: "Device", cell: (row) => <>{deviceName(row.user_agent)}{row.ip && <span className="block text-ink-soft">{row.ip}</span>}</> },
    { title: "Logged in", cell: (row) => when(row.created_at), className: "whitespace-nowrap" }, { title: "Last used", cell: (row) => when(row.last_seen_at), className: "whitespace-nowrap" }, { title: "2FA", cell: (row) => row.two_factor ? "Yes" : "No" },
    { title: "End", cell: (row) => row.current ? "This one" : can("sessions.revoke") ? <button type="button" className={small} onClick={() => setEnding(row)}>End session</button> : "—" },
  ];
  return <div className="space-y-5">
    <Head title="Sessions" text="Every open login, newest activity first." />
    <Panel><div className="mb-4 flex flex-wrap items-end gap-3"><Search label="Search by email" onChange={(q) => setFilters((current) => ({ ...current, q }))} />
      <Choice label="Where" value={filters.kind ?? ""} onChange={(kind) => setFilters((current) => ({ ...current, kind }))} options={[["", "Everywhere"], ["user", "Website"], ["admin", "Admin panel"]]} /></div>
      <Table list={list} columns={columns} empty="No open sessions." /></Panel>
    {ending && <ActionDialog title="End session" text={`${ending.email}, ${deviceName(ending.user_agent)}. This device is logged out at its next request.`} action="End session" destructive close={() => setEnding(null)} run={async (reason) => { await adminApi(`/sessions/${ending.id}/revoke`, "POST", { reason }); await list.refetch(); }} />}
  </div>;
}
