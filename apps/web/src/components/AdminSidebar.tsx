"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { Ban, BadgePercent, BrainCircuit, FileText, History, Images, KeyRound, LayoutDashboard, MonitorSmartphone, Settings, ShieldAlert, ShieldCheck, Shirt, SlidersHorizontal, UserCog, UserRound, Users } from "lucide-react";
import type { LucideIcon } from "lucide-react";
import { Fragment } from "react";
import { useAdmin } from "@/components/admin/AdminAccess";
import { AdminLogout } from "@/components/AdminLogout";
import { permissionFor } from "@/lib/admin-access";
import { BRAND_NAME } from "@/lib/brand";
import { IconBadge, cx } from "@/components/studio/StudioShell";

const NAV: { href: string; label: string; icon: LucideIcon; section?: string }[] = [
  { href: "/admin", label: "Overview", icon: LayoutDashboard },
  { href: "/admin/homepage", label: "Homepage images", icon: Images },
  { href: "/admin/style-library", label: "Style Library", icon: Shirt },
  { href: "/admin/models", label: "Models", icon: Users },
  { href: "/admin/settings", label: "Settings", icon: Settings },
  { href: "/admin/intelligence", label: "AI Intelligence", icon: BrainCircuit },
  { href: "/admin/blog", label: "Blogs", icon: FileText },
  { href: "/admin/appearance/authentication", label: "Authentication Page", icon: KeyRound, section: "Appearance" },
  { href: "/admin/appearance/subscription-popups", label: "Subscription Popups", icon: BadgePercent },
  { href: "/admin/users", label: "Users", icon: UserRound, section: "People" },
  { href: "/admin/admins", label: "Administrators", icon: UserCog },
  { href: "/admin/security", label: "Security Events", icon: ShieldAlert, section: "Security" },
  { href: "/admin/security/sessions", label: "Sessions", icon: MonitorSmartphone },
  { href: "/admin/security/blacklist", label: "Email Blacklist", icon: Ban },
  { href: "/admin/security/audit", label: "Audit Log", icon: History },
  { href: "/admin/security/settings", label: "Security Settings", icon: SlidersHorizontal },
];

/** Only what this administrator may open. A section title moves to the first entry that is left of its group. */
function visible(can: (permission: string | null) => boolean) {
  let section: string | undefined;
  let shown: string | undefined;
  return NAV.flatMap((item) => {
    section = item.section ?? section;
    if (!can(permissionFor(item.href))) return [];
    const first = section !== shown;
    shown = section;
    return [{ ...item, section: first ? section : undefined }];
  });
}

/** Admin navigation in the home sidebar's style: a floating panel from md up, a scrolling bar on phones. */
export function AdminSidebar() {
  const path = usePathname();
  const { me, can } = useAdmin();
  return (
    <aside className="flex min-w-0 flex-col gap-2 bg-sp-sidebar p-3 [box-shadow:var(--sidebar-shadow)] md:sticky md:top-4 md:my-4 md:ml-4 md:h-[calc(100dvh-32px)] md:w-60 md:shrink-0 md:overflow-y-auto md:rounded-[24px]">
      <Link href="/admin" className="block px-3 pt-1 text-[22px] font-bold tracking-[2px] text-sp-sidebar-text md:pb-4 md:pt-3">{BRAND_NAME}</Link>
      <nav aria-label="Admin" className="sidebar-nav sp-scroll flex gap-1 overflow-x-auto md:flex-col md:overflow-visible">
        {visible(can).map(({ href, label, icon, section }) => {
          const active = path === href || (["/admin/blog", "/admin/users", "/admin/admins"].includes(href) && path.startsWith(`${href}/`));
          return (
            <Fragment key={href}>
            {section && <p className="hidden px-3 pb-1 pt-4 text-xs text-sp-sidebar-text md:block">{section}</p>}
            <Link href={href} aria-current={active ? "page" : undefined}
              className={cx("flex min-h-[44px] shrink-0 items-center gap-3 rounded-full py-1 pl-1 pr-4 text-sm font-medium transition-colors", active ? "bg-sp-sidebar-active !text-sp-sidebar-active-text" : "text-sp-sidebar-text hover:bg-sp-sidebar-hover")}>
              <IconBadge icon={icon} size={34} />
              {label}
            </Link>
            </Fragment>
          );
        })}
      </nav>
      <div className="space-y-3 border-t border-sp-sidebar-divider pb-1 pt-3 md:mt-auto">
        <Link href="/admin/account" className="flex min-h-11 items-center gap-3 rounded-xl px-2 text-sm text-sp-sidebar-text hover:bg-sp-sidebar-hover">
          <ShieldCheck size={18} className="shrink-0" aria-hidden />
          <span className="min-w-0"><span className="block truncate">{me.name || me.email}</span><span className="block text-xs">{me.role === "super_admin" ? "Super admin" : "Administrator"}</span></span>
        </Link>
        <AdminLogout />
      </div>
    </aside>
  );
}
