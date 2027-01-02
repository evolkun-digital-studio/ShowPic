import "server-only";
import { cache } from "react";
import type { Article, BlogFeed } from "./blog";

export async function publicBlog<T>(path: string): Promise<T | null> {
  const base = process.env.API_INTERNAL_URL || "http://localhost:8000";
  const response = await fetch(`${base}/v1/blog${path}`, { cache: "no-store", signal: AbortSignal.timeout(8000) });
  if (response.status === 404) return null;
  if (!response.ok) throw new Error("Blog service is unavailable");
  return response.json();
}

export const getArticle = cache((slug: string, language = "") =>
  publicBlog<Article | { redirect: string }>(`/${encodeURIComponent(slug)}${language ? `?lang=${encodeURIComponent(language)}` : ""}`));
export const getFeed = cache((query: string) => publicBlog<BlogFeed>(`/feed?${query}`));
