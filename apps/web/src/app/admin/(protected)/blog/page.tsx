"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { Button, ErrorNote } from "@/components/ui";
import { adminBlog } from "@/lib/blog-admin";
import { blogDate, blogHref, type BlogSummary, type BlogTerm } from "@/lib/blog";

type Action = "publish" | "unpublish" | "archive" | "restore" | "delete";
const filters = ["all", "draft", "published", "scheduled", "unpublished", "archived", "deleted"] as const;
const metrics = ["total", "published", "draft", "scheduled", "archived", "views"] as const;
const labels = { total: "Total articles", published: "Published", draft: "Drafts", scheduled: "Scheduled", archived: "Archived", views: "Total views" };
type Results = { items: BlogSummary[]; total: number; stats: Record<(typeof metrics)[number], number> };

export default function BlogDashboard() {
  const router = useRouter();
  const [results, setResults] = useState<Results>();
  const [status, setStatus] = useState("all");
  const [sort, setSort] = useState("updated");
  const [text, setText] = useState("");
  const [q, setQuery] = useState("");
  const [contentType, setContentType] = useState("");
  const [category, setCategory] = useState("");
  const [categories, setCategories] = useState<BlogTerm[]>([]);
  const [page, setPage] = useState(1);
  const [selected, select] = useState<string[]>([]);
  const [refresh, setRefresh] = useState(0);
  const [working, setWorking] = useState(false);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const limit = 15;

  useEffect(() => {
    const controller = new AbortController();
    void adminBlog<BlogTerm[]>("/catalog/category", "GET", undefined, controller.signal).then(setCategories).catch(() => {});
    return () => controller.abort();
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    const params = new URLSearchParams({ q, status, sort, category, page: String(page), limit: String(limit) });
    if (contentType) params.set("content_type", contentType);
    void adminBlog<Results>(`?${params}`, "GET", undefined, controller.signal).then((next) => {
      if (controller.signal.aborted) return;
      const lastPage = Math.max(1, Math.ceil(next.total / limit));
      if (page > lastPage) { setPage(lastPage); return; }
      setResults(next);
      setLoading(false);
    }).catch((reason: Error) => { if (!controller.signal.aborted) { setError(reason.message); setLoading(false); } });
    return () => controller.abort();
  }, [q, status, sort, category, contentType, page, refresh]);

  function resetList() { setPage(1); select([]); setError(""); setLoading(true); }

  async function action(ids: string[], command: Action) {
    if (command === "delete" && !window.confirm(`Move ${ids.length} article(s) to Deleted? You can restore them later.`)) return;
    setWorking(true);
    setError("");
    try {
      await adminBlog("/bulk", "POST", { ids, action: command });
      select([]);
      setLoading(true);
      setRefresh((value) => value + 1);
    } catch (reason) { setError((reason as Error).message); }
    finally { setWorking(false); }
  }

  async function duplicate(id: string) {
    setWorking(true);
    setError("");
    try {
      const copy = await adminBlog<BlogSummary>(`/${id}/duplicate`, "POST");
      router.push(`/admin/blog/${copy.id}`);
    } catch (reason) { setError((reason as Error).message); }
    finally { setWorking(false); }
  }

  const items = results?.items || [];
  const pages = Math.max(1, Math.ceil((results?.total || 0) / limit));
  const locked = working || loading;
  const buttonStyle = "min-h-9 px-2 text-sm underline disabled:opacity-40";
  return <div className="space-y-6">
    <h1 className="text-2xl font-medium">All blogs</h1>
    <dl className="grid grid-cols-2 gap-3 lg:grid-cols-3 2xl:grid-cols-6">
      {metrics.map((metric) => <div key={metric} className="content-surface rounded-xl border p-4"><dt className="text-sm text-ink-soft">{labels[metric]}</dt><dd className="mt-2 text-2xl font-medium">{results?.stats[metric]?.toLocaleString() ?? "—"}</dd></div>)}
    </dl>
    <ErrorNote error={error || null} />
    <form className="flex flex-wrap items-end gap-3" onSubmit={(event) => {
      event.preventDefault(); if (q !== text || page > 1) { resetList(); setQuery(text); }
    }}>
      <label className="grid gap-1 text-sm">Search articles<input type="search" value={text} maxLength={200} onChange={(event) => setText(event.target.value)} className="rounded-lg border border-line px-3 py-2" /></label>
      <Button type="submit" variant="secondary" className="!min-h-[32px] !px-4 !py-1">Search</Button>
      <label className="grid gap-1 text-sm">Status<select value={status} onChange={(event) => { resetList(); setStatus(event.target.value); }} className="rounded-lg border border-line px-3 py-2 capitalize">
        {filters.map((filter) => <option key={filter} value={filter}>{filter}</option>)}
      </select></label>
      <label className="grid gap-1 text-sm">Category<select value={category} onChange={(event) => { resetList(); setCategory(event.target.value); }} className="rounded-lg border border-line px-3 py-2">
        <option value="">All categories</option>{categories.map((term) => <option key={term.id}>{term.name}</option>)}
      </select></label>
      <label className="grid gap-1 text-sm">Article type<select value={contentType} onChange={(event) => { resetList(); setContentType(event.target.value); }} className="rounded-lg border border-line px-3 py-2">
        <option value="">All types</option><option value="journal">Journal</option><option value="news">News</option>
      </select></label>
      <label className="grid gap-1 text-sm">Sort<select value={sort} onChange={(event) => { resetList(); setSort(event.target.value); }} className="rounded-lg border border-line px-3 py-2">
        <option value="updated">Recently updated</option><option value="published">Recently published</option><option value="scheduled">Next scheduled</option><option value="title">Title A–Z</option><option value="views">Most views</option>
      </select></label>
    </form>
    <section className="content-surface overflow-hidden rounded-2xl border" aria-busy={loading}>
      {loading ? <p className="p-6 text-sm" role="status">Loading articles…</p> : !items.length ? <p className="p-6 text-sm text-ink-soft">No articles match this view.</p> : <>
        <div className="flex min-h-14 flex-wrap items-center gap-2 border-b border-line px-4 text-sm">
          <input type="checkbox" aria-label="Select all articles on this page" checked={items.every((item) => selected.includes(item.id))}
            onChange={(event) => select(event.target.checked ? items.map(({ id }) => id) : [])} />
          <span className="mr-2">{selected.length ? `${selected.length} selected` : `${results?.total} articles`}</span>
          {!!selected.length && (status === "deleted" ? ["restore"] : ["publish", "unpublish", "archive", "restore", "delete"]).map((command) =>
            <button key={command} type="button" disabled={locked} className={`${buttonStyle} capitalize`} onClick={() => void action(selected, command as Action)}>{command}</button>)}
        </div>
        <div className="overflow-x-auto"><table className="w-full min-w-[620px] text-left text-sm">
          <thead><tr>{["", "Title", "Category", "Status", "Date", "Views", "Actions"].map((name) => <th key={name} scope="col" className="px-3 py-3 font-medium">{name}</th>)}</tr></thead>
          <tbody className="divide-y divide-line">
            {items.map((post) => {
              const state = post.deleted_at ? "deleted" : post.scheduled_at ? "scheduled" : post.status;
              return <tr key={post.id}>
                <td className="px-3 py-2"><input type="checkbox" aria-label={`Select ${post.title}`} checked={selected.includes(post.id)}
                  onChange={(event) => select((current) => event.target.checked ? [...current, post.id] : current.filter((id) => id !== post.id))} /></td>
                <td className="px-3 py-2"><Link href={`/admin/blog/${post.id}`} className="font-medium underline">{post.title}</Link>{post.featured && <span className="block text-xs text-ink-soft">Featured</span>}</td>
                <td className="px-3 py-2">{post.category || "—"}</td><td className="px-3 py-2 capitalize">{state}</td>
                <td className="px-3 py-2">{blogDate(post.scheduled_at || post.published_at || post.updated_at)}</td><td className="px-3 py-2">{post.views}</td>
                <td className="px-3 py-2">{state === "deleted" ? <button disabled={locked} className={buttonStyle} onClick={() => void action([post.id], "restore")}>Restore</button> : <>
                  <button disabled={locked} className={buttonStyle} onClick={() => void duplicate(post.id)}>Duplicate</button>
                  {state === "published" && <Link href={blogHref(post.slug)} className={buttonStyle}>View</Link>}
                  <button disabled={locked} className={buttonStyle} onClick={() => void action([post.id], state === "archived" ? "restore" : "archive")}>{state === "archived" ? "Restore" : "Archive"}</button>
                  <button disabled={locked} className={buttonStyle} onClick={() => void action([post.id], "delete")}>Delete</button>
                </>}</td>
              </tr>;
            })}
          </tbody>
        </table></div>
        <nav aria-label="Article pages" className="flex items-center justify-between border-t border-line px-4 py-3 text-sm">
          <Button variant="secondary" disabled={locked || page <= 1} onClick={() => { setLoading(true); select([]); setPage(page - 1); }}>Previous</Button>
          <span>Page {page} of {pages}</span>
          <Button variant="secondary" disabled={locked || page >= pages} onClick={() => { setLoading(true); select([]); setPage(page + 1); }}>Next</Button>
        </nav>
      </>}
    </section>
  </div>;
}
