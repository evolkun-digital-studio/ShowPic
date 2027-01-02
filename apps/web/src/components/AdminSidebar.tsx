"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { Brain, FileText, Images, LayoutDashboard, Settings, Shirt, Users } from "lucide-react";
import { AdminLogout } from "@/components/AdminLogout";
import { IconBadge, cx } from "@/components/studio/StudioShell";

const NAV = [
  { href: "/admin", label: "Overview", icon: LayoutDashboard },
  { href: "/admin/homepage", label: "Homepage images", icon: Images },
  { href: "/admin/style-library", label: "Style Library", icon: Shirt },
  { href: "/admin/models", label: "Models", icon: Users },
  { href: "/admin/blog", label: "Blog", icon: FileText },
  { href: "/admin/settings", label: "Settings", icon: Settings },
  { href: "/admin/intelligence", label: "AI Intelligence", icon: Brain },
];

/** Admin navigation in the home sidebar's style: a floating panel from md up, a scrolling bar on phones. */
export function AdminSidebar() {
  const path = usePathname();
  return (
    <aside className="flex min-w-0 flex-col gap-2 bg-sp-sidebar p-3 [box-shadow:var(--sidebar-shadow)] md:sticky md:top-4 md:my-4 md:ml-4 md:h-[calc(100dvh-32px)] md:w-60 md:shrink-0 md:overflow-y-auto md:rounded-[24px]">
      <Link href="/admin" className="block px-3 pt-1 text-[22px] font-bold tracking-[2px] text-sp-sidebar-text md:pb-4 md:pt-3">ShowPic</Link>
      <nav aria-label="Admin" className="sidebar-nav sp-scroll flex gap-1 overflow-x-auto md:flex-col md:overflow-visible">
        {NAV.map(({ href, label, icon }) => {
          const active = href === "/admin" ? path === href : path.startsWith(href);
          return (
            <Link key={href} href={href} aria-current={active ? "page" : undefined}
              className={cx("flex min-h-[44px] shrink-0 items-center gap-3 rounded-full py-1 pl-1 pr-4 text-sm font-medium transition-colors", active ? "bg-sp-sidebar-active !text-sp-sidebar-active-text" : "text-sp-sidebar-text hover:bg-sp-sidebar-hover")}>
              <IconBadge icon={icon} size={34} />
              {label}
            </Link>
          );
        })}
      </nav>
      <div className="border-t border-sp-sidebar-divider pb-1 pt-3 md:mt-auto"><AdminLogout /></div>
    </aside>
  );
}
