"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { adminFetch } from "@/lib/admin-client";

type PostSummary = { id: string; title: string; status: "draft" | "published" | "unpublished"; updated_at: string };
const links = [
  { href: "/admin/blog", title: "Blog posts", text: "Draft, publish and manage articles." },
  { href: "/admin/homepage", title: "Homepage images", text: "Manage hero and studio imagery." },
  { href: "/admin/style-library", title: "Style Library", text: "Review and curate reusable styles." },
  { href: "/admin/models", title: "Models", text: "Add and approve the people customers can choose." },
  { href: "/admin/settings", title: "Settings", text: "Turn self-learning on or off." },
];

export default function AdminDashboard() {
  const [posts, setPosts] = useState<PostSummary[]>([]);
  const [loaded, setLoaded] = useState(false);
  useEffect(() => { adminFetch("/blogs").then((response) => response.ok ? response.json() : []).then(setPosts).catch(() => setPosts([])).finally(() => setLoaded(true)); }, []);
  const published = posts.filter((post) => post.status === "published").length;
  const drafts = posts.filter((post) => post.status === "draft").length;
  return <div className="space-y-8">
    <div><p className="text-xs uppercase tracking-[.16em] text-ink-mute">ShowPic admin</p><h1 className="mt-1 text-2xl font-medium">Overview</h1><p className="mt-2 text-sm text-ink-soft">Manage the content and visual assets on your site.</p></div>
    <section aria-label="Blog activity" className="grid gap-3 sm:grid-cols-3">
      {[{ title: "Total posts", value: loaded ? posts.length : "—" }, { title: "Published", value: loaded ? published : "—" }, { title: "Drafts", value: loaded ? drafts : "—" }].map((item) => <div key={item.title} className="rounded-xl bg-[#F7F7F5] p-5"><p className="text-sm text-ink-soft">{item.title}</p><p className="mt-2 text-3xl font-medium">{item.value}</p></div>)}
    </section>
    <section className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">{links.map((item) => <Link key={item.href} href={item.href} className="rounded-xl border border-line p-5 transition-colors hover:bg-[#F7F7F5]"><h2 className="font-medium">{item.title}</h2><p className="mt-2 text-sm leading-6 text-ink-soft">{item.text}</p><span className="mt-5 inline-block text-sm underline">Open</span></Link>)}</section>
      {loaded && posts.length > 0 && <section><div className="mb-3 flex items-center justify-between"><h2 className="font-medium">Recently updated</h2><Link href="/admin/blog" className="text-sm text-ink-soft underline">All posts</Link></div><div className="divide-y divide-line rounded-xl border border-line">{[...posts].sort((a, b) => b.updated_at.localeCompare(a.updated_at)).slice(0, 5).map((post) => <Link href="/admin/blog" key={post.id} className="flex items-center justify-between gap-4 p-4"><span className="truncate text-sm">{post.title || "Untitled post"}</span><span className="shrink-0 text-xs capitalize text-ink-mute">{post.status}</span></Link>)}</div></section>}
  </div>;
}
