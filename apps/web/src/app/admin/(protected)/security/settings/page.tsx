"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { useAdmin } from "@/components/admin/AdminAccess";
import { field, Head, Panel, primary } from "@/components/admin/kit";
import { ErrorNote } from "@/components/ui";
import { adminApi } from "@/lib/admin-client";
import { when } from "@/lib/when";

type Numbers = "user_session_days" | "admin_session_hours" | "admin_idle_minutes" | "failed_login_alert" | "failed_2fa_alert";
type Policy = Record<Numbers, number> & { require_user_2fa: boolean; revision: number; updated_at: string | null };
/** The API has the same limits (backend/app/security/policy.py). */
const FIELDS: [Numbers, string, string, number, number][] = [
  ["user_session_days", "Customers stay logged in for, days", "Then they log in again.", 1, 90],
  ["admin_session_hours", "Administrators stay logged in for, hours", "However active they are.", 1, 24],
  ["admin_idle_minutes", "Administrators are logged out after, minutes without activity", "Protects an unattended screen.", 5, 240],
  ["failed_login_alert", "Wrong passwords in 15 minutes before a security event", "Nobody is blocked by this.", 3, 50],
  ["failed_2fa_alert", "Wrong 2FA codes in 15 minutes before a security event", "Whoever enters them knows the password.", 3, 50],
];

function Form({ policy, saved }: { policy: Policy; saved: (next: Policy) => void }) {
  const twoFactor = useAdmin().me.two_factor !== false;
  const [values, setValues] = useState(policy);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [done, setDone] = useState(false);
  async function save(event: FormEvent) {
    event.preventDefault();
    setBusy(true); setError(null); setDone(false);
    const { revision, updated_at: _when, ...config } = values;
    void _when;
    try { const next = await adminApi<Policy>("/security/settings", "PUT", { ...config, expected_revision: revision }); setValues(next); saved(next); setDone(true); }
    catch (problem) { setError(problem); } finally { setBusy(false); }
  }
  return <form onSubmit={save} className="space-y-5 text-sm">
    {!twoFactor ? <p>Two-factor authentication is switched off on this server (TWO_FACTOR_ENABLED). Switch it on again before the site goes online.</p> : <label className="flex items-start gap-3"><input type="checkbox" className="mt-0.5 h-4 w-4" checked={values.require_user_2fa} onChange={(event) => setValues({ ...values, require_user_2fa: event.target.checked })} />
      <span><span className="font-medium">Customers must use two-factor authentication</span><span className="block text-ink-soft">Turning this on logs out every customer who has not used it. They set it up at their next login. Administrators always need it.</span></span></label>}
    <div className="grid gap-5 sm:grid-cols-2">{FIELDS.map(([key, label, hint, min, max]) => <label key={key} className="space-y-1.5"><span className="font-medium">{label}</span><input type="number" required min={min} max={max} className={field} value={Number.isNaN(values[key]) ? "" : values[key]} onChange={(event) => setValues({ ...values, [key]: event.target.valueAsNumber })} /><span className="block text-ink-soft">{hint} {min} to {max}.</span></label>)}</div>
    <ErrorNote error={error} />
    <div className="flex items-center gap-4"><button type="submit" className={primary} disabled={busy}>Save settings</button><span role="status">{done ? "Saved." : policy.updated_at ? `Last changed ${when(policy.updated_at)}` : ""}</span></div>
  </form>;
}

export default function SecuritySettingsPage() {
  const client = useQueryClient();
  const policy = useQuery({ queryKey: ["security-policy"], queryFn: () => adminApi<Policy>("/security/settings"), refetchOnWindowFocus: false });
  return <div className="space-y-5">
    <Head title="Security settings" text="Rules for logging in. Session lengths apply to new logins." />
    <Panel>{policy.data ? <Form policy={policy.data} saved={(next) => client.setQueryData(["security-policy"], next)} /> : policy.isError ? <ErrorNote error={policy.error} /> : <p className="text-sm">Loading…</p>}</Panel>
  </div>;
}
