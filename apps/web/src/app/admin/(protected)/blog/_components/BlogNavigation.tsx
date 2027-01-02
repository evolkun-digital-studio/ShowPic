"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useAdmin } from "@/components/admin/AdminAccess";
import { permissionFor } from "@/lib/admin-access";

const links = [
  ["/admin/blog", "All Blogs"],
  ["/admin/blog/new", "Create Blog"],
  ["/admin/blog/categories", "Categories"],
  ["/admin/blog/tags", "Tags"],
  ["/admin/blog/authors", "Authors"],
  ["/admin/blog/media", "Media Library"],
  ["/admin/blog/settings", "Blog Settings"],
  ["/admin/blog/calendar", "Publishing Calendar"],
] as const;

export function BlogNavigation() {
  const pathname = usePathname();
  const { can } = useAdmin();

  return <nav aria-label="Blog management" className="flex flex-wrap gap-2 border-b border-line pb-3">
    {links.filter(([href]) => can(permissionFor(href))).map(([href, label]) => (
      <Link key={href} href={href} aria-current={pathname === href ? "page" : undefined}
        className="inline-flex min-h-11 items-center rounded-lg px-3 text-sm font-medium text-ink-soft hover:bg-white hover:text-ink aria-[current=page]:bg-sp-sidebar-active aria-[current=page]:text-sp-sidebar-active-text">
        {label}
      </Link>
    ))}
  </nav>;
}
