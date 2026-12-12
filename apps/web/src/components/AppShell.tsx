"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import { Menu, X } from "lucide-react";
import { useDrawer } from "@/components/useDrawer";
import { API_URL, api, tokenStore, type Me } from "@/lib/api";
import { useLogout } from "@/lib/auth";

const NAV = [
  { href: "/dashboard", label: "Shoots" },
  { href: "/garments", label: "Apparels" },
  { href: "/brand-models", label: "Brand models" },
  { href: "/credits", label: "Credits" },
];

const focusRing = "focus-visible:outline focus-visible:outline-2 focus-visible:outline-accent";

export function AppShell({ me, children }: { me: Me; children: React.ReactNode }) {
  const path = usePathname();
  const logout = useLogout();
  const credits = useQuery({ queryKey: ["credits"], queryFn: api.credits, refetchInterval: 15_000 });
  const siteAdmin = useQuery({ queryKey: ["site-admin", me.user_id], queryFn: async () => {
    const response = await fetch(`${API_URL}/v1/admin/homepage/hero`, { headers: { Authorization: `Bearer ${tokenStore.get() ?? ""}` } });
    return response.ok;
  }, retry: false });

  // Phone/tablet menu (below md)
  const [menuOpen, setMenuOpen] = useState(false);
  const closeMenu = useCallback(() => setMenuOpen(false), []);
  const menuButton = useRef<HTMLButtonElement>(null);
  const menuPanel = useRef<HTMLDivElement>(null);
  useEffect(() => setMenuOpen(false), [path]);
  useDrawer(menuOpen, closeMenu, menuPanel, menuButton);
  const menuLinks = siteAdmin.data ? [...NAV, { href: "/admin/homepage", label: "Homepage" }] : NAV;

  return (
    <div className="min-h-dvh pl-[env(safe-area-inset-left)] pr-[env(safe-area-inset-right)]">
      <header className="sticky top-0 z-10 border-b border-line bg-[#F8FAFC]/90 pt-[env(safe-area-inset-top)] backdrop-blur">
        <div className="mx-auto flex h-14 max-w-6xl items-center gap-3 px-4 sm:px-6 md:gap-6">
          <Link href="/dashboard" className="flex min-h-[44px] items-center font-display text-xl tracking-tight md:block md:min-h-0">
            Studio
          </Link>
          <nav className="hidden gap-1 md:flex">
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
          <div className="ml-auto flex items-center gap-2 text-sm md:gap-4">
            <Link href="/credits" className="whitespace-nowrap rounded-full bg-accent-soft px-3 py-3 font-medium leading-5 text-accent md:py-1">
              {credits.data ? `${credits.data.balance} credits` : "…"}
            </Link>
            <span className="hidden text-ink-soft md:inline">{me.workspace_name}</span>
            <button onClick={logout} className="hidden text-ink-mute hover:text-ink md:inline-block">
              Sign out
            </button>
            <button
              ref={menuButton}
              type="button"
              aria-label="Open menu"
              aria-expanded={menuOpen}
              aria-controls="app-menu"
              onClick={() => setMenuOpen(true)}
              className={`-mr-2 flex h-11 w-11 items-center justify-center rounded-lg text-ink hover:bg-paper md:hidden ${focusRing}`}
            >
              <Menu size={22} aria-hidden />
            </button>
          </div>
        </div>
      </header>

      {menuOpen && (
        <div id="app-menu" className="fixed inset-0 z-50 md:hidden" role="dialog" aria-modal="true" aria-label="Menu">
          <button type="button" aria-label="Close menu" tabIndex={-1} onClick={closeMenu} className="absolute inset-0 bg-ink/40" />
          <div
            ref={menuPanel}
            className="absolute inset-y-0 right-0 flex w-[min(320px,85vw)] flex-col overflow-y-auto bg-white pb-[env(safe-area-inset-bottom)] pr-[env(safe-area-inset-right)] pt-[env(safe-area-inset-top)] shadow-xl"
          >
            <div className="flex h-14 shrink-0 items-center justify-between border-b border-line pl-4 pr-2">
              <span className="font-display text-xl tracking-tight">Studio</span>
              <button
                type="button"
                aria-label="Close menu"
                onClick={closeMenu}
                className={`flex h-11 w-11 items-center justify-center rounded-lg text-ink-soft hover:bg-paper hover:text-ink ${focusRing}`}
              >
                <X size={22} aria-hidden />
              </button>
            </div>
            <nav aria-label="Main" className="flex flex-col gap-1 p-3">
              {menuLinks.map((n) => {
                const active = path.startsWith(n.href);
                return (
                  <Link
                    key={n.href}
                    href={n.href}
                    aria-current={active ? "page" : undefined}
                    className={`flex min-h-[44px] items-center rounded-lg px-3 text-base ${focusRing} ${
                      active ? "bg-paper font-medium text-ink" : "text-ink-soft hover:bg-paper hover:text-ink"
                    }`}
                  >
                    {n.label}
                  </Link>
                );
              })}
            </nav>
            <div className="mt-auto border-t border-line p-3">
              <p className="truncate px-3 pb-1 text-sm text-ink-soft">{me.workspace_name}</p>
              <button
                type="button"
                onClick={logout}
                className={`flex min-h-[44px] w-full items-center rounded-lg px-3 text-left text-base text-ink-soft hover:bg-paper hover:text-ink ${focusRing}`}
              >
                Sign out
              </button>
            </div>
          </div>
        </div>
      )}

      <main className="mx-auto max-w-6xl px-4 py-6 sm:px-6 sm:py-10">{children}</main>
    </div>
  );
}
