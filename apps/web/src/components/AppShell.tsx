"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { API_URL, api, tokenStore, type Me } from "@/lib/api";
import { useLogout } from "@/lib/auth";

const NAV = [
  { href: "/dashboard", label: "Shoots" },
  { href: "/garments", label: "Apparels" },
  { href: "/brand-models", label: "Brand models" },
  { href: "/credits", label: "Credits" },
];

export function AppShell({ me, children }: { me: Me; children: React.ReactNode }) {
  const path = usePathname();
  const logout = useLogout();
  const credits = useQuery({ queryKey: ["credits"], queryFn: api.credits, refetchInterval: 15_000 });
  const siteAdmin = useQuery({ queryKey: ["site-admin", me.user_id], queryFn: async () => {
    const response = await fetch(`${API_URL}/v1/admin/homepage/hero`, { headers: { Authorization: `Bearer ${tokenStore.get() ?? ""}` } });
    return response.ok;
  }, retry: false });
  return (
    <div className="min-h-screen">
      <header className="sticky top-0 z-10 border-b border-line bg-[#F8FAFC]/90 backdrop-blur">
        <div className="mx-auto flex h-14 max-w-6xl items-center gap-6 px-6">
          <Link href="/dashboard" className="font-display text-xl tracking-tight">
            Studio
          </Link>
          <nav className="flex gap-1">
            {NAV.map((n) => (
              <Link
                key={n.href}
                href={n.href}
                className={`rounded-md px-3 py-1.5 text-sm ${
                  path.startsWith(n.href) ? "bg-paper font-medium text-ink" : "text-ink-soft hover:text-ink"
                }`}
              >
                {n.label}
              </Link>
            ))}
            {siteAdmin.data && <Link href="/admin/homepage" className="rounded-md px-3 py-1.5 text-sm text-ink-soft hover:text-ink">Homepage</Link>}
          </nav>
          <div className="ml-auto flex items-center gap-4 text-sm">
            <Link href="/credits" className="rounded-full bg-accent-soft px-3 py-1 font-medium text-accent">
              {credits.data ? `${credits.data.balance} credits` : "…"}
            </Link>
            <span className="hidden text-ink-soft sm:inline">{me.workspace_name}</span>
            <button onClick={logout} className="text-ink-mute hover:text-ink">
              Sign out
            </button>
          </div>
        </div>
      </header>
      <main className="mx-auto max-w-6xl px-6 py-10">{children}</main>
    </div>
  );
}
