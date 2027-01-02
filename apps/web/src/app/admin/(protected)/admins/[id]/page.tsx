"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useState } from "react";
import { useAdmin } from "@/components/admin/AdminAccess";
import { ActionDialog, danger, Facts, field, Head, Panel, primary, small, Tag, words } from "@/components/admin/kit";
import { ErrorNote } from "@/components/ui";
import { adminApi } from "@/lib/admin-client";
import { all, changes, defaults, editable, search, type AdminDetail, type Change, type Module } from "@/lib/admin-permissions";
import { when } from "@/lib/when";

const url = (id: string) => `/admins/${id}`;

function Permissions({ admin, registry, saved }: { admin: AdminDetail; registry: Module[]; saved: () => void }) {
  const [chosen, setChosen] = useState(() => new Set(admin.effective));
  const [text, setText] = useState("");
  const [saving, setSaving] = useState(false);
  const diff = changes(registry, admin.effective, chosen);
  const count = diff.granted.length + diff.revoked.length;
  const shown = search(editable(registry), text);
  const toggle = (keys: string[], on: boolean) => setChosen((current) => { const next = new Set(current); keys.forEach((key) => (on ? next.add(key) : next.delete(key))); return next; });
  const list = (title: string, actions: { key: string; label: string }[]) => actions.length > 0 && <div><p className="font-medium">{title}</p><ul className="list-disc pl-5">{actions.slice(0, 12).map(({ key }) => <li key={key}>{words(key)}</li>)}{actions.length > 12 && <li>and {actions.length - 12} more</li>}</ul></div>;
  return <Panel title="Permissions" action={<div className="flex flex-wrap gap-2">
    <button type="button" className={small} onClick={() => setChosen(all(registry))}>Give all</button>
    <button type="button" className={small} onClick={() => setChosen(new Set())}>Take all away</button>
    <button type="button" className={small} onClick={() => setChosen(defaults(registry))}>Back to defaults</button>
  </div>}>
    <p className="mb-3 text-sm text-ink-soft">Nothing changes until you save. Saved changes apply to their next click, without a new login.</p>
    <label><span className="sr-only">Search permissions</span><input type="search" className={field} placeholder="Search permissions" value={text} onChange={(event) => setText(event.target.value)} /></label>
    <div className="mt-4 grid gap-x-8 gap-y-5 md:grid-cols-2 xl:grid-cols-3">{shown.map((module) => {
      const keys = module.actions.map(({ key }) => key);
      const on = keys.filter((key) => chosen.has(key)).length;
      return <fieldset key={module.key} className="min-w-0 text-sm">
        <legend className="mb-1.5 flex w-full items-center justify-between gap-2 border-b border-line pb-1.5 font-medium">{module.label}
          <button type="button" className="text-xs font-normal underline underline-offset-2" onClick={() => toggle(keys, on < keys.length)}>{on < keys.length ? "All" : "None"}</button></legend>
        {module.actions.map((action) => {
          const has = chosen.has(action.key);
          return <label key={action.key} className="flex items-start gap-2.5 py-1"><input type="checkbox" className="mt-0.5 h-4 w-4 shrink-0" checked={has} onChange={(event) => toggle([action.key], event.target.checked)} />
            <span>{action.label}{action.sensitive && <span className="text-ink-soft"> · sensitive</span>}{has !== action.default && <span className="text-ink-soft"> · {has ? "added" : "removed"}</span>}</span></label>;
        })}
      </fieldset>;
    })}</div>
    {!shown.length && <p className="py-4 text-sm text-ink-soft">No permission matches this search.</p>}
    <div className="sticky bottom-0 mt-5 flex flex-wrap items-center justify-between gap-3 border-t border-line bg-white pt-4">
      <p role="status" className="text-sm">{count ? `${diff.granted.length} to add, ${diff.revoked.length} to remove` : "No unsaved changes"}</p>
      <span className="flex gap-2"><button type="button" className={small} disabled={!count} onClick={() => setChosen(new Set(admin.effective))}>Cancel</button><button type="button" className={primary} disabled={!count} onClick={() => setSaving(true)}>Save permissions</button></span>
    </div>
    {saving && <ActionDialog title="Save permissions" action="Save" close={() => setSaving(false)} text={<div className="space-y-2"><p>For {admin.email}:</p>{list("Added", diff.granted)}{list("Removed", diff.revoked)}</div>}
      run={async (reason) => { await adminApi(`${url(admin.id)}/permissions`, "PUT", { allowed: [...chosen], expected_revision: admin.revision, reason }); saved(); }} />}
  </Panel>;
}

type Act = "disable" | "enable" | "promote" | "demote" | "remove" | "reset-2fa" | "sessions";
const TEXT: Record<Act, [string, string, string]> = {
  disable: ["Disable this administrator", "Their sessions end now and they can no longer log in, here or on the website.", "Disable"],
  enable: ["Enable this administrator", "They can log in again with the permissions they had.", "Enable"],
  promote: ["Make super admin", "A super admin can do everything, including changing administrators and security settings.", "Make super admin"],
  demote: ["Make ordinary administrator", "They lose administrator management and security settings, and keep the default permissions.", "Change role"],
  remove: ["Remove admin access", "They become an ordinary customer. Their images and credits are kept. Coming back needs a new invitation.", "Remove access"],
  "reset-2fa": ["Reset two-factor authentication", "Only do this after checking through another channel that the request really comes from them. Their sessions end and the next login sets it up again.", "Reset 2FA"],
  sessions: ["Log out everywhere", "Every open session ends now. They can log in again.", "Log out everywhere"],
};

export default function AdminPage() {
  const { id } = useParams<{ id: string }>();
  const { me } = useAdmin();
  const router = useRouter();
  const client = useQueryClient();
  const admin = useQuery({ queryKey: ["admin", id], queryFn: () => adminApi<AdminDetail>(url(id)), refetchOnWindowFocus: false });
  const registry = useQuery({ queryKey: ["admin-registry"], queryFn: () => adminApi<Module[]>("/admins/registry"), staleTime: Infinity });
  const history = useQuery({ queryKey: ["admin-history", id], queryFn: () => adminApi<Change[]>(`${url(id)}/history`) });
  const [act, setAct] = useState<Act | null>(null);
  const reload = () => Promise.all([client.invalidateQueries({ queryKey: ["admin", id] }), client.invalidateQueries({ queryKey: ["admin-history", id] })]);
  const back = <Link href="/admin/admins" className="text-sm underline underline-offset-4">All administrators</Link>;
  if (!admin.data || !registry.data) return <div className="space-y-4">{back}{admin.error || registry.error ? <ErrorNote error={admin.error ?? registry.error} /> : <p className="text-sm">Loading…</p>}</div>;
  const data = admin.data;
  const own = me.user_id === data.id;
  const off = data.status === "blocked" || data.status === "suspended";

  async function run(reason: string) {
    if (act === "promote" || act === "demote" || act === "remove") await adminApi(`${url(id)}/role`, "PUT", { reason, role: act === "promote" ? "super_admin" : act === "demote" ? "admin" : "user" });
    else if (act === "sessions") await adminApi(`/users/${id}/sessions/revoke`, "POST", { reason });
    else await adminApi(`${url(id)}/${act}`, "POST", { reason });
    if (act === "remove") router.push("/admin/admins");
    else await reload();
  }
  const buttons: [Act, string, boolean][] = [[off ? "enable" : "disable", off ? "Enable" : "Disable", true], [data.role === "super_admin" ? "demote" : "promote", data.role === "super_admin" ? "Make ordinary administrator" : "Make super admin", true], ["sessions", "Log out everywhere", data.active_sessions > 0], ["reset-2fa", "Reset 2FA", data.two_factor && me.two_factor !== false], ["remove", "Remove admin access", true]];
  return <div className="space-y-5">
    {back}
    <Head title={data.name || data.email} text={data.name ? data.email : undefined}>{!own && buttons.filter(([, , shown]) => shown).map(([name, label]) => <button key={name} type="button" className={name === "disable" || name === "remove" ? danger : small} onClick={() => setAct(name)}>{label}</button>)}</Head>
    {own && <p className="text-sm">This is you. Another super admin has to change your role or status. <Link className="underline" href="/admin/account">Your own security</Link></p>}
    <Panel><Facts items={[["Role", <Tag key="r" value={data.role} />], ["Status", <Tag key="s" value={data.status} label={data.status === "blocked" ? "Disabled" : undefined} />], ["Two-factor authentication", me.two_factor === false ? "Switched off on this server" : data.two_factor ? "On" : "Set up at the next login"], ["Open sessions", data.active_sessions], ["Last login", when(data.last_login_at)], ["Last active", when(data.last_active_at)]]} /></Panel>
    {data.role === "super_admin" ? <Panel title="Permissions"><p className="text-sm">A super admin always has every permission.</p></Panel>
      : <Permissions key={data.revision} admin={data} registry={registry.data} saved={() => void reload()} />}
    <Panel title="Permission and role history">{history.isError ? <ErrorNote error={history.error} /> : !history.data?.length ? <p className="text-sm text-ink-soft">{history.data ? "No changes yet." : "Loading…"}</p> : <ul className="divide-y divide-line text-sm">{history.data.map((item) => <li key={item.id} className="py-2.5">
      <p><span className="font-medium">{words(item.action)}</span> · {when(item.created_at)} · {item.by ?? "server command"}</p>
      {item.reason && <p className="text-ink-soft">{item.reason}</p>}
      {(["granted", "revoked"] as const).map((kind) => { const keys = item.after?.[kind]; return Array.isArray(keys) && keys.length > 0 && <p key={kind} className="break-words text-ink-soft">{kind === "granted" ? "Added" : "Removed"}: {keys.join(", ")}</p>; })}
      {!!item.after?.role && <p className="text-ink-soft">{words(String(item.before?.role ?? "user"))} → {words(String(item.after.role))}</p>}
    </li>)}</ul>}</Panel>
    <p className="text-sm"><Link className="underline underline-offset-4" href={`/admin/users/${data.id}`}>Logins, sessions and audit log of this account</Link></p>
    {act && <ActionDialog title={TEXT[act][0]} text={<><p className="break-words font-medium">{data.email}</p><p>{TEXT[act][1]}</p></>} action={TEXT[act][2]} destructive={act !== "enable" && act !== "promote"} close={() => setAct(null)} run={run} />}
  </div>;
}
