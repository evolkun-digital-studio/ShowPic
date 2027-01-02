"use client";

import { useEffect, useState } from "react";

export function ArticleActions({ slug, title, url }: { slug: string; title: string; url: string }) {
  const [message, setMessage] = useState("");
  useEffect(() => {
    const key = `blog-view:${slug}`;
    try {
      if (sessionStorage.getItem(key)) return;
      sessionStorage.setItem(key, "1");
    } catch { /* Counting still works without browser storage. */ }
    void fetch(`/api/v1/blog/${encodeURIComponent(slug)}/views`, { method: "POST", keepalive: true }).catch(() => {});
  }, [slug]);

  async function share() {
    try {
      if (navigator.share) await navigator.share({ title, url });
      else {
        await navigator.clipboard.writeText(url);
        setMessage("Link copied");
      }
    } catch (error) {
      if (!(error instanceof DOMException && error.name === "AbortError")) setMessage("Copy the link from the address bar.");
    }
  }

  return <div className="flex flex-wrap items-center gap-4 text-sm">
    <button type="button" onClick={share} className="underline">Share article</button>
    <a className="underline" href={`mailto:?subject=${encodeURIComponent(title)}&body=${encodeURIComponent(url)}`}>Email article</a>
    <span aria-live="polite">{message}</span>
  </div>;
}
