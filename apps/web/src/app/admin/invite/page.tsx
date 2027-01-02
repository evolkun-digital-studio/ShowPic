"use client";

import Link from "next/link";
import { useEffect, useState, type FormEvent } from "react";
import { PLAIN } from "@/components/security/TwoFactor";
import { ErrorNote } from "@/components/ui";
import { adminSession } from "@/lib/admin-client";

/** Opened from an invitation link. The token is in the fragment, so it never reaches a server log. */
export default function AcceptInvitation() {
  const [token, setToken] = useState<string | null>();
  const [name, setName] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [accepted, setAccepted] = useState("");
  useEffect(() => { setToken(new URLSearchParams(window.location.hash.slice(1)).get("token")); }, []);

  async function accept(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try { setAccepted((await adminSession<{ email: string }>("invitation", { token, name: name.trim() || null, password })).email); }
    catch (problem) { setError(problem); }
    finally { setBusy(false); }
  }

  return (
    <main className="flex min-h-[100dvh] items-center justify-center bg-sp-page px-5 py-10 font-jakarta text-[#0A0A0A]">
      <div className="w-full max-w-[380px] space-y-6">
        <p className="text-[22px] font-bold tracking-[2px]">Drapecam</p>
        {accepted ? <>
          <h1 className="text-[30px] font-normal">You are in</h1>
          <p className="text-sm leading-6">Sign in as {accepted} to open the admin panel.</p>
          <Link href="/admin/login" className={PLAIN.primary}>Go to sign in</Link>
        </> : <>
          <h1 className="text-[30px] font-normal">Join the admin team</h1>
          {token === null ? <p role="alert" className="text-sm leading-6">This link is incomplete. Open it again from the invitation, or ask for a new one.</p> : (
            <form onSubmit={accept} className="space-y-4">
              <p className="text-sm leading-6">Choose a password of at least 12 characters. If you already have a Drapecam account with this email, enter its current password instead.</p>
              <label className="block space-y-2 text-sm"><span>Your name</span><input className={PLAIN.input} autoComplete="name" maxLength={200} value={name} onChange={(event) => setName(event.target.value)} /></label>
              <label className="block space-y-2 text-sm"><span>Password</span><input className={PLAIN.input} type="password" autoComplete="new-password" required maxLength={72} value={password} onChange={(event) => setPassword(event.target.value)} /></label>
              <ErrorNote error={error} />
              <button type="submit" disabled={busy || !token} className={PLAIN.primary}>{busy ? "Joining…" : "Accept invitation"}</button>
            </form>
          )}
        </>}
      </div>
    </main>
  );
}
