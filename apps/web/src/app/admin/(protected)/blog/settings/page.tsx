"use client";

import { useEffect, useState } from "react";
import { Button, ErrorNote } from "@/components/ui";
import { adminBlog } from "@/lib/blog-admin";
import type { BlogSettings, BlogSummary } from "@/lib/blog";

const texts = {
  heading: "Blog page heading", description: "Blog page description", seo_title: "Default SEO title",
  seo_description: "Default meta description", social_image: "Default social image URL", cta_heading: "CTA heading",
  cta_description: "CTA description", cta_button: "CTA button text", cta_url: "CTA destination",
} as const;
const switches = {
  show_featured: "Featured articles", show_related: "Related articles", show_author: "Author information",
  show_reading_time: "Reading time", show_toc: "Table of contents",
} as const;

type Redirect = { slug: string; target: string; post_id: string };

export default function SettingsPage() {
  const [form, setForm] = useState<BlogSettings>();
  const [redirects, setRedirects] = useState<Redirect[]>([]);
  const [articles, setArticles] = useState<BlogSummary[]>([]);
  const [slug, setSlug] = useState("");
  const [postId, setPostId] = useState("");
  const [lookup, setLookup] = useState("");
  const [working, setWorking] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    void Promise.all([
      adminBlog<BlogSettings>("/configuration/settings", "GET", undefined, controller.signal),
      adminBlog<Redirect[]>("/configuration/redirects", "GET", undefined, controller.signal),
    ]).then(([settings, rows]) => { if (!controller.signal.aborted) { setForm(settings); setRedirects(rows); } })
      .catch((reason: Error) => { if (!controller.signal.aborted) setError(reason.message); });
    return () => controller.abort();
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    const timer = window.setTimeout(() => {
      const query = new URLSearchParams({ q: lookup, status: "published", limit: "30" });
      void adminBlog<{ items: BlogSummary[] }>(`?${query}`, "GET", undefined, controller.signal).then(({ items }) => {
        if (!controller.signal.aborted) setArticles(items);
      }).catch((reason: Error) => { if (!controller.signal.aborted) setError(reason.message); });
    }, 250);
    return () => { window.clearTimeout(timer); controller.abort(); };
  }, [lookup]);

  async function run(work: () => Promise<void>, done: string) {
    setWorking(true); setError(""); setMessage("");
    try { await work(); setMessage(done); }
    catch (reason) { setError((reason as Error).message); }
    finally { setWorking(false); }
  }

  return <div className="space-y-5"><h1 className="text-2xl font-medium">Blog settings</h1>
    <ErrorNote error={error || null} /><p role="status" className="text-sm">{message}</p>
    {form ? <form className="content-surface grid gap-4 rounded-xl border p-5 md:grid-cols-2" onSubmit={(event) => {
      event.preventDefault(); void run(async () => { setForm(await adminBlog<BlogSettings>("/configuration/settings", "PUT", form)); }, "Settings saved.");
    }}>
      {(Object.keys(texts) as (keyof typeof texts)[]).map((key) => <label key={key} className="grid gap-1 text-sm">{texts[key]}
        {key.endsWith("description") ? <textarea rows={3} className="rounded-lg border border-line p-2" value={form[key]} onChange={(e) => setForm({ ...form, [key]: e.target.value })} />
          : <input required={key === "heading"} className="rounded-lg border border-line p-2" value={form[key]} onChange={(e) => setForm({ ...form, [key]: e.target.value })} />}
      </label>)}
      <label className="grid gap-1 text-sm">Articles per page<input type="number" min={3} max={48} required className="rounded-lg border border-line p-2" value={form.per_page} onChange={(e) => setForm({ ...form, per_page: Number(e.target.value) })} /></label>
      <fieldset className="grid gap-2 text-sm"><legend className="pb-2 font-medium">Show on the public blog</legend>
        {(Object.keys(switches) as (keyof typeof switches)[]).map((key) => <label key={key}><input type="checkbox" checked={form[key]} onChange={(e) => setForm({ ...form, [key]: e.target.checked })} /> {switches[key]}</label>)}
      </fieldset>
      <Button type="submit" disabled={working} className="justify-self-start">Save settings</Button>
    </form> : !error && <p role="status">Loading settings…</p>}
    <section className="content-surface space-y-4 rounded-xl border p-5">
      <h2 className="font-medium">Article redirects</h2>
      <p className="text-sm text-ink-soft">Published article URLs are redirected automatically when their slugs change.</p>
      <form className="flex flex-wrap items-end gap-3" onSubmit={(event) => {
        event.preventDefault();
        void run(async () => {
          await adminBlog("/configuration/redirects", "PUT", { slug, post_id: postId });
          setRedirects(await adminBlog<Redirect[]>("/configuration/redirects")); setSlug(""); setPostId("");
        }, "Redirect saved.");
      }}>
        <label className="grid gap-1 text-sm">Old slug<input className="rounded border border-line p-2" maxLength={220} required value={slug} onChange={(e) => setSlug(e.target.value)} /></label>
        <label className="grid gap-1 text-sm">Find destination<input type="search" className="rounded border border-line p-2" value={lookup} onChange={(e) => setLookup(e.target.value)} /></label>
        <label className="grid gap-1 text-sm">Published article<select className="max-w-64 rounded border border-line p-2" required value={postId} onChange={(e) => setPostId(e.target.value)}>
          <option value="">Choose an article</option>{articles.map((entry) => <option key={entry.id} value={entry.id}>{entry.title}</option>)}
        </select></label>
        <Button disabled={working} type="submit">Save redirect</Button>
      </form>
      {!redirects.length && <p className="text-sm text-ink-soft">No redirects yet.</p>}
      <ul className="divide-y divide-line">{redirects.map((entry) => <li key={entry.slug} className="flex flex-wrap items-center gap-3 py-2 text-sm">
        <span className="break-all">/blog/{entry.slug} → /blog/{entry.target}</span>
        <button className="underline" type="button" disabled={working} onClick={() => {
          if (!window.confirm(`Delete the redirect from /${entry.slug}?`)) return;
          void run(async () => {
            await adminBlog(`/configuration/redirects/${encodeURIComponent(entry.slug)}`, "DELETE");
            setRedirects((rows) => rows.filter((row) => row.slug !== entry.slug));
          }, "Redirect deleted.");
        }}>Delete</button>
      </li>)}</ul>
    </section>
  </div>;
}
