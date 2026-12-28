"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useState } from "react";
import { Copy, ExternalLink, FileText, Plus, Search, Trash2 } from "lucide-react";
import { adminFetch } from "@/lib/admin-client";

type Post = { id: string; title: string; slug: string; excerpt: string; content: string; cover_image: string | null; cover_image_alt: string; category: string | null; tags: string[]; seo_title: string | null; seo_description: string | null; status: "draft" | "published" | "unpublished"; published_at: string | null; scheduled_at: string | null; deleted_at: string | null; updated_at: string };
type Filter = "all" | Post["status"] | "scheduled" | "deleted";
const filters: Filter[] = ["all", "draft", "published", "unpublished", "scheduled", "deleted"];
const limit = 10;

async function errorMessage(response: Response, fallback: string) {
  const body = await response.json().catch(() => null);
  return body?.error?.message || fallback;
}

export default function BlogManagerList() {
  const [posts, setPosts] = useState<Post[]>([]);
  const [filter, setFilter] = useState<Filter>("all");
  const [search, setSearch] = useState("");
  const [sort, setSort] = useState<"updated" | "published" | "title" | "scheduled">("updated");
  const [page, setPage] = useState(1);
  const [selected, setSelected] = useState<string[]>([]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const refresh = useCallback(async () => {
    setLoading(true);
    try {
      const response = await adminFetch("/blogs");
      if (!response.ok) throw new Error(await errorMessage(response, "Could not load articles."));
      setPosts(await response.json());
      setError("");
    } catch (err) { setError(err instanceof Error ? err.message : "Could not load articles."); }
    finally { setLoading(false); }
  }, []);
  useEffect(() => { void refresh(); }, [refresh]);

  const visible = useMemo(() => {
    const query = search.trim().toLowerCase();
    return posts.filter((post) => (filter === "all" || (filter === "deleted" ? !!post.deleted_at : filter === "scheduled" ? !!post.scheduled_at : !post.deleted_at && post.status === filter)) && (!query || `${post.title} ${post.slug} ${post.category || ""}`.toLowerCase().includes(query)))
      .sort((a, b) => sort === "title" ? a.title.localeCompare(b.title) : sort === "published" ? (b.published_at || "").localeCompare(a.published_at || "") : sort === "scheduled" ? (a.scheduled_at || "").localeCompare(b.scheduled_at || "") : b.updated_at.localeCompare(a.updated_at));
  }, [posts, filter, search, sort]);
  const pages = Math.max(1, Math.ceil(visible.length / limit));
  const pageItems = visible.slice((page - 1) * limit, page * limit);
  useEffect(() => { setPage(1); setSelected([]); }, [filter, search, sort]);

  async function updateStatus(post: Post, status: Post["status"]) {
    setBusy(true); setError("");
    try {
      const response = await adminFetch(`/blogs/${post.id}`, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ ...post, status }) });
      if (!response.ok) throw new Error(await errorMessage(response, "Could not update article."));
      await refresh();
    } catch (err) { setError(err instanceof Error ? err.message : "Could not update article."); }
    finally { setBusy(false); }
  }
  async function restore(post: Post) {
    setBusy(true); setError("");
    try { const response = await adminFetch(`/blogs/${post.id}/restore`, { method: "PATCH" }); if (!response.ok) throw new Error(await errorMessage(response, "Could not restore article.")); await refresh(); }
    catch (err) { setError(err instanceof Error ? err.message : "Could not restore article."); }
    finally { setBusy(false); }
  }
  async function duplicate(post: Post) {
    setBusy(true); setError("");
    try {
      const response = await adminFetch("/blogs", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ ...post, id: undefined, title: `${post.title} (copy)`, slug: "", status: "draft" }) });
      if (!response.ok) throw new Error(await errorMessage(response, "Could not duplicate article."));
      const copy: Post = await response.json();
      await refresh();
      window.location.assign(`/admin/blog/${copy.id}`);
    } catch (err) { setError(err instanceof Error ? err.message : "Could not duplicate article."); }
    finally { setBusy(false); }
  }
  async function deleteSelected() {
    if (!selected.length) return;
    if (!window.confirm(`Move ${selected.length} selected article${selected.length === 1 ? "" : "s"} to Deleted?`)) return;
    setBusy(true); setError("");
    try {
      const results = await Promise.all(selected.map((id) => adminFetch(`/blogs/${id}`, { method: "DELETE" })));
      const failed = results.find((response) => !response.ok);
      if (failed) throw new Error(await errorMessage(failed, "Some articles could not be deleted."));
      setSelected([]);
      await refresh();
    } catch (err) { setError(err instanceof Error ? err.message : "Could not delete selected articles."); }
    finally { setBusy(false); }
  }
  async function deleteOne(post: Post) {
    if (!window.confirm(`Move “${post.title || "Untitled article"}” to Deleted?`)) return;
    setBusy(true); setError("");
    try { const response = await adminFetch(`/blogs/${post.id}`, { method: "DELETE" }); if (!response.ok) throw new Error(await errorMessage(response, "Could not delete article.")); await refresh(); }
    catch (err) { setError(err instanceof Error ? err.message : "Could not delete article."); }
    finally { setBusy(false); }
  }

  const statusStyle: Record<Post["status"] | "scheduled" | "deleted", string> = { published: "bg-[#EAF4EE] text-[#27633D]", draft: "bg-[#F1F1EF] text-[#5F5F59]", unpublished: "bg-[#FCF2E5] text-[#8A5A16]", scheduled: "bg-[#EEF1FB] text-[#465A9B]", deleted: "bg-[#FCEDED] text-[#8F3D3D]" };
  return <div className="space-y-6">
    <div className="flex flex-wrap items-end justify-between gap-4"><div><p className="text-xs uppercase tracking-[.16em] text-ink-mute">Content management</p><h1 className="mt-1 text-2xl font-medium">Articles</h1><p className="mt-2 text-sm text-ink-soft">Create, review and publish ShowPic journal posts.</p></div><Link href="/admin/blog/new" className="inline-flex items-center gap-2 rounded-full bg-[#111] px-4 py-2.5 text-sm text-white"><Plus size={16} /> New article</Link></div>
    {error && <p role="alert" className="rounded-lg bg-red-50 px-4 py-3 text-sm text-red-700">{error}</p>}
    <div className="flex flex-col gap-3 xl:flex-row xl:items-center xl:justify-between">
      <div className="flex max-w-full gap-1 overflow-x-auto rounded-xl bg-[#F4F4F2] p-1">{filters.map((item) => <button type="button" key={item} onClick={() => setFilter(item)} aria-pressed={filter === item} className={`rounded-lg px-3 py-2 text-sm capitalize ${filter === item ? "bg-white text-[#111] shadow-sm" : "text-ink-soft"}`}>{item === "all" ? "All" : item}</button>)}</div>
      <div className="flex flex-wrap gap-2">
        <label className="relative min-w-52 flex-1 xl:w-64"><Search size={15} className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-ink-mute" /><span className="sr-only">Search articles</span><input type="search" value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Search articles" className="w-full rounded-lg border border-line bg-white py-2.5 pl-9 pr-3 text-sm outline-none focus:border-ink-soft" /></label>
        <label className="sr-only" htmlFor="article-sort">Sort articles</label><select id="article-sort" value={sort} onChange={(event) => setSort(event.target.value as typeof sort)} className="rounded-lg border border-line bg-white px-3 text-sm"><option value="updated">Recently updated</option><option value="published">Recently published</option><option value="title">Title A–Z</option><option value="scheduled">Next scheduled</option></select>
      </div>
    </div>
    <section className="overflow-hidden rounded-xl border border-line" aria-live="polite">
      {loading ? <div className="space-y-3 p-5" aria-busy="true">{[1, 2, 3, 4].map((row) => <div key={row} className="h-12 animate-pulse rounded bg-[#F3F3F1]" />)}</div> : pageItems.length === 0 ? <div className="flex flex-col items-center px-5 py-16 text-center"><span className="grid size-11 place-items-center rounded-full bg-[#F3F3F1]"><FileText size={19} /></span><h2 className="mt-4 font-medium">{search || filter !== "all" ? "No matching articles" : "No articles yet"}</h2><p className="mt-1 text-sm text-ink-soft">{search || filter !== "all" ? "Try a different search or status filter." : "Write your first article to start the journal."}</p>{!search && filter === "all" && <Link href="/admin/blog/new" className="mt-4 text-sm underline">Create an article</Link>}</div> : <>
        <div className="flex min-h-12 items-center gap-3 border-b border-line px-4 sm:px-5"><input type="checkbox" aria-label="Select all visible articles" checked={pageItems.length > 0 && pageItems.every((post) => selected.includes(post.id))} onChange={(event) => setSelected(event.target.checked ? pageItems.map((post) => post.id) : [])} /><span className="text-sm text-ink-soft">{selected.length ? `${selected.length} selected` : `${visible.length} article${visible.length === 1 ? "" : "s"}`}</span>{!!selected.length && <button type="button" disabled={busy} onClick={() => void deleteSelected()} className="ml-auto inline-flex items-center gap-1 text-xs text-red-700"><Trash2 size={13} /> Delete selected</button>}</div>
        <div className="overflow-x-auto"><table className="w-full min-w-[680px] text-left text-sm"><thead className="bg-[#FAFAF9] text-xs text-ink-mute"><tr><th className="w-12 px-4 py-3" /><th className="px-3 py-3 font-medium">Title</th><th className="px-3 py-3 font-medium">Category</th><th className="px-3 py-3 font-medium">Status</th><th className="px-3 py-3 font-medium">Date</th><th className="px-4 py-3" /></tr></thead><tbody className="divide-y divide-line">{pageItems.map((post) => { const state = post.deleted_at ? "deleted" : post.scheduled_at ? "scheduled" : post.status; return <tr key={post.id} className="group hover:bg-[#FCFCFB]"><td className="px-4 py-3"><input type="checkbox" checked={selected.includes(post.id)} aria-label={`Select ${post.title || "untitled article"}`} onChange={(event) => setSelected((current) => event.target.checked ? [...current, post.id] : current.filter((id) => id !== post.id))} /></td><td className="px-3 py-3"><div className="flex min-w-64 items-center gap-3">{post.cover_image ? <img src={post.cover_image} alt={post.cover_image_alt || ""} className="size-11 rounded-lg bg-[#F2F2F0] object-cover" /> : <span className="grid size-11 place-items-center rounded-lg bg-[#F2F2F0] text-ink-mute"><FileText size={16} /></span>}<div className="min-w-0"><Link href={`/admin/blog/${post.id}`} className="block truncate font-medium hover:underline">{post.title || "Untitled article"}</Link><span className="block truncate text-xs text-ink-mute">/{post.slug}</span></div></div></td><td className="px-3 py-3 text-ink-soft">{post.category || "—"}</td><td className="px-3 py-3"><span className={`rounded-full px-2.5 py-1 text-xs capitalize ${statusStyle[state]}`}>{state === "scheduled" && post.scheduled_at ? `Scheduled · ${new Date(post.scheduled_at).toLocaleString()}` : state}</span></td><td className="px-3 py-3 whitespace-nowrap text-xs text-ink-soft">{new Date(post.scheduled_at || post.published_at || post.updated_at).toLocaleDateString()}</td><td className="px-4 py-3"><div className="flex items-center justify-end gap-2 opacity-60 group-hover:opacity-100"><Link href={`/admin/blog/${post.id}`} className="text-xs text-ink-soft underline">Edit</Link>{post.deleted_at ? <button type="button" disabled={busy} onClick={() => void restore(post)} className="text-xs text-ink-soft underline">Restore</button> : post.status === "published" ? <button type="button" disabled={busy} onClick={() => void updateStatus(post, "unpublished")} className="text-xs text-ink-soft underline">Unpublish</button> : <button type="button" disabled={busy} onClick={() => void updateStatus(post, "published")} className="text-xs text-ink-soft underline">Publish</button>}<button type="button" disabled={busy} onClick={() => void duplicate(post)} aria-label={`Duplicate ${post.title}`} className="rounded p-1 text-ink-mute hover:bg-[#F0F0EE]"><Copy size={14} /></button>{!post.deleted_at && <button type="button" disabled={busy} onClick={() => void deleteOne(post)} aria-label={`Move ${post.title} to deleted`} className="rounded p-1 text-ink-mute hover:bg-red-50 hover:text-red-700"><Trash2 size={14} /></button>}{post.status === "published" && !post.deleted_at && <Link href={`/blog/${encodeURIComponent(post.slug)}`} target="_blank" aria-label={`View ${post.title}`} className="rounded p-1 text-ink-mute hover:bg-[#F0F0EE]"><ExternalLink size={14} /></Link>}</div></td></tr>; })}</tbody></table></div>
        <div className="flex items-center justify-between border-t border-line px-4 py-3"><button type="button" disabled={page <= 1} onClick={() => setPage((value) => Math.max(1, value - 1))} className="rounded-lg border border-line px-3 py-2 text-xs disabled:opacity-40">Previous</button><span className="text-xs text-ink-mute">Page {page} of {pages}</span><button type="button" disabled={page >= pages} onClick={() => setPage((value) => Math.min(pages, value + 1))} className="rounded-lg border border-line px-3 py-2 text-xs disabled:opacity-40">Next</button></div>
      </>}
    </section>
  </div>;
}
