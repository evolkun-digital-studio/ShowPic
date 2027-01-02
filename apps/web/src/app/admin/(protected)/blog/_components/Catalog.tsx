"use client";

import { useEffect, useState } from "react";
import { Button, ErrorNote } from "@/components/ui";
import { adminBlog } from "@/lib/blog-admin";
import type { BlogTerm } from "@/lib/blog";

const input = "rounded-lg border border-line bg-white px-3 py-2";
const blank = { name: "", slug: "", description: "", image: "" };
const titles = { category: "Categories", tag: "Tags", author: "Authors" };

export function Catalog({ kind }: { kind: BlogTerm["kind"] }) {
  const [entries, setEntries] = useState<BlogTerm[]>();
  const [form, setForm] = useState(blank);
  const [editing, setEditing] = useState("");
  const [working, setWorking] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const path = `/catalog/${kind}`;

  useEffect(() => {
    const controller = new AbortController();
    void adminBlog<BlogTerm[]>(path, "GET", undefined, controller.signal).then(setEntries)
      .catch((reason: Error) => { if (!controller.signal.aborted) setError(reason.message); });
    return () => controller.abort();
  }, [path]);

  function edit(item?: BlogTerm) {
    setEditing(item?.id || "");
    setForm(item ? { name: item.name, slug: item.slug, description: item.description, image: item.image || "" } : blank);
    setMessage("");
  }

  async function save() {
    setWorking(true); setError("");
    try {
      const term = await adminBlog<BlogTerm>(editing ? `${path}/${editing}` : path, editing ? "PUT" : "POST", form);
      setEntries((current) => [...(current || []).filter((entry) => entry.id !== term.id), term].sort((a, b) => a.name.localeCompare(b.name)));
      edit(); setMessage("Entry saved.");
    } catch (reason) { setError((reason as Error).message); }
    finally { setWorking(false); }
  }

  async function remove(item: BlogTerm) {
    if (!window.confirm(`Delete “${item.name}”?`)) return;
    setWorking(true); setError("");
    try {
      await adminBlog(`${path}/${item.id}`, "DELETE");
      setEntries((current) => current?.filter(({ id }) => id !== item.id));
      if (item.id === editing) edit();
      setMessage("Entry deleted.");
    } catch (reason) { setError((reason as Error).message); }
    finally { setWorking(false); }
  }

  return <div className="space-y-5">
    <h1 className="text-2xl font-medium">{titles[kind]}</h1>
    <ErrorNote error={error || null} /><p role="status" className="text-sm">{message}</p>
    <div className="grid gap-5 xl:grid-cols-2">
      <form className="content-surface space-y-4 rounded-xl border p-5" onSubmit={(event) => { event.preventDefault(); void save(); }}>
        <h2 className="font-medium">{editing ? "Edit" : "Create"} {kind}</h2>
        <label className="grid gap-1 text-sm">Name<input required maxLength={kind === "author" ? 100 : kind === "tag" ? 80 : 120} className={input} value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} /></label>
        <label className="grid gap-1 text-sm">URL slug<input placeholder="Generated from name" className={input} maxLength={120} value={form.slug} onChange={(e) => setForm({ ...form, slug: e.target.value })} /></label>
        <label className="grid gap-1 text-sm">{kind === "author" ? "Biography" : "Description"}<textarea className={input} maxLength={2000} rows={4} value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} /></label>
        {kind === "author" && <label className="grid gap-1 text-sm">Avatar URL<input className={input} maxLength={1000} value={form.image} onChange={(e) => setForm({ ...form, image: e.target.value })} /></label>}
        <div className="flex gap-2"><Button type="submit" disabled={working}>{editing ? "Save changes" : "Create entry"}</Button>
          {editing && <Button type="button" variant="secondary" disabled={working} onClick={() => edit()}>Cancel</Button>}</div>
      </form>
      <section className="content-surface rounded-xl border p-5">
        <h2 className="mb-3 font-medium">{titles[kind]}</h2>
        {!entries ? <p className="text-sm text-ink-soft">{error ? "Could not load entries." : "Loading…"}</p> : entries.length === 0 ? <p className="text-sm text-ink-soft">No entries yet.</p> :
          <ul className="divide-y divide-line">{entries.map((entry) => <li key={entry.id} className="flex flex-wrap items-center gap-3 py-3 text-sm">
            <div className="min-w-32 flex-1"><strong className="font-medium">{entry.name}</strong><p className="text-ink-soft">{entry.slug}</p></div>
            <button type="button" disabled={working} className="underline" onClick={() => edit(entry)}>Edit</button>
            <button type="button" disabled={working} className="underline" onClick={() => void remove(entry)}>Delete</button>
          </li>)}</ul>}
      </section>
    </div>
  </div>;
}
