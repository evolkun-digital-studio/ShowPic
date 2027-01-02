"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { usePathname } from "next/navigation";
import { createContext, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { Dialog } from "@/components/admin/kit";
import { CodeForm, PasswordForm } from "@/components/security/TwoFactor";
import { can, permissionFor, viewOnly, type AdminMe } from "@/lib/admin-access";
import { adminSession, connectAccess } from "@/lib/admin-client";

const Access = createContext<{ me: AdminMe; can: (permission: string | null) => boolean } | null>(null);
export function useAdmin() {
  const value = useContext(Access);
  if (!value) throw new Error("useAdmin needs AdminAccess above it");
  return value;
}

/** Knows who is signed in and what they may do, keeps that up to date, and asks for a code when the API wants one. */
export function AdminAccess({ initial, children }: { initial: AdminMe; children: ReactNode }) {
  const client = useQueryClient();
  const { data: me = initial } = useQuery({
    queryKey: ["admin-me"],
    initialData: initial,
    refetchInterval: 60_000, // revoked rights disappear from an open page too; focus also asks again
    refetchOnWindowFocus: "always",
    queryFn: async (): Promise<AdminMe> => {
      const response = await fetch("/internal/admin/session", { cache: "no-store" });
      if (response.status === 401) window.location.replace(`/admin/login?next=${encodeURIComponent(window.location.pathname + window.location.search)}`);
      if (!response.ok) throw new Error("Could not check the session");
      return response.json();
    },
  });

  const [asking, setAsking] = useState(false);
  const answer = useRef<((confirmed: boolean) => void) | null>(null);
  const waiting = useRef<Promise<boolean> | null>(null);
  useEffect(() => {
    connectAccess({
      changed: () => void client.invalidateQueries({ queryKey: ["admin-me"] }),
      confirm: () => (waiting.current ??= new Promise<boolean>((resolve) => {
        answer.current = resolve;
        setAsking(true);
      }).finally(() => { waiting.current = null; setAsking(false); })),
    });
    return () => connectAccess(null);
  }, [client]);

  return (
    <Access.Provider value={{ me, can: (permission) => can(me, permission) }}>
      {children}
      {asking && (
        <Dialog title="Confirm it is you" close={() => answer.current?.(false)}>
          {me.two_factor === false ? <PasswordForm submit={async (password) => { await adminSession("step-up", { password }); answer.current?.(true); }} /> : <CodeForm submit={async (code) => { await adminSession("step-up", { code }); answer.current?.(true); }}>
            <p className="text-sm">This change needs a new code from your authenticator app. You will not be asked again for ten minutes.</p>
          </CodeForm>}
        </Dialog>
      )}
    </Access.Provider>
  );
}

/** Replaces a page the administrator may not open. The API refuses its requests in any case. */
export function PageGuard({ children }: { children: ReactNode }) {
  const path = usePathname();
  const { me } = useAdmin();
  if (!can(me, permissionFor(path))) {
    return (
      <section className="content-surface rounded-xl border p-8">
        <h1 className="text-xl font-medium">You do not have access to this page</h1>
        <p className="mt-2 max-w-prose text-sm text-ink-soft">Ask a super admin if you need it for your work. Once it is given, this page opens by itself.</p>
      </section>
    );
  }
  return <>
    {viewOnly(me, path) && <p role="note" className="mb-4 rounded-lg border border-line bg-white px-4 py-2.5 text-sm">You can look at this page, but you do not have permission to change anything on it.</p>}
    {children}
  </>;
}
