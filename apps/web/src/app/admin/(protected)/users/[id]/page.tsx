"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useState } from "react";
import { ActionDialog, danger, Facts, field, Head, Panel, small, Table, Tag, usePage, words, type Column } from "@/components/admin/kit";
import { ErrorNote } from "@/components/ui";
import { adminApi } from "@/lib/admin-client";
import { FEATURES, PLAN_NAMES, type Status, type UserDetail } from "@/lib/admin-users";
import { deviceName, instant, when } from "@/lib/when";

type Row = { id: string } & Record<string, never>;
const text = (value: unknown) => (value === null || value === undefined || value === "" ? "—" : String(value));
const device = (row: Row) => <>{deviceName(row.user_agent)}{row.ip && <span className="block text-ink-soft">{row.ip}</span>}</>;
const json = (value: unknown) => (value ? <code className="block max-w-72 whitespace-pre-wrap break-words text-xs">{Object.entries(value).map(([key, entry]) => `${key}: ${typeof entry === "object" ? JSON.stringify(entry) : entry}`).join("\n")}</code> : "—");
const SECTIONS: Record<string, { title: string; empty: string; columns: Column<Row>[] }> = {
  logins: { title: "Logins", empty: "No logins recorded yet.", columns: [
    { title: "When", cell: (row) => when(row.created_at), className: "whitespace-nowrap" }, { title: "Event", cell: (row) => `${words(row.event)}${row.surface === "admin" ? " (admin panel)" : ""}` },
    { title: "Result", cell: (row) => row.success ? <Tag value="yes" label="Success" /> : <><Tag value="failed" /><span className="block text-ink-soft">{words(text(row.reason))}</span></> },
    { title: "Method", cell: (row) => `${words(text(row.auth_method))}${row.mfa ? " + 2FA" : ""}` }, { title: "Device", cell: device }] },
  sessions: { title: "Sessions", empty: "No sessions.", columns: [
    { title: "Device", cell: device }, { title: "Started", cell: (row) => when(row.created_at) }, { title: "Last used", cell: (row) => when(row.last_seen_at) },
    { title: "State", cell: (row) => row.revoked_at ? <>Ended {when(row.revoked_at)}<span className="block text-ink-soft">{text(row.revoke_reason)}</span></> : new Date(row.expires_at) < new Date() ? "Expired" : <Tag value="active" label="Open" /> }] },
  credits: { title: "Credits", empty: "No credit movements.", columns: [
    { title: "When", cell: (row) => when(row.created_at), className: "whitespace-nowrap" }, { title: "Type", cell: (row) => words(row.type) }, { title: "Amount", cell: (row) => <span className="tabular-nums">{Number(row.amount) > 0 ? "+" : ""}{row.amount}</span> }, { title: "Note", cell: (row) => text(row.note) }] },
  generations: { title: "Generations", empty: "Nothing generated yet.", columns: [
    { title: "When", cell: (row) => when(row.created_at), className: "whitespace-nowrap" }, { title: "Tool", cell: (row) => words(row.tool) }, { title: "Status", cell: (row) => <Tag value={row.status} /> }, { title: "Images", cell: (row) => `${row.num_images}, ${row.kept} kept` }, { title: "Problem", cell: (row) => text(row.error) }] },
  feedback: { title: "Feedback", empty: "No feedback.", columns: [
    { title: "When", cell: (row) => when(row.created_at), className: "whitespace-nowrap" }, { title: "Source", cell: (row) => words(row.source) }, { title: "Opinion", cell: (row) => row.label === null ? "—" : row.label ? "Good" : "Not good" }, { title: "Comment", cell: (row) => text(row.comment), className: "max-w-80 break-words" }] },
  security: { title: "Security events", empty: "No security events.", columns: [
    { title: "Last seen", cell: (row) => when(row.last_seen_at), className: "whitespace-nowrap" }, { title: "Severity", cell: (row) => <Tag value={row.severity} /> }, { title: "Event", cell: (row) => <>{words(row.type)}<span className="block text-ink-soft">{text(row.reason)}</span></> }, { title: "Times", cell: (row) => row.occurrences }, { title: "Review", cell: (row) => <Tag value={row.status} /> }] },
  restrictions: { title: "Restrictions", empty: "This account was never restricted.", columns: [
    { title: "When", cell: (row) => when(row.created_at), className: "whitespace-nowrap" }, { title: "Action", cell: (row) => <><Tag value={row.new_status} /><span className="block text-ink-soft">{(row.features as string[]).map(words).join(", ")}</span></> }, { title: "Reason", cell: (row) => text(row.reason) }, { title: "By", cell: (row) => text(row.by) },
    { title: "Until", cell: (row) => row.ended_at ? <>Ended {when(row.ended_at)}<span className="block text-ink-soft">{text(row.end_reason)}{row.ended_by && `, ${row.ended_by}`}</span></> : when(row.expires_at, "No end") }] },
  audit: { title: "Audit log", empty: "No changes recorded.", columns: [
    { title: "When", cell: (row) => when(row.created_at), className: "whitespace-nowrap" }, { title: "Action", cell: (row) => words(row.action) }, { title: "By", cell: (row) => text(row.by) }, { title: "Reason", cell: (row) => text(row.reason) }, { title: "Before", cell: (row) => json(row.before) }, { title: "After", cell: (row) => json(row.after) }] },
};

function Section({ id, name }: { id: string; name: string }) {
  const { columns, empty } = SECTIONS[name];
  return <Table list={usePage<Row>(`/users/${id}/${name}`, {})} columns={columns} empty={empty} />;
}

type Act = "restrict" | "suspend" | "block" | "reactivate" | "blacklist" | "credits" | "sessions";
const STATUS: Record<"restrict" | "suspend" | "block" | "reactivate", Status> = { restrict: "restricted", suspend: "suspended", block: "blocked", reactivate: "active" };
const TEXT: Record<Act, [title: string, text: string, action: string]> = {
  restrict: ["Restrict features", "The person stays logged in, but the chosen features stop working. Everything they made is kept.", "Restrict"],
  suspend: ["Suspend account", "Every session ends now and logging in stops working until the end you choose. Jobs that are still waiting do not run and their credits are returned.", "Suspend"],
  block: ["Block account", "Every session ends now and logging in stops working until somebody reactivates the account. Images, credits and subscription are kept.", "Block"],
  reactivate: ["Reactivate account", "The person can log in again and use every feature. A blacklist entry for their email is not removed by this.", "Reactivate"],
  blacklist: ["Blacklist this email", "Nobody can register or log in with this email address, also through Google or a password reset. Open sessions end now.", "Blacklist"],
  credits: ["Adjust credits", "Adds a correction to the credit history. Use a minus sign to take credits away.", "Adjust"],
  sessions: ["Log out everywhere", "Every open session of this person ends now. They can log in again.", "Log out everywhere"],
};

function Dialogs({ user, act, close, done }: { user: UserDetail; act: Act; close: () => void; done: () => void }) {
  const [features, setFeatures] = useState<string[]>(user.restricted_features);
  const [until, setUntil] = useState("");
  const [amount, setAmount] = useState("");
  const [title, explanation, action] = TEXT[act];
  const ends = act === "restrict" || act === "suspend" || act === "blacklist";
  async function run(reason: string) {
    if (act === "blacklist") await adminApi("/blacklist", "POST", { email: user.email, reason, expires_at: instant(until) });
    else if (act === "credits") await adminApi(`/users/${user.id}/credits`, "POST", { amount: Number(amount), reason });
    else if (act === "sessions") await adminApi(`/users/${user.id}/sessions/revoke`, "POST", { reason });
    else await adminApi(`/users/${user.id}/status`, "PUT", { status: STATUS[act], reason, features: act === "restrict" ? features : [], expires_at: ends ? instant(until) : null });
    done();
  }
  return <ActionDialog title={title} text={<><p className="break-words font-medium">{user.email}</p><p>{explanation}</p></>} action={action} destructive={act !== "reactivate" && act !== "credits"} close={close} run={run}
    ready={act === "restrict" ? features.length > 0 : act === "credits" ? Number.isInteger(Number(amount)) && Number(amount) !== 0 : true}>
    {act === "restrict" && <fieldset className="space-y-2"><legend className="mb-1">Turn off</legend>{FEATURES.map(([key, label]) => <label key={key} className="flex items-center gap-2.5"><input type="checkbox" className="h-4 w-4" checked={features.includes(key)} onChange={(event) => setFeatures((current) => event.target.checked ? [...current, key] : current.filter((entry) => entry !== key))} />{label}</label>)}</fieldset>}
    {ends && <label className="block space-y-1.5"><span>Ends at, in your time. Leave empty for no end</span><input type="datetime-local" className={field} value={until} onChange={(event) => setUntil(event.target.value)} /></label>}
    {act === "credits" && <label className="block space-y-1.5"><span>Credits. They have {user.credits?.toLocaleString() ?? "an unknown number"} now</span><input type="number" step={1} required className={field} value={amount} onChange={(event) => setAmount(event.target.value)} /></label>}
  </ActionDialog>;
}

export default function UserPage() {
  const { id } = useParams<{ id: string }>();
  const client = useQueryClient();
  const user = useQuery({ queryKey: ["admin-user", id], queryFn: () => adminApi<UserDetail>(`/users/${id}`) });
  const [tab, setTab] = useState("logins");
  const [act, setAct] = useState<Act | null>(null);
  const back = <Link href="/admin/users" className="text-sm underline underline-offset-4">All users</Link>;
  if (!user.data) return <div className="space-y-4">{back}{user.isError ? <ErrorNote error={user.error} /> : <p className="text-sm">Loading…</p>}</div>;
  const data = user.data;
  const buttons: [Act, string, boolean][] = [
    ["reactivate", "Reactivate", data.actions.includes("reactivate") && data.status !== "active"], ["restrict", "Restrict", data.actions.includes("restrict")], ["suspend", "Suspend", data.actions.includes("suspend")],
    ["block", "Block", data.actions.includes("block") && data.status !== "blocked"], ["blacklist", "Blacklist email", data.can_blacklist && !data.blacklisted], ["credits", "Adjust credits", data.can_adjust_credits], ["sessions", "Log out everywhere", data.can_revoke_sessions],
  ];
  return <div className="space-y-5">
    {back}
    <Head title={data.name || data.email} text={data.name ? data.email : undefined}>
      {buttons.filter(([, , shown]) => shown).map(([name, label]) => <button key={name} type="button" className={["suspend", "block", "blacklist"].includes(name) ? danger : small} onClick={() => setAct(name)}>{label}</button>)}
    </Head>
    <Panel><Facts items={[
      ["Status", <span key="s" className="flex flex-wrap gap-1.5"><Tag value={data.status} />{data.blacklisted && <Tag value="blocked" label="Email blacklisted" />}</span>],
      ...(data.status !== "active" ? [["Until", when(data.status_expires_at, "No end")]] as [string, string][] : []),
      ...(data.status === "restricted" ? [["Turned off", data.restricted_features.map(words).join(", ")]] as [string, string][] : []),
      ["Role", data.role === "user" ? "Customer" : words(data.role)], ["User ID", data.id], ["Workspace", data.workspace_name ?? "None"],
      ["Registered", when(data.created_at)], ["Last login", when(data.last_login_at)], ["Last active", when(data.last_active_at)],
      ["Email", data.email_verified ? `Verified ${when(data.email_verified_at)}` : "Not verified"], ["Login", `${data.provider === "google" ? "Google" : "Password"}${data.two_factor ? ", 2FA on" : ", 2FA off"}`],
      ...(data.plan ? [["Plan", `${PLAN_NAMES[data.plan] ?? data.plan}${data.trial_ends_at ? `, trial ends ${when(data.trial_ends_at)}` : ""}`]] as [string, string][] : []),
      ...(data.credits !== null ? [["Credits", `${data.credits.toLocaleString()} left, ${(data.credits_used ?? 0).toLocaleString()} spent`]] as [string, string][] : []),
      ...(data.generations ? [["Images", `${data.generations.succeeded} made, ${data.generations.failed} failed, ${data.generations.kept} kept`]] as [string, string][] : []),
      ...(data.failed_logins_30_days !== undefined ? [["Failed logins, 30 days", String(data.failed_logins_30_days)]] as [string, string][] : []),
    ]} /></Panel>
    <Panel>
      <div role="tablist" aria-label="Details" className="mb-4 flex gap-1.5 overflow-x-auto pb-1">{data.sections.map((name) => <button key={name} role="tab" type="button" id={`tab-${name}`} aria-selected={tab === name} aria-controls="section" onClick={() => setTab(name)} className={`${small} shrink-0 ${tab === name ? "!border-[#0A0A0A] !bg-[#0A0A0A] !text-white" : ""}`}>{SECTIONS[name].title}</button>)}</div>
      <div role="tabpanel" id="section" aria-labelledby={`tab-${tab}`}><Section key={tab} id={id} name={tab} /></div>
    </Panel>
    {act && <Dialogs key={act} user={data} act={act} close={() => setAct(null)} done={() => { void user.refetch(); void client.invalidateQueries({ predicate: ({ queryKey }) => String(queryKey[0]).startsWith("/users") }); }} />}
  </div>;
}
