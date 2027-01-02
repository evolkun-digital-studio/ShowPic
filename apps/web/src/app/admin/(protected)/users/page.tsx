"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import { useAdmin } from "@/components/admin/AdminAccess";
import { Choice, field, Head, Panel, Search, small, Table, Tag, usePage, type Column } from "@/components/admin/kit";
import { ErrorNote } from "@/components/ui";
import { adminApi, adminDownload, query } from "@/lib/admin-client";
import { PLAN_NAMES, type Metrics, type UserRow } from "@/lib/admin-users";
import { when } from "@/lib/when";

const METRICS: { title: string; items: [keyof Metrics, string][] }[] = [
  { title: "Accounts", items: [["total", "Total"], ["registered_today", "New today (UTC)"], ["registered_7_days", "New in 7 days"], ["registered_30_days", "New in 30 days"], ["verified", "Email verified"], ["unverified", "Email not verified"]] },
  { title: "Activity", items: [["active_daily", "Used in 24 hours"], ["active_monthly", "Used in 30 days"], ["logged_in_24_hours", "Logged in, 24 hours"], ["open_sessions", "Open sessions"], ["two_factor", "With 2FA"], ["open_security_events", "Open security events"]] },
  { title: "Status", items: [["status_active", "Active"], ["status_restricted", "Restricted"], ["status_suspended", "Suspended"], ["status_blocked", "Blocked"], ["blacklisted", "Blacklisted emails"], ["paid", "Paid plan"], ["trial", "In trial"]] },
];
const YES_NO: [string, string][] = [["", "Any"], ["true", "On"], ["false", "Off"]];
const columns: Column<UserRow>[] = [
  { title: "User", cell: (user) => <Link href={`/admin/users/${user.id}`} className="block min-w-44"><span className="font-medium underline underline-offset-2">{user.name || "No name"}</span><span className="block text-ink-soft">{user.email}</span></Link> },
  { title: "Status", cell: (user) => <span className="flex flex-col items-start gap-1"><Tag value={user.status} />{user.blacklisted && <Tag value="blocked" label="Blacklisted" />}</span> },
  { title: "Role", cell: (user) => user.role === "user" ? "Customer" : <Tag value={user.role} /> },
  { title: "Plan", cell: (user) => user.plan ? PLAN_NAMES[user.plan] ?? user.plan : "—" },
  { title: "Credits", cell: (user) => user.credits?.toLocaleString() ?? "—" },
  { title: "Login", cell: (user) => <>{user.provider === "google" ? "Google" : "Password"}{user.two_factor && <span className="block text-ink-soft">2FA on</span>}</> },
  { title: "Registered", cell: (user) => when(user.created_at), className: "whitespace-nowrap" },
  { title: "Last login", cell: (user) => when(user.last_login_at), className: "whitespace-nowrap" },
  { title: "Events", cell: (user) => user.flags ?? "—" },
];

export default function UsersPage() {
  const { can } = useAdmin();
  const metrics = useQuery({ queryKey: ["admin-user-metrics"], queryFn: () => adminApi<Metrics>("/users/metrics") });
  const [filters, setFilters] = useState<Record<string, string>>({ sort: "created_at", descending: "true" });
  const [problem, setProblem] = useState<unknown>(null);
  const [exporting, setExporting] = useState(false);
  const set = (name: string) => (value: string) => setFilters((current) => ({ ...current, [name]: value }));
  const list = usePage<UserRow>("/users", filters);

  return <div className="space-y-5">
    <Head title="Users" text="Everyone with an account. Times are in your time zone.">
      {can("users.export") && <button type="button" className={small} disabled={exporting} onClick={() => { setExporting(true); setProblem(null); adminDownload(`/users/export${query(filters)}`).catch(setProblem).finally(() => setExporting(false)); }}>{exporting ? "Exporting…" : "Export this list (CSV)"}</button>}
    </Head>
    <ErrorNote error={problem ?? metrics.error} />
    <div className="grid gap-4 lg:grid-cols-3">{METRICS.map(({ title, items }) => <Panel key={title} title={title}>
      <dl className="grid grid-cols-2 gap-x-4 gap-y-2 text-sm">{items.map(([key, label]) => <div key={key} className="flex items-baseline justify-between gap-2 border-b border-line pb-1.5"><dt className="text-[13px] text-ink-soft">{label}</dt><dd className="font-medium tabular-nums">{metrics.data ? metrics.data[key].toLocaleString() : "—"}</dd></div>)}</dl>
    </Panel>)}</div>
    <Panel>
      <div className="mb-4 flex flex-wrap items-end gap-3">
        <Search label="Search name, email or user ID" onChange={set("q")} />
        <Choice label="Status" value={filters.status ?? ""} onChange={set("status")} options={[["", "Any"], ["active", "Active"], ["restricted", "Restricted"], ["suspended", "Suspended"], ["blocked", "Blocked"]]} />
        <Choice label="Role" value={filters.role ?? ""} onChange={set("role")} options={[["", "Any"], ["user", "Customer"], ["admin", "Administrator"], ["super_admin", "Super admin"]]} />
        <Choice label="Plan" value={filters.plan ?? ""} onChange={set("plan")} options={[["", "Any"], ...Object.entries(PLAN_NAMES)]} />
        <Choice label="Login" value={filters.provider ?? ""} onChange={set("provider")} options={[["", "Any"], ["password", "Password"], ["google", "Google"]]} />
        <Choice label="2FA" value={filters.two_factor ?? ""} onChange={set("two_factor")} options={YES_NO} />
        <label className="grid gap-1 text-xs text-ink-soft">Registered from<input type="date" className={field} value={filters.registered_from ?? ""} onChange={(event) => set("registered_from")(event.target.value)} /></label>
        <label className="grid gap-1 text-xs text-ink-soft">until<input type="date" className={field} value={filters.registered_to ?? ""} onChange={(event) => set("registered_to")(event.target.value)} /></label>
        <Choice label="Sort by" value={`${filters.sort} ${filters.descending}`} onChange={(value) => { const [sort, descending] = value.split(" "); setFilters((current) => ({ ...current, sort, descending })); }}
          options={[["created_at true", "Newest first"], ["created_at false", "Oldest first"], ["last_login_at true", "Last login"], ["last_active_at true", "Last active"], ["email false", "Email"], ["name false", "Name"], ["credits true", "Most credits"]]} />
      </div>
      <Table list={list} columns={columns} empty="Nobody matches these filters." />
    </Panel>
  </div>;
}
