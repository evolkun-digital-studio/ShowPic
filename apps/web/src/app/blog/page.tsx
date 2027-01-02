import Link from "next/link";

type Article = { title: string; slug: string; excerpt: string; cover_image: string | null; category: string | null; published_at: string };
export const dynamic = "force-dynamic";

async function getPosts(): Promise<Article[]> {
  try {
    const base = process.env.API_INTERNAL_URL || "http://localhost:8000";
    const response = await fetch(`${base}/v1/blog`, { cache: "no-store" });
    return response.ok ? response.json() : [];
  } catch { return []; }
}

export default async function BlogIndex() {
  const posts = await getPosts();
  return <main className="min-h-[100dvh] bg-sp-page px-5 py-12 text-[#111] sm:px-8 sm:py-20">
    <div className="mx-auto max-w-5xl">
      <Link href="/" className="text-xl font-bold tracking-[2px]">ShowPic</Link>
      <header className="mb-10 mt-16 max-w-2xl sm:mb-14"><p className="text-xs uppercase tracking-[.18em] text-ink-mute">ShowPic journal</p><h1 className="mt-3 text-4xl font-medium tracking-tight sm:text-5xl">Ideas for better product imagery</h1><p className="mt-4 text-base leading-7 text-ink-soft">Practical notes on apparel photography, styling and building a stronger visual brand.</p></header>
      {posts.length === 0 ? <p className="text-sm text-ink-soft">New articles are on the way.</p> : <div className="grid gap-x-7 gap-y-10 sm:grid-cols-2 lg:grid-cols-3">{posts.map((post) => <article key={post.slug}>
        <Link href={`/blog/${encodeURIComponent(post.slug)}`} className="group block">
          {/* eslint-disable-next-line @next/next/no-img-element -- covers are admin-managed URLs */}
          {post.cover_image ? <img src={post.cover_image} alt="" className="mb-4 aspect-[4/3] w-full rounded-xl bg-[#F5F5F3] object-cover" /> : <div className="mb-4 aspect-[4/3] rounded-xl bg-[#F5F5F3]" />}
          <p className="text-xs text-ink-mute">{post.category || "Journal"}{post.published_at ? ` · ${new Date(post.published_at).toLocaleDateString()}` : ""}</p>
          <h2 className="mt-2 text-xl font-medium leading-snug group-hover:underline">{post.title}</h2>
          {post.excerpt && <p className="mt-2 line-clamp-3 text-sm leading-6 text-ink-soft">{post.excerpt}</p>}
        </Link>
      </article>)}</div>}
    </div>
  </main>;
}
