"use client";

import { useEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import type { TwoFactorSetup } from "@/lib/api";

/** The page decides how its own fields and buttons look. */
export type Look = { input: string; primary: string; link: string; error: string };
export const PLAIN: Look = {
  input: "block h-11 w-full rounded-xl border border-[#D9D9D4] bg-white px-3.5 text-sm text-[#0A0A0A] outline-none focus:border-[#0A0A0A]",
  primary: "btn-dark inline-flex min-h-11 items-center justify-center px-5 text-sm font-semibold disabled:opacity-60",
  link: "text-sm underline underline-offset-4",
  error: "text-sm text-red-700",
};

const message = (error: unknown) => (error instanceof Error ? error.message : "Something went wrong. Please try again.");

/** Asks for a code from the authenticator app, or a recovery code. */
export function CodeForm({ submit, label = "Confirm", recovery = true, look = PLAIN, children }: {
  submit: (code: string) => Promise<void>; label?: string; recovery?: boolean; look?: Look; children?: ReactNode;
}) {
  const [code, setCode] = useState("");
  const [useRecovery, setUseRecovery] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const field = useRef<HTMLInputElement>(null);
  useEffect(() => { field.current?.focus(); }, [useRecovery]);

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    event.stopPropagation();
    if (busy) return;
    setBusy(true);
    setError("");
    try { await submit(code.trim()); }
    catch (reason) { setError(message(reason)); setCode(""); field.current?.focus(); }
    finally { setBusy(false); }
  }

  return (
    <form onSubmit={onSubmit} className="space-y-4" aria-busy={busy}>
      {children}
      <label className="block space-y-2 text-sm">
        <span>{useRecovery ? "Recovery code" : "6-digit code"}</span>
        <input ref={field} className={look.input} value={code} onChange={(event) => setCode(event.target.value)} required autoComplete="one-time-code"
          inputMode={useRecovery ? "text" : "numeric"} pattern={useRecovery ? undefined : "[0-9 ]{6,7}"} maxLength={useRecovery ? 40 : 7}
          spellCheck={false} autoCapitalize="none" aria-invalid={!!error} />
      </label>
      {error && <p role="alert" className={look.error}>{error}</p>}
      <button type="submit" disabled={busy} className={look.primary}>{busy ? "Checking…" : label}</button>
      {recovery && (
        <p><button type="button" className={look.link} onClick={() => { setUseRecovery((value) => !value); setCode(""); setError(""); }}>
          {useRecovery ? "Use the authenticator app" : "Use a recovery code"}
        </button></p>
      )}
    </form>
  );
}

/** For sensitive changes while two-factor authentication is switched off on the server. */
export function PasswordForm({ submit }: { submit: (password: string) => Promise<void> }) {
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    event.stopPropagation();
    if (busy) return;
    setBusy(true);
    setError("");
    try { await submit(password); }
    catch (reason) { setError(message(reason)); setPassword(""); }
    finally { setBusy(false); }
  }
  return (
    <form onSubmit={onSubmit} className="space-y-4" aria-busy={busy}>
      <p className="text-sm">This change needs your password. You will not be asked again for ten minutes.</p>
      <label className="block space-y-2 text-sm"><span>Your password</span>
        <input type="password" autoComplete="current-password" required autoFocus className={PLAIN.input} value={password} onChange={(event) => setPassword(event.target.value)} aria-invalid={!!error} /></label>
      {error && <p role="alert" className={PLAIN.error}>{error}</p>}
      <button type="submit" disabled={busy} className={PLAIN.primary}>{busy ? "Checking…" : "Confirm"}</button>
    </form>
  );
}

/** Connects an authenticator app: QR code, then a first code to prove that it works. */
export function Enrol({ begin, confirm, look = PLAIN }: {
  begin: () => Promise<TwoFactorSetup>; confirm: (code: string) => Promise<void>; look?: Look;
}) {
  const [setup, setSetup] = useState<TwoFactorSetup>();
  const [error, setError] = useState("");
  const started = useRef(false);
  useEffect(() => {
    if (started.current) return; // every call makes a new secret; Strict Mode runs effects twice
    started.current = true;
    begin().then(setSetup).catch((reason) => setError(message(reason)));
  }, [begin]);

  if (error) return <p role="alert" className={look.error}>{error}</p>;
  if (!setup) return <p className="text-sm">Preparing the setup…</p>;
  return (
    <div className="space-y-4 text-sm leading-6">
      <p>Scan this with an authenticator app, such as Google Authenticator, 1Password or Microsoft Authenticator.</p>
      <div role="img" aria-label="QR code for your authenticator app" className="w-fit rounded-xl bg-white p-2 [&_svg]:h-44 [&_svg]:w-44"
        dangerouslySetInnerHTML={{ __html: setup.qr_svg }} />
      <details>
        <summary className="cursor-pointer underline underline-offset-4">I cannot scan it</summary>
        <p className="mt-2">Type this key into the app: <code className="break-all rounded bg-black/5 px-1.5 py-0.5">{setup.secret}</code></p>
      </details>
      <CodeForm submit={confirm} label="Turn on" recovery={false} look={look} />
    </div>
  );
}

/** Shown once. The person has to say that they kept them. */
export function RecoveryCodes({ codes, done, look = PLAIN }: { codes: string[]; done: () => void; look?: Look }) {
  const [kept, setKept] = useState(false);
  const [note, setNote] = useState("");
  function save() {
    const url = URL.createObjectURL(new Blob([`Drapecam recovery codes. Each works once.\n\n${codes.join("\n")}\n`], { type: "text/plain" }));
    const link = Object.assign(document.createElement("a"), { href: url, download: "drapecam-recovery-codes.txt" });
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1_000);
  }
  return (
    <div className="space-y-4 text-sm leading-6">
      <p><strong className="font-semibold">Save your recovery codes.</strong> Each one works once if you lose your phone. They are not shown again.</p>
      <ul className="grid grid-cols-2 gap-x-6 gap-y-1 rounded-xl border border-black/10 bg-white p-4 font-mono text-[13px] text-[#0A0A0A]">
        {codes.map((code) => <li key={code}>{code}</li>)}
      </ul>
      <p className="flex flex-wrap gap-x-5">
        <button type="button" className={look.link} onClick={() => navigator.clipboard.writeText(codes.join("\n")).then(() => setNote("Copied."), () => setNote("Could not copy. Download them instead."))}>Copy</button>
        <button type="button" className={look.link} onClick={save}>Download</button>
        <span role="status">{note}</span>
      </p>
      <label className="flex items-start gap-2.5"><input type="checkbox" className="mt-1 h-4 w-4" checked={kept} onChange={(event) => setKept(event.target.checked)} />I have saved these codes</label>
      <button type="button" disabled={!kept} className={look.primary} onClick={done}>Continue</button>
    </div>
  );
}
