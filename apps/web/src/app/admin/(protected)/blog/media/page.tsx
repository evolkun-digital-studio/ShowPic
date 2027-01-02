/* eslint-disable @next/next/no-img-element -- the blog media service provides resized WebP files. */
"use client";

import { useEffect, useState } from "react";
import { Button, ErrorNote } from "@/components/ui";
import { adminBlog } from "@/lib/blog-admin";
import type { BlogMedia } from "@/lib/blog";

type Page = { items: BlogMedia[]; more: boolean };

function MediaCard({ item, working, save }: { item: BlogMedia; working: boolean; save: (item: BlogMedia, archived: boolean) => void }) {
  const [alt, setAlt] = useState(item.alt_text);
  const [caption, setCaption] = useState(item.caption);
  const [copied, setCopied] = useState("");
  return <article className="content-surface overflow-hidden rounded-xl border">
    <img src={item.preview_url} alt={item.alt_text} loading="lazy" className="aspect-video w-full object-cover" />
    <form className="space-y-3 p-4" onSubmit={(event) => { event.preventDefault(); save({ ...item, alt_text: alt, caption }, !!item.archived_at); }}>
      <h2 className="break-all text-sm font-medium">{item.file_name}</h2>
      <label className="grid gap-1 text-sm">Alt text<input className="w-full rounded border border-line p-2" maxLength={300} value={alt} onChange={(e) => setAlt(e.target.value)} /></label>
      <label className="grid gap-1 text-sm">Caption<input className="w-full rounded border border-line p-2" maxLength={400} value={caption} onChange={(e) => setCaption(e.target.value)} /></label>
      <div className="flex flex-wrap gap-3 text-xs">
        <button disabled={working} className="underline">Save details</button>
        <button disabled={working} type="button" className="underline" onClick={() => save({ ...item, alt_text: alt, caption }, !item.archived_at)}>{item.archived_at ? "Restore" : "Archive"}</button>
        <button type="button" className="underline" onClick={() => { void navigator.clipboard.writeText(item.url).then(() => setCopied("Copied")).catch(() => setCopied(item.url)); }}>Copy URL</button>
      </div>
      {copied && <p className="break-all text-xs" role="status">{copied}</p>}
    </form>
  </article>;
}

export default function MediaLibrary() {
  const [data, setData] = useState<Page>();
  const [page, setPage] = useState(1);
  const [archived, setArchived] = useState(false);
  const [query, setQuery] = useState("");
  const [search, setSearch] = useState("");
  const [refresh, setRefresh] = useState(0);
  const [working, setWorking] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    const params = new URLSearchParams({ archived: String(archived), q: query, page: String(page), limit: "18" });
    void adminBlog<Page>(`/media?${params}`, "GET", undefined, controller.signal).then((result) => {
      if (!controller.signal.aborted) { setData(result); setLoading(false); }
    }).catch((reason: Error) => { if (!controller.signal.aborted) { setError(reason.message); setLoading(false); } });
    return () => controller.abort();
  }, [archived, query, page, refresh]);

  async function perform(run: () => Promise<unknown>, done: string) {
    setWorking(true); setError(""); setMessage("");
    try { await run(); setRefresh((value) => value + 1); setMessage(done); }
    catch (reason) { setError((reason as Error).message); }
    finally { setWorking(false); }
  }

  return <div className="space-y-5">
    <h1 className="text-2xl font-medium">Media library</h1>
    <ErrorNote error={error || null} /><p role="status" className="text-sm">{message}</p>
    <div className="flex flex-wrap items-end gap-3">
      <label className="grid gap-1 text-sm">Upload image<input type="file" accept="image/jpeg,image/png,image/webp" disabled={working} onChange={(event) => {
        const file = event.target.files?.[0];
        event.target.value = "";
        if (!file) return;
        const body = new FormData(); body.set("file", file);
        void perform(() => adminBlog("/media", "POST", body), "Image uploaded.");
      }} /></label>
      <form className="flex flex-wrap items-end gap-2" onSubmit={(event) => { event.preventDefault(); if (query !== search || page > 1) { setLoading(true); setQuery(search); setPage(1); } }}>
        <label className="grid gap-1 text-sm">File name<input type="search" maxLength={200} value={search} onChange={(e) => setSearch(e.target.value)} className="rounded-lg border border-line px-3 py-2" /></label>
        <Button type="submit" variant="secondary">Search</Button>
      </form>
      <label className="text-sm"><input type="checkbox" checked={archived} onChange={(e) => { setLoading(true); setArchived(e.target.checked); setPage(1); }} /> Show archived</label>
    </div>
    {loading ? <p role="status">Loading media…</p> : !data?.items.length ? <p className="text-sm text-ink-soft">No images in this view.</p> :
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">{data.items.map((item) => <MediaCard key={item.id} item={item} working={working} save={(next, archived) =>
        void perform(() => adminBlog(`/media/${item.id}`, "PATCH", { alt_text: next.alt_text, caption: next.caption, archived }), "Image details saved.")} />)}</div>}
    {(page > 1 || data?.more) && <nav className="flex items-center gap-4 text-sm" aria-label="Media pages">
      <Button variant="secondary" disabled={page <= 1 || loading} onClick={() => { setLoading(true); setPage(page - 1); }}>Previous</Button>Page {page}
      <Button variant="secondary" disabled={!data?.more || loading} onClick={() => { setLoading(true); setPage(page + 1); }}>Next</Button>
    </nav>}
  </div>;
}
