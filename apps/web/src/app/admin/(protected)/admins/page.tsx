"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useState, type FormEvent } from "react";
import { useAdmin } from "@/components/admin/AdminAccess";
import { ActionDialog, Choice, Dialog, field, Head, Panel, primary, Search, small, Table, Tag, usePage, type Column } from "@/components/admin/kit";
import { ErrorNote } from "@/components/ui";
import type { AdminRow, Invitation } from "@/lib/admin-permissions";
import { adminApi } from "@/lib/admin-client";
import { when } from "@/lib/when";

const columnsFor = (twoFactor: boolean): Column<AdminRow>[] => [
  { title: "Administrator", cell: (row) => <Link href={`/admin/admins/${row.id}`} className="block min-w-44"><span className="font-medium underline underline-offset-2">{row.name || "No name"}</span><span className="block text-ink-soft">{row.email}</span></Link> },
  { title: "Role", cell: (row) => <Tag value={row.role} /> },
  { title: "Status", cell: (row) => <Tag value={row.status} label={row.status === "blocked" ? "Disabled" : undefined} /> },
  { title: "Permissions", cell: (row) => row.role === "super_admin" ? "All" : <>{row.permissions}{(row.granted > 0 || row.revoked > 0) && <span className="block text-ink-soft">{row.granted} added, {row.revoked} removed</span>}</> },
  { title: "2FA", cell: (row) => row.two_factor ? <Tag value="yes" label="On" /> : <Tag value="medium" label={twoFactor ? "At next login" : "Off"} /> },
  { title: "Sessions", cell: (row) => row.active_sessions },
  { title: "Last login", cell: (row) => when(row.last_login_at), className: "whitespace-nowrap" },
  { title: "Account since", cell: (row) => when(row.created_at), className: "whitespace-nowrap" },
];

function Invite({ close, done }: { close: () => void; done: () => void }) {
  const twoFactor = useAdmin().me.two_factor !== false;
  const [email, setEmail] = useState("");
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [result, setResult] = useState<{ email: string; expires_at: string; email_sent: boolean; link: string | null }>();
  const [note, setNote] = useState("");
  async function send(event: FormEvent) {
    event.preventDefault();
    setBusy(true); setError(null);
    try { setResult(await adminApi("/admins/invitations", "POST", { email, name: name.trim() || null })); done(); }
    catch (problem) { setError(problem); } finally { setBusy(false); }
  }
  if (result) return <Dialog title="Invitation created" close={close}><div className="space-y-4 text-sm leading-6">
    {result.link ? <>
      <p>Email is not set up, so send this link to {result.email} yourself, over a private channel. It works once, until {when(result.expires_at)}, and is not shown again.</p>
      <textarea readOnly rows={3} aria-label="Invitation link" className="w-full rounded-lg border border-line bg-white p-3 font-mono text-xs" value={result.link} onFocus={(event) => event.target.select()} />
      <p role="status">{note}</p>
      <button type="button" className={primary} onClick={() => navigator.clipboard.writeText(result.link!).then(() => setNote("Copied."), () => setNote("Could not copy. Select the link and copy it."))}>Copy link</button>
    </> : <p>An invitation is on its way to {result.email}. It works once, until {when(result.expires_at)}.</p>}
  </div></Dialog>;
  return <Dialog title="Invite an administrator" close={close}>
    <form onSubmit={send} className="space-y-4 text-sm">
      <p className="leading-6">They choose their own password{twoFactor && " and set up two-factor authentication"}. They start with the default permissions.</p>
      <label className="block space-y-1.5"><span>Email</span><input type="email" required className={field} value={email} onChange={(event) => setEmail(event.target.value)} /></label>
      <label className="block space-y-1.5"><span>Name</span><input maxLength={200} className={field} value={name} onChange={(event) => setName(event.target.value)} /></label>
      <ErrorNote error={error} />
      <div className="flex justify-end gap-2"><button type="button" className={small} onClick={close}>Cancel</button><button type="submit" className={primary} disabled={busy}>Send invitation</button></div>
    </form>
  </Dialog>;
}

export default function AdminsPage() {
  const { me } = useAdmin();
  const client = useQueryClient();
  const [filters, setFilters] = useState<Record<string, string>>({ sort: "created_at", descending: "true" });
  const [inviting, setInviting] = useState(false);
  const [withdraw, setWithdraw] = useState<Invitation | null>(null);
  const set = (name: string) => (value: string) => setFilters((current) => ({ ...current, [name]: value }));
  const list = usePage<AdminRow>("/admins", filters);
  const invitations = useQuery({ queryKey: ["admin-invitations"], queryFn: () => adminApi<Invitation[]>("/admins/invitations") });
  const reload = () => client.invalidateQueries({ queryKey: ["admin-invitations"] });
  return <div className="space-y-5">
    <Head title="Administrators" text="People who can open this admin panel, and what each of them may do."><button type="button" className={primary} onClick={() => setInviting(true)}>Invite administrator</button></Head>
    <Panel>
      <div className="mb-4 flex flex-wrap items-end gap-3">
        <Search label="Search name or email" onChange={set("q")} />
        <Choice label="Role" value={filters.role ?? ""} onChange={set("role")} options={[["", "Any"], ["admin", "Administrator"], ["super_admin", "Super admin"]]} />
        <Choice label="Status" value={filters.status ?? ""} onChange={set("status")} options={[["", "Any"], ["active", "Active"], ["suspended", "Suspended"], ["blocked", "Disabled"]]} />
        <Choice label="Sort by" value={`${filters.sort} ${filters.descending}`} onChange={(value) => { const [sort, descending] = value.split(" "); setFilters((current) => ({ ...current, sort, descending })); }} options={[["created_at true", "Newest first"], ["last_login_at true", "Last login"], ["name false", "Name"], ["email false", "Email"]]} />
      </div>
      <Table list={list} columns={columnsFor(me.two_factor !== false)} empty="Nobody matches these filters." />
    </Panel>
    {invitations.isError && <ErrorNote error={invitations.error} />}
    {!!invitations.data?.length && <Panel title="Open invitations"><ul className="divide-y divide-line text-sm">{invitations.data.map((item) => <li key={item.id} className="flex flex-wrap items-center gap-3 py-2.5">
      <span className="min-w-0 flex-1 break-words">{item.email}<span className="block text-ink-soft">{item.expired ? "Expired" : "Works until"} {when(item.expires_at)}</span></span>
      <button type="button" className={small} onClick={() => setWithdraw(item)}>Withdraw</button></li>)}</ul></Panel>}
    {inviting && <Invite close={() => setInviting(false)} done={reload} />}
    {withdraw && <ActionDialog title="Withdraw invitation" text={`The link sent to ${withdraw.email} stops working.`} action="Withdraw" destructive needsReason={false} close={() => setWithdraw(null)} run={async () => { await adminApi(`/admins/invitations/${withdraw.id}`, "DELETE"); await reload(); }} />}
  </div>;
}
