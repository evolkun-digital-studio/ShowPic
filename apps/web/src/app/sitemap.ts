import type { MetadataRoute } from "next";
import { SITE_URL } from "@/lib/brand";
import { blogHref } from "@/lib/blog";
import { publicBlog } from "@/lib/blog-server";

export default async function sitemap(): Promise<MetadataRoute.Sitemap> {
  const posts = await publicBlog<{ slug: string; updated_at: string; canonical_url: string | null }[]>("/sitemap");
  const entries = (posts ?? []).flatMap(({ slug, updated_at, canonical_url }) => {
    const url = new URL(blogHref(slug), SITE_URL).href;
    return !canonical_url || canonical_url === url ? [{ url, lastModified: updated_at }] : [];
  });
  return [{ url: new URL("/blog", SITE_URL).href }, ...entries];
}
