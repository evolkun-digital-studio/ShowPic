/* eslint-disable @next/next/no-img-element -- CMS images are resized by the blog image service. */
import Link from "next/link";
import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { BRAND_NAME, SITE_URL } from "@/lib/brand";
import { blogDate, blogHref, termHref, type BlogSettings, type BlogSummary } from "@/lib/blog";
import { getFeed } from "@/lib/blog-server";

export type Search = Promise<{ q?: string; page?: string }>;
export type Scope = { kind: "category" | "tag"; slug: string };

export function ArticleGrid({ articles, settings }: { articles: BlogSummary[]; settings: BlogSettings }) {
  return <div className="grid gap-x-7 gap-y-10 sm:grid-cols-2 lg:grid-cols-3">
    {articles.map((post) => <article key={post.id}>
      <Link href={blogHref(post.slug)} className="group block">
        {post.cover_image && <img src={post.cover_image} alt={post.cover_image_alt} loading="lazy" decoding="async" className="mb-4 aspect-[4/3] w-full rounded-xl bg-sp-page object-cover" />}
        <p className="text-xs text-ink-soft">{[post.category, post.published_at && blogDate(post.published_at), settings.show_reading_time && `${post.reading_time} min read`].filter(Boolean).join(" · ")}</p>
        <h3 className="mt-2 text-xl font-medium leading-snug group-hover:underline">{post.title}</h3>
        {post.excerpt && <p className="mt-2 line-clamp-3 text-sm leading-6 text-ink-soft">{post.excerpt}</p>}
      </Link>
    </article>)}
  </div>;
}

async function feed(searchParams: Search, scope?: Scope) {
  const search = await searchParams;
  const q = typeof search.q === "string" ? search.q.slice(0, 200).trim() : "";
  const page = Math.max(1, Math.min(10000, Math.floor(Number(search.page) || 1)));
  const query = new URLSearchParams({ q, page: String(page), ...(scope || {}) });
  const data = await getFeed(query.toString());
  if (!data) notFound();
  const path = data.term ? termHref(data.term) : "/blog";
  return { data, q, page, path };
}

export async function listingMetadata(searchParams: Search, scope?: Scope): Promise<Metadata> {
  const { data, path, q, page } = await feed(searchParams, scope);
  const { term, settings } = data;
  const title = term ? `${term.name} | ${BRAND_NAME}` : settings.seo_title || `${settings.heading} | ${BRAND_NAME}`;
  const description = term?.description || settings.seo_description || settings.description;
  const canonical = new URL(path, SITE_URL);
  if (page > 1) canonical.searchParams.set("page", String(page));
  return {
    title, description, alternates: { canonical }, robots: { index: !q, follow: true },
    openGraph: { title, description, url: canonical, images: settings.social_image ? [new URL(settings.social_image, SITE_URL)] : [] },
  };
}

export async function BlogListing({ searchParams, scope }: { searchParams: Search; scope?: Scope }) {
  const { data, q, page, path } = await feed(searchParams, scope);
  const { settings, term, categories, items, featured, total } = data;
  const pages = Math.max(1, Math.ceil(total / settings.per_page));
  const pageHref = (number: number) => `${path}?${new URLSearchParams({ page: String(number), ...(q ? { q } : {}) })}`;

  return <main className="min-h-[100dvh] bg-sp-page px-5 py-12 text-ink sm:px-8 sm:py-20">
    <div className="mx-auto max-w-5xl">
      <Link href="/" className="text-xl font-medium tracking-tight">{BRAND_NAME}</Link>
      <header className="mb-10 mt-12 max-w-2xl">
        <h1 className="text-4xl font-medium tracking-tight sm:text-5xl">{term?.name || settings.heading}</h1>
        <p className="mt-4 leading-7 text-ink-soft">{term?.description || settings.description}</p>
      </header>
      <form action={path} className="flex flex-wrap items-end gap-2">
        <label className="grid gap-1 text-sm">Search articles<input name="q" type="search" defaultValue={q} maxLength={200} className="min-h-11 rounded-lg border border-line bg-white px-3" /></label>
        <button className="btn-dark min-h-11 px-4">Search</button>
        {q && <Link href={path} className="p-3 text-sm underline">Clear search</Link>}
      </form>
      <nav aria-label="Blog categories" className="my-7 flex flex-wrap gap-2">
        <Link href="/blog" aria-current={!term ? "page" : undefined} className="rounded-full border border-line px-3 py-2 text-sm">All articles</Link>
        {categories.map((category) => <Link key={category.id} href={termHref(category)} aria-current={term?.id === category.id ? "page" : undefined} className="rounded-full border border-line px-3 py-2 text-sm aria-[current=page]:bg-white aria-[current=page]:font-medium">{category.name}</Link>)}
      </nav>
      {featured.length > 0 && <section className="my-10 space-y-5"><h2 className="text-2xl font-medium">Featured articles</h2><ArticleGrid articles={featured} settings={settings} /></section>}
      <section className="space-y-5">
        <h2 className="text-2xl font-medium">{q ? "Search results" : "Latest articles"}</h2>
        {items.length ? <ArticleGrid articles={items} settings={settings} /> : <p className="text-sm text-ink-soft">No articles found.</p>}
      </section>
      {pages > 1 && <nav aria-label="Article pages" className="mt-10 flex items-center gap-5 text-sm">
        {page > 1 && <Link className="underline" href={pageHref(page - 1)}>Previous</Link>}
        <span>Page {page} of {pages}</span>
        {page < pages && <Link className="underline" href={pageHref(page + 1)}>Next</Link>}
      </nav>}
    </div>
  </main>;
}
