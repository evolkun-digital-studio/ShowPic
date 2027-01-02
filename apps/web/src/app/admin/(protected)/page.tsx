"use client";

import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { useAdmin } from "@/components/admin/AdminAccess";
import { permissionFor } from "@/lib/admin-access";
import { adminApi } from "@/lib/admin-client";
import type { Metrics } from "@/lib/admin-users";

type PostSummary = { id: string; title: string; status: "draft" | "published" | "unpublished"; updated_at: string };
const links = [
  { href: "/admin/blog", title: "Blog posts", text: "Draft, publish and manage articles." },
  { href: "/admin/homepage", title: "Homepage images", text: "Manage hero and studio imagery." },
  { href: "/admin/style-library", title: "Style Library", text: "Review and curate reusable styles." },
  { href: "/admin/models", title: "Models", text: "Add and approve the people customers can choose." },
  { href: "/admin/settings", title: "Settings", text: "Turn self-learning on or off." },
  { href: "/admin/users", title: "Users", text: "Find an account, see its activity, restrict or reactivate it." },
  { href: "/admin/security", title: "Security events", text: "Review unusual logins and requests." },
  { href: "/admin/admins", title: "Administrators", text: "Invite colleagues and choose what they may do." },
];

export default function AdminDashboard() {
  const { can } = useAdmin();
  const blogs = can("dashboard.view") && can("blogs.view");
  const people = can("dashboard.view") && can("users.view");
  const metrics = useQuery({ queryKey: ["admin-user-metrics"], queryFn: () => adminApi<Metrics>("/users/metrics"), enabled: people });
  const overview = useQuery({ queryKey: ["admin-blog-overview"], queryFn: () => adminApi<{ items: PostSummary[]; stats: Record<"total" | "published" | "draft", number> }>("/blogs?limit=5"), enabled: blogs });
  const stats = overview.data?.stats;
  const posts = overview.data?.items ?? [];
  return <div className="space-y-8">
    <div><p className="text-xs uppercase tracking-[.16em] text-ink-mute">Drapecam admin</p><h1 className="mt-1 text-2xl font-medium">Overview</h1><p className="mt-2 text-sm text-ink-soft">Manage the content and visual assets on your site.</p></div>
    {people && <section aria-label="Users" className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
      {([["total", "Users"], ["registered_7_days", "New in 7 days"], ["active_daily", "Used in 24 hours"], ["open_security_events", "Open security events"]] as [keyof Metrics, string][]).map(([key, title]) => <div key={key} className="ui-card rounded-[22px] bg-sp-card p-5"><p className="text-sm text-ink-soft">{title}</p><p className="mt-2 text-3xl font-medium">{metrics.data ? metrics.data[key].toLocaleString() : "—"}</p></div>)}
    </section>}
    {blogs && <section aria-label="Blog activity" className="grid gap-3 sm:grid-cols-3">
      {[{ title: "Total posts", value: stats?.total ?? "—" }, { title: "Published", value: stats?.published ?? "—" }, { title: "Drafts", value: stats?.draft ?? "—" }].map((item) => <div key={item.title} className="ui-card rounded-[22px] bg-sp-card p-5"><p className="text-sm text-ink-soft">{item.title}</p><p className="mt-2 text-3xl font-medium">{item.value}</p></div>)}
    </section>}
    <section className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">{links.filter((item) => can(permissionFor(item.href))).map((item) => <Link key={item.href} href={item.href} className="ui-card card-glow rounded-[22px] p-5"><h2 className="font-medium">{item.title}</h2><p className="mt-2 text-sm leading-6 text-ink-soft">{item.text}</p><span className="mt-5 inline-block text-sm underline">Open</span></Link>)}</section>
      {posts.length > 0 && <section><div className="mb-3 flex items-center justify-between"><h2 className="font-medium">Recently updated</h2><Link href="/admin/blog" className="text-sm text-ink-soft underline">All posts</Link></div><div className="content-surface divide-y divide-line rounded-[22px] border">{posts.map((post) => <Link href={`/admin/blog/${post.id}`} key={post.id} className="flex items-center justify-between gap-4 p-4"><span className="truncate text-sm">{post.title || "Untitled post"}</span><span className="shrink-0 text-xs capitalize text-ink-mute">{post.status}</span></Link>)}</div></section>}
  </div>;
}
