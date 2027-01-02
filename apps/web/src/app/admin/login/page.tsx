"use client";

import { useState, type FormEvent } from "react";
import { Eye, EyeOff } from "lucide-react";
import Link from "next/link";

export default function AdminLoginPage() {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [visible, setVisible] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  async function signIn(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    setLoading(true);
    try {
      const response = await fetch("/internal/admin/session", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email, password }),
      });
      if (!response.ok) {
        const body = await response.json().catch(() => null);
        setError(body?.error || "Could not sign in. Please try again.");
        return;
      }
      const requested = new URLSearchParams(window.location.search).get("next");
      const next = requested?.startsWith("/admin") && !requested.startsWith("//") &&
        !requested.startsWith("/admin/login") ? requested : "/admin";
      window.location.assign(next);
    } catch {
      setError("Sign in is unavailable. Please try again.");
    } finally {
      setLoading(false);
    }
  }

  return (
    <main className="flex min-h-[100dvh] items-center justify-center bg-sp-page px-5 py-10 text-[#0A0A0A] font-jakarta">
      <div className="w-full max-w-[380px]">
        <Link href="/" className="text-[22px] font-bold tracking-[2px]">Drapecam</Link>
        <h1 className="mt-10 text-[30px] font-normal">Admin Login</h1>
        <p className="mt-2 text-sm text-[#6B6B6B]">Sign in to manage the Drapecam site.</p>
        <form method="post" onSubmit={signIn} className="mt-8 space-y-5">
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
        </form>
      </div>
    </main>
  );
}
