"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { Button, ErrorNote, Input } from "@/components/ui";
import { api } from "@/lib/api";
import { session } from "@/lib/session";
import { safeNext } from "@/lib/use-session";

export function AuthForm({ mode }: { mode: "login" | "signup" }) {
  const router = useRouter();
  const [error, setError] = useState<unknown>(null);
  const [loading, setLoading] = useState(false);
  const [expiredNotice, setExpiredNotice] = useState(false);
  useEffect(() => {
    setExpiredNotice(new URLSearchParams(window.location.search).get("expired") === "1");
  }, []);

  async function onSubmit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    setLoading(true);
    setError(null);
    try {
      const email = String(f.get("email"));
      const password = String(f.get("password"));
      const res =
        mode === "signup"
          ? await api.signup({ email, password, brand_name: String(f.get("brand_name")), name: String(f.get("name") || "") || undefined })
          : await api.login({ email, password });
      session.signIn(res.access_token);
      router.replace(safeNext(new URLSearchParams(window.location.search).get("next"), "/dashboard"));
    } catch (err) {
      setError(err);
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="flex min-h-[100dvh] items-center justify-center px-6">
      <div className="w-full max-w-sm">
        <Link href="/" className="inline-flex min-h-[44px] items-center font-display text-2xl sm:inline sm:min-h-0">
          Studio
        </Link>
        <h1 className="mt-6 text-xl font-medium sm:mt-8">{mode === "signup" ? "Create your brand workspace" : "Welcome back"}</h1>
        {expiredNotice && (
          <p role="status" className="mt-4 rounded-xl bg-[#FFF4E5] px-4 py-3 text-sm text-[#7A4B00]">
            Your session expired. Sign in again to continue.
          </p>
        )}
        <form onSubmit={onSubmit} className="mt-6 space-y-4">
          {mode === "signup" && (
            <>
              <Input name="brand_name" label="Brand name" required maxLength={200} />
              <Input name="name" label="Your name" />
            </>
          )}
          <Input name="email" type="email" label="Email" required autoComplete="email" />
          <Input
            name="password"
            type="password"
            label="Password"
            required
            minLength={8}
            autoComplete={mode === "signup" ? "new-password" : "current-password"}
            hint={mode === "signup" ? "At least 8 characters" : undefined}
          />
          <ErrorNote error={error} />
          <Button type="submit" loading={loading} className="w-full">
            {mode === "signup" ? "Create account" : "Sign in"}
          </Button>
        </form>
        <p className="mt-6 text-sm text-ink-soft">
          {mode === "signup" ? (
            <>Already have an account? <Link href="/login" className="inline-block min-w-[44px] py-3 text-center text-ink underline sm:min-w-0 sm:py-0">Sign in</Link></>
          ) : (
            <>New here? <Link href="/signup" className="inline-block min-w-[44px] py-3 text-center text-ink underline sm:min-w-0 sm:py-0">Create an account</Link></>
          )}
        </p>
      </div>
    </div>
  );
}
