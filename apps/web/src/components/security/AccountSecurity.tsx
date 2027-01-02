"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useSearchParams } from "next/navigation";
import { useState, type FormEvent } from "react";
import { CodeForm, Enrol, PLAIN, RecoveryCodes } from "@/components/security/TwoFactor";
import { ErrorNote } from "@/components/ui";
import { api, type AccountSession, type Proof } from "@/lib/api";
import { deviceName, when } from "@/lib/when";

const card = "dc-card content-surface space-y-4 p-5";
const heading = "text-[16px] font-semibold";

function PasswordForm({ submit }: { submit: (proof: Proof) => Promise<void> }) {
  const [password, setPassword] = useState("");
  const run = useMutation({ mutationFn: () => submit({ password }) });
  return (
    <form className="max-w-sm space-y-3" onSubmit={(event: FormEvent) => { event.preventDefault(); run.mutate(); }}>
      <label className="block space-y-2 text-sm"><span>Your password</span>
        <input type="password" autoComplete="current-password" required className={PLAIN.input} value={password} onChange={(event) => setPassword(event.target.value)} /></label>
      <ErrorNote error={run.error} />
      <button type="submit" className={PLAIN.primary} disabled={run.isPending}>Continue</button>
    </form>
  );
}

type Step = { name: "idle" } | { name: "prove"; for: "enrol" | "codes" | "off" } | { name: "enrol"; proof: Proof } | { name: "codes"; codes: string[] };

export function TwoFactorCard() {
  const client = useQueryClient();
  const status = useQuery({ queryKey: ["two-factor"], queryFn: api.twoFactor });
  const [step, setStep] = useState<Step>({ name: "idle" });
  const reload = () => client.invalidateQueries({ queryKey: ["two-factor"] });
  if (!status.data) return <div className={card}><p className={heading}>Two-factor authentication</p>{status.isError ? <ErrorNote error={status.error} /> : <p className="text-sm">Loading…</p>}</div>;
  if (!status.data.available) return null; // switched off on the server
  const { enabled, required, recovery_codes_left: left } = status.data;

  async function proven(proof: Proof, goal: "enrol" | "codes" | "off") {
    if (goal === "enrol") return setStep({ name: "enrol", proof });
    if (goal === "codes") setStep({ name: "codes", codes: (await api.newRecoveryCodes(proof)).recovery_codes });
    else { await api.disableTwoFactor(proof); setStep({ name: "idle" }); }
    await reload();
  }

  return (
    <div className={card}>
      <div>
        <p className={heading}>Two-factor authentication</p>
        <p className="mt-1 text-[14px] text-sp-text2">
          {enabled ? `On. Logging in needs a code from your authenticator app. ${left} recovery ${left === 1 ? "code" : "codes"} left.`
            : "Off. Turn it on to also ask for a code from your phone when someone logs in with your password."}
        </p>
      </div>
      {step.name === "idle" && (
        <div className="flex flex-wrap gap-2">
          <button type="button" className="dc-secondary" onClick={() => setStep({ name: "prove", for: "enrol" })}>{enabled ? "Use another phone" : "Turn on"}</button>
          {enabled && <button type="button" className="dc-secondary" onClick={() => setStep({ name: "prove", for: "codes" })}>New recovery codes</button>}
          {enabled && !required && <button type="button" className="dc-secondary" onClick={() => setStep({ name: "prove", for: "off" })}>Turn off</button>}
        </div>
      )}
      {step.name === "prove" && (enabled
        ? <div className="max-w-sm"><CodeForm submit={(code) => proven({ code }, step.for)} /></div>
        : <PasswordForm submit={(proof) => proven(proof, step.for)} />)}
      {step.name === "enrol" && <Enrol begin={() => api.enrollTwoFactor(step.proof)} confirm={async (code) => {
        setStep({ name: "codes", codes: (await api.confirmTwoFactor(code)).recovery_codes });
        await reload();
      }} />}
      {step.name === "codes" && <RecoveryCodes codes={step.codes} done={() => setStep({ name: "idle" })} />}
      {step.name !== "idle" && step.name !== "codes" && <button type="button" className={PLAIN.link} onClick={() => setStep({ name: "idle" })}>Cancel</button>}
    </div>
  );
}

export function SessionList({ sessions, end, busy }: { sessions: AccountSession[]; end?: (id: string) => void; busy?: boolean }) {
  return (
    <ul className="divide-y divide-black/10">
      {sessions.map((item) => (
        <li key={item.id} className="flex flex-wrap items-center gap-3 py-3 text-sm">
          <div className="min-w-0 flex-1">
            <p className="font-medium">{deviceName(item.user_agent)}{item.kind === "admin" && " · admin panel"}{item.current && " · this device"}</p>
            <p className="text-sp-text2">Logged in {when(item.created_at)} · last used {when(item.last_seen_at)}{item.ip && ` · ${item.ip}`}</p>
          </div>
          {end && !item.current && <button type="button" className={PLAIN.link} disabled={busy} onClick={() => end(item.id)}>Log out</button>}
        </li>
      ))}
    </ul>
  );
}

export function SessionsCard() {
  const client = useQueryClient();
  const sessions = useQuery({ queryKey: ["my-sessions"], queryFn: api.mySessions });
  const reload = () => client.invalidateQueries({ queryKey: ["my-sessions"] });
  const end = useMutation({ mutationFn: api.endSession, onSettled: reload });
  const others = useMutation({ mutationFn: api.endOtherSessions, onSettled: reload });
  return (
    <div className={card}>
      <p className={heading}>Where you are logged in</p>
      <ErrorNote error={sessions.error ?? end.error ?? others.error} />
      {sessions.data ? <SessionList sessions={sessions.data} end={end.mutate} busy={end.isPending} /> : !sessions.isError && <p className="text-sm">Loading…</p>}
      {(sessions.data?.length ?? 0) > 1 && <button type="button" className="dc-secondary" disabled={others.isPending} onClick={() => others.mutate()}>Log out everywhere else</button>}
    </div>
  );
}

export function GoogleCard() {
  const result = useSearchParams().get("google");
  const auth = useQuery({ queryKey: ["auth-page"], queryFn: api.authPage });
  const factor = useQuery({ queryKey: ["two-factor"], queryFn: api.twoFactor });
  const [asking, setAsking] = useState(false);
  if (!auth.data?.google) return null;
  const go = async (proof: Proof) => { window.location.assign((await api.linkGoogle(proof)).url); };
  return (
    <div className={card}>
      <div>
        <p className={heading}>Log in with Google</p>
        <p className="mt-1 text-[14px] text-sp-text2">Connect your Google account to log in with it. Your password keeps working.</p>
      </div>
      {result === "linked" && <p role="status" className="text-sm">Google is connected.</p>}
      {result === "failed" && <p role="alert" className={PLAIN.error}>This Google account could not be connected. It may belong to another Drapecam account.</p>}
      {!asking ? <button type="button" className="dc-secondary" onClick={() => setAsking(true)}>Connect Google</button>
        : factor.data?.enabled ? <div className="max-w-sm"><CodeForm submit={(code) => go({ code })} /></div> : <PasswordForm submit={go} />}
    </div>
  );
}
