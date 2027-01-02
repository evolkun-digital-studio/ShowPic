"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { Button, ErrorNote } from "@/components/ui";
import { adminBlog } from "@/lib/blog-admin";
import type { BlogSummary } from "@/lib/blog";

const pageSize = 30;
const dayFormat = new Intl.DateTimeFormat(undefined, { dateStyle: "full" });
const timeFormat = new Intl.DateTimeFormat(undefined, { timeStyle: "short" });

export default function PublishingCalendar() {
  const [page, setPage] = useState(1);
  const [refresh, setRefresh] = useState(0);
  const [result, setResult] = useState<{ items: BlogSummary[]; total: number; checkedAt: number }>();
  const [error, setError] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    void adminBlog<{ items: BlogSummary[]; total: number }>(
      `?status=scheduled&sort=scheduled&page=${page}&limit=${pageSize}`, "GET", undefined, controller.signal
    ).then((data) => {
      if (controller.signal.aborted) return;
      const last = Math.max(1, Math.ceil(data.total / pageSize));
      if (page > last) { setPage(last); return; }
      setResult({ ...data, checkedAt: Date.now() });
    }).catch((reason: Error) => { if (!controller.signal.aborted) setError(reason.message); });
    return () => controller.abort();
  }, [page, refresh]);

  const days = new Map<string, { post: BlogSummary; date: Date }[]>();
  for (const post of result?.items || []) {
    if (!post.scheduled_at) continue;
    const date = new Date(post.scheduled_at);
    const day = dayFormat.format(date);
    days.set(day, [...(days.get(day) || []), { post, date }]);
  }

  function load(next: number) {
    setResult(undefined);
    setError("");
    setPage(next);
    setRefresh((value) => value + 1);
  }

  return <div className="space-y-5">
    <header className="flex flex-wrap items-center justify-between gap-3">
      <h1 className="text-2xl font-medium">Publishing calendar</h1>
      <Button variant="secondary" onClick={() => load(page)}>Refresh</Button>
    </header>
    <p className="text-sm text-ink-soft">Publication times use your local time zone.</p>
    <ErrorNote error={error || null} />
    {!result && !error && <p role="status" className="text-sm">Loading schedule...</p>}
    {result && !result.items.length && <p className="text-sm text-ink-soft">No articles are scheduled.</p>}
    {[...days].map(([day, entries]) => <section key={day} className="content-surface rounded-xl border p-4">
      <h2 className="font-medium">{day}</h2>
      <ul className="mt-2 divide-y divide-line">
        {entries.map(({ post, date }) => <li key={post.id} className="flex flex-wrap items-center gap-3 py-2 text-sm">
          <time dateTime={post.scheduled_at || undefined} className="min-w-20">{timeFormat.format(date)}</time>
          <Link href={`/admin/blog/${post.id}`} className="underline">{post.title}</Link>
          {result && date.getTime() < result.checkedAt && <span className="text-amber-800">Overdue</span>}
        </li>)}
      </ul>
    </section>)}
    {result && (page > 1 || result.total > pageSize) && <nav className="flex items-center gap-4 text-sm" aria-label="Schedule pages">
      <Button variant="secondary" disabled={page === 1} onClick={() => load(page - 1)}>Previous</Button>
      <span>Page {page} of {Math.ceil(result.total / pageSize)}</span>
      <Button variant="secondary" disabled={page * pageSize >= result.total} onClick={() => load(page + 1)}>Next</Button>
    </nav>}
  </div>;
}
