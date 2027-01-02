// Who the administrator is and which permission each admin page needs. This only decides what is shown; the API checks
// every request again. No imports on purpose: tests/admin-access.test.ts runs this file directly with node --test.

export type AdminMe = { user_id: string; email: string; name: string | null; role: "admin" | "super_admin"; permissions: string[]; two_factor?: boolean };

/** The longest matching path wins. null = every administrator. */
const PAGES: [path: string, permission: string | null][] = [
  ["/admin", null],
  ["/admin/account", null],
  ["/admin/homepage", "homepage.view"],
  ["/admin/style-library", "style_library.view"],
  ["/admin/models", "models.view"],
  ["/admin/settings", "learning.view"],
  ["/admin/intelligence", "intelligence.view"],
  ["/admin/blog", "blogs.view"],
  ["/admin/blogs", "blogs.view"],
  ["/admin/blog/new", "blogs.create"],
  ["/admin/blog/settings", "blogs.configure"],
  ["/admin/appearance/authentication", "auth_page.view"],
  ["/admin/appearance/subscription-popups", "popups.view"],
  ["/admin/users", "users.view"],
  ["/admin/admins", "admins.manage"],
  ["/admin/security", "security.view"],
  ["/admin/security/sessions", "sessions.view"],
  ["/admin/security/blacklist", "blacklist.view"],
  ["/admin/security/audit", "audit_logs.view"],
  ["/admin/security/settings", "security_settings.manage"],
];

export function permissionFor(path: string): string | null {
  const found = PAGES.filter(([base]) => path === base || path.startsWith(`${base}/`)).sort((a, b) => b[0].length - a[0].length)[0];
  // A page nobody listed is shown to super admins only, so forgetting one cannot open it
  return !found || (found[0] === "/admin" && path !== "/admin") ? "unlisted" : found[1];
}

export const can = (me: AdminMe | null | undefined, permission: string | null): boolean =>
  !!me && (permission === null || me.role === "super_admin" || me.permissions.includes(permission));

/** Permissions that let someone change what a page shows; without any of them the page says that it is view-only. */
const CHANGES: Record<string, string[]> = {
  "homepage.view": ["homepage.edit"],
  "style_library.view": ["style_library.create", "style_library.edit", "style_library.delete"],
  "models.view": ["models.create", "models.edit", "models.approve", "models.delete"],
  "learning.view": ["learning.configure"],
  "intelligence.view": ["intelligence.configure", "intelligence.operate"],
  "blogs.view": ["blogs.create", "blogs.edit", "blogs.publish", "blogs.delete", "blogs.configure"],
  "auth_page.view": ["auth_page.edit", "auth_page.publish"],
  "popups.view": ["popups.edit", "popups.publish", "subscriptions.manage"],
};
export const viewOnly = (me: AdminMe | null | undefined, path: string): boolean => {
  const needed = CHANGES[permissionFor(path) ?? ""];
  return !!needed && !needed.some((permission) => can(me, permission));
};

/** Only pages of the admin panel are honoured after login. */
export const adminNext = (next: string | null): string =>
  next && /^\/admin(?:[/?]|$)/.test(next) && !next.startsWith("/admin/login") && !next.startsWith("/admin/invite") ? next : "/admin";
