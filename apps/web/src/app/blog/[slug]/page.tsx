import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";

type Article = { title: string; slug: string; excerpt: string; content: string; cover_image: string | null; cover_image_alt: string; cover_image_caption: string | null; category: string | null; author_name: string; tags: string[]; key_takeaways: string[]; faq: { question: string; answer: string }[]; published_at: string | null; seo_title: string | null; seo_description: string | null; canonical_url: string | null; robots_index: boolean; og_title: string | null; og_description: string | null; og_image: string | null; twitter_card: string | null };
export const dynamic = "force-dynamic";

async function getPost(slug: string): Promise<Article | null> {
  try {
    const base = process.env.API_INTERNAL_URL || "http://localhost:8000";
    const response = await fetch(`${base}/v1/blog/${encodeURIComponent(slug)}`, { cache: "no-store" });
    return response.ok ? response.json() : null;
  } catch { return null; }
}

type PageProps = { params: Promise<{ slug: string }> };
export async function generateMetadata({ params }: PageProps): Promise<Metadata> {
  const { slug } = await params;
  const post = await getPost(slug);
  if (!post) return { title: "Article not found · ShowPic" };
  return { title: post.seo_title || `${post.title} · ShowPic`, description: post.seo_description || post.excerpt || undefined, alternates: post.canonical_url ? { canonical: post.canonical_url } : undefined, robots: { index: post.robots_index, follow: post.robots_index }, openGraph: { title: post.og_title || post.seo_title || post.title, description: post.og_description || post.seo_description || post.excerpt || undefined, images: post.og_image || post.cover_image ? [post.og_image || post.cover_image!] : undefined, type: "article" }, twitter: { card: post.twitter_card === "summary" ? "summary" : "summary_large_image", title: post.og_title || post.seo_title || post.title, description: post.og_description || post.seo_description || post.excerpt || undefined, images: post.og_image || post.cover_image ? [post.og_image || post.cover_image!] : undefined } };
}

export default async function BlogArticle({ params }: PageProps) {
  const { slug } = await params;
  const post = await getPost(slug);
  if (!post) notFound();
  return <main className="min-h-[100dvh] bg-sp-page px-5 py-10 text-[#111] sm:px-8 sm:py-16">
    <article className="mx-auto max-w-3xl">
      <Link href="/blog" className="text-xl font-bold tracking-[2px]">ShowPic</Link>
      <Link href="/blog" className="mt-12 block text-sm text-ink-soft hover:underline">← All articles</Link>
      <header className="mb-8 mt-8"><p className="text-xs text-ink-mute">{post.category || "Journal"}{post.published_at ? ` · ${new Date(post.published_at).toLocaleDateString()}` : ""}</p><h1 className="mt-3 text-4xl font-medium leading-tight tracking-tight sm:text-5xl">{post.title}</h1>{post.excerpt && <p className="mt-5 text-lg leading-8 text-ink-soft">{post.excerpt}</p>}<p className="mt-4 text-xs text-ink-mute">By {post.author_name || "ShowPic"}</p></header>
      {post.cover_image && <><img src={post.cover_image} alt={post.cover_image_alt || ""} className="mb-3 max-h-[560px] w-full rounded-2xl bg-[#F5F5F3] object-cover" />{post.cover_image_caption && <p className="mb-10 text-center text-xs text-ink-mute">{post.cover_image_caption}</p>}</>}
      {!!post.key_takeaways?.length && <section className="mb-8 content-surface rounded-xl border p-5"><h2 className="text-sm font-semibold">Key takeaways</h2><ul className="mt-3 list-disc space-y-2 pl-5 text-sm leading-6 text-ink-soft">{post.key_takeaways.map((takeaway) => <li key={takeaway}>{takeaway}</li>)}</ul></section>}
      <div className="blog-rich-content whitespace-pre-wrap text-base leading-8 text-[#282824]" dangerouslySetInnerHTML={{ __html: post.content }} />
      {!!post.faq?.length && <section className="mt-10 border-t border-line pt-8"><h2 className="text-2xl font-medium">Frequently asked questions</h2><div className="mt-4 divide-y divide-line">{post.faq.filter((item) => item.question.trim() && item.answer.trim()).map((item) => <details key={item.question} className="py-4"><summary className="cursor-pointer font-medium">{item.question}</summary><p className="mt-3 text-sm leading-7 text-ink-soft">{item.answer}</p></details>)}</div></section>}
      {!!post.tags?.length && <div className="mt-10 flex flex-wrap gap-2">{post.tags.map((tag) => <span key={tag} className="rounded-full bg-[#F5F5F3] px-3 py-1 text-xs text-ink-soft">{tag}</span>)}</div>}
    </article>
  </main>;
}
