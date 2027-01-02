"use client";

import { useState, type FormEvent } from "react";
import { Eye, EyeOff } from "lucide-react";
import Link from "next/link";
import { CodeForm, Enrol, RecoveryCodes } from "@/components/security/TwoFactor";
import type { TwoFactorSetup } from "@/lib/api";
import { adminNext } from "@/lib/admin-access";
import { AdminError, adminSession } from "@/lib/admin-client";

type Answer = { signed_in: boolean; two_factor?: "verify" | "enroll"; challenge?: string; recovery_codes?: string[] };
type Step = { challenge: string; purpose: "verify" | "enroll" } | { codes: string[] };

export default function AdminLoginPage() {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [visible, setVisible] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [step, setStep] = useState<Step | null>(null);

  const open = () => window.location.assign(adminNext(new URLSearchParams(window.location.search).get("next")));
  function proceed(answer: Answer) {
    if (answer.recovery_codes) setStep({ codes: answer.recovery_codes });
    else if (answer.signed_in) open();
    else if (answer.challenge && answer.two_factor) setStep({ challenge: answer.challenge, purpose: answer.two_factor });
  }

  async function signIn(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    setLoading(true);
    try {
      proceed(await adminSession<Answer>("login", { email, password }));
    } catch (problem) {
      setError(problem instanceof AdminError ? problem.message : "Sign in is unavailable. Please try again.");
    } finally {
      setLoading(false);
    }
  }

  return (
    <main className="flex min-h-[100dvh] items-center justify-center bg-sp-page px-5 py-10 text-[#0A0A0A] font-jakarta">
      <div className="w-full max-w-[380px]">
        <Link href="/" className="text-[22px] font-bold tracking-[2px]">Drapecam</Link>
        <h1 className="mt-10 text-[30px] font-normal">Admin Login</h1>
        <p className="mt-2 text-sm text-[#6B6B6B]">{!step ? "Sign in to manage the Drapecam site." : "codes" in step ? "Two-factor authentication is on."
          : step.purpose === "verify" ? "Enter the code from your authenticator app." : "Administrators need two-factor authentication. Set it up once to continue."}</p>
        {step ? (
          <div className="mt-8 space-y-4">
            {"codes" in step ? <RecoveryCodes codes={step.codes} done={open} />
              : step.purpose === "verify" ? <CodeForm label="Sign In" submit={async (code) => proceed(await adminSession<Answer>("verify", { challenge: step.challenge, code }))} />
              : <Enrol begin={() => adminSession<TwoFactorSetup>("enroll", { challenge: step.challenge })} confirm={async (code) => proceed(await adminSession<Answer>("confirm", { challenge: step.challenge, code }))} />}
            {!("codes" in step) && <button type="button" className="text-sm underline underline-offset-4" onClick={() => { setStep(null); setPassword(""); }}>Start again</button>}
          </div>
        ) : <form method="post" onSubmit={signIn} className="mt-8 space-y-5">
          <div className="space-y-2">
            <label className="block text-sm font-medium" htmlFor="admin-email">Email address</label>
            <input id="admin-email" name="email" type="email" autoComplete="username" required value={email}
              onChange={(event) => setEmail(event.target.value)}
              className="block h-12 w-full rounded-xl border border-[#EBEBE8] bg-white px-4 text-sm outline-none focus:border-[#0A0A0A]" />
          </div>
          <div className="space-y-2">
            <label className="block text-sm font-medium" htmlFor="admin-password">Password</label>
            <div className="relative">
              <input id="admin-password" name="password" type={visible ? "text" : "password"} autoComplete="current-password" required value={password}
                onChange={(event) => setPassword(event.target.value)}
                className="block h-12 w-full rounded-xl border border-[#EBEBE8] bg-white px-4 pr-12 text-sm outline-none focus:border-[#0A0A0A]" />
              <button type="button" onClick={() => setVisible((value) => !value)}
                aria-label={visible ? "Hide password" : "Show password"} aria-pressed={visible}
                className="absolute inset-y-0 right-0 flex w-12 items-center justify-center text-[#6B6B6B]">
                {visible ? <EyeOff size={18} aria-hidden /> : <Eye size={18} aria-hidden />}
              </button>
            </div>
          </div>
          {error && <p role="alert" className="text-sm text-red-700">{error}</p>}
          <button type="submit" disabled={loading} className="flex min-h-12 w-full items-center justify-center btn-dark px-6 text-sm font-semibold text-white disabled:opacity-60">
            {loading ? "Signing in…" : "Sign In"}
          </button>
        </form>}
      </div>
    </main>
  );
}
