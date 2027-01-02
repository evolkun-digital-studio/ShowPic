/* eslint-disable @next/next/no-img-element -- CMS images are resized by the blog image service. */
import type { Metadata } from "next";
import Link from "next/link";
import { notFound, permanentRedirect } from "next/navigation";
import { BRAND_NAME, SITE_URL } from "@/lib/brand";
import { BLOG_LANGUAGES, blogDate, blogHref, termHref, type Article } from "@/lib/blog";
import { getArticle } from "@/lib/blog-server";
import { ArticleActions } from "../_components/ArticleActions";
import { ArticleGrid } from "../_components/Listing";

type Props = { params: Promise<{ slug: string }>; searchParams: Promise<{ lang?: string }> };
const absolute = (path: string) => new URL(path, SITE_URL).href;
const localized = (slug: string, lang?: string) => blogHref(slug) + (lang && lang !== "en" ? `?lang=${encodeURIComponent(lang)}` : "");

async function article(params: Props["params"], searchParams: Props["searchParams"]) {
  const input = (await searchParams).lang;
  const lang = input && Object.hasOwn(BLOG_LANGUAGES, input) ? input : "";
  const result = await getArticle((await params).slug, lang);
  if (!result) notFound();
  if ("redirect" in result) permanentRedirect(localized(result.redirect, lang));
  return result;
}

function metadataFor(post: Article) {
  const title = post.seo_title || `${post.title} | ${BRAND_NAME}`;
  const description = post.seo_description || post.excerpt || post.settings.seo_description || undefined;
  const image = post.og_image || post.cover_image || post.settings.social_image;
  const images = image ? [absolute(image)] : undefined;
  const url = (post.language === "en" && post.canonical_url) || absolute(localized(post.slug, post.language));
  return { title, description, images, url };
}

export async function generateMetadata({ params, searchParams }: Props): Promise<Metadata> {
  const post = await article(params, searchParams);
  const { title, description, images, url } = metadataFor(post);
  const social = { title: post.og_title || title, description: post.og_description || description, images };
  const other: Record<string, string> = {};
  for (const line of post.editorial.custom_meta || []) {
    const [name, ...value] = line.split("=");
    if (/^(?:dc\.|citation_|article:)[a-z0-9_.:-]+$/i.test(name.trim())) other[name.trim()] = value.join("=").trim();
  }
  return {
    title, description, alternates: { canonical: url, languages: Object.fromEntries(
      ["en", ...post.languages].map((lang) => [lang, absolute(localized(post.slug, lang))]),
    ) }, robots: { index: post.robots_index, follow: post.robots_follow },
    openGraph: { ...social, url, type: "article", siteName: BRAND_NAME, publishedTime: post.published_at || undefined,
      modifiedTime: post.updated_at, tags: post.tags },
    twitter: { ...social, card: post.twitter_card === "summary" ? "summary" : "summary_large_image" },
    other,
  };
}

function JsonLd({ value }: { value: object }) {
  return <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: JSON.stringify(value).replace(/</g, "\\u003c") }} />;
}

export default async function Page({ params, searchParams }: Props) {
  const post = await article(params, searchParams);
  const { settings, editorial } = post;
  const { url, description, images } = metadataFor(post);
  const ownUrl = absolute(localized(post.slug, post.language));
  const crumbs = [{ name: "Blog", href: "/blog" }, ...(post.category_term ? [{ name: post.category_term.name, href: termHref(post.category_term) }] : []), { name: post.title, href: blogHref(post.slug) }];
  const byline = post.author?.name || post.author_name || BRAND_NAME;
  const contents = post.toc.filter((entry) => entry.title);
  const faqs = (post.faq || []).filter(({ question, answer }) => typeof question === "string" && question.trim() && typeof answer === "string" && answer.trim());

  return <main className="min-h-[100dvh] bg-sp-page px-5 py-10 text-ink sm:px-8 sm:py-16">
    <JsonLd value={{
      "@context": "https://schema.org", "@type": editorial.content_type === "news" ? "NewsArticle" : "BlogPosting",
      headline: post.title, description: description || post.ai_summary || undefined, mainEntityOfPage: url,
      inLanguage: post.language, image: images, datePublished: post.published_at,
      dateModified: post.updated_at, publisher: { "@type": "Organization", name: BRAND_NAME },
      author: settings.show_author ? { "@type": post.author ? "Person" : "Organization", name: byline } : undefined,
      keywords: [post.category, ...post.tags].filter(Boolean).join(", "),
    }} />
    {post.breadcrumb_enabled && <JsonLd value={{ "@context": "https://schema.org", "@type": "BreadcrumbList",
      itemListElement: crumbs.map(({ name, href }, index) => ({ "@type": "ListItem", position: index + 1, name, item: absolute(href) })) }} />}
    {faqs.length > 0 && <JsonLd value={{ "@context": "https://schema.org", "@type": "FAQPage",
      mainEntity: faqs.map(({ question, answer }) => ({
        "@type": "Question", name: question, acceptedAnswer: { "@type": "Answer", text: answer },
      })) }} />}
    <article className="mx-auto max-w-3xl" lang={post.language} dir={post.language === "ar" ? "rtl" : undefined}>
      <Link href="/" className="text-xl font-medium tracking-tight">{BRAND_NAME}</Link>
      <nav className="mt-9" aria-label="Breadcrumb"><ol className="flex flex-wrap items-center gap-2 text-sm text-ink-soft">
        {crumbs.map(({ name, href }, index) => index === crumbs.length - 1
          ? <li key={href} aria-current="page">{name}</li>
          : <li key={href}><Link href={href} className="underline">{name}</Link><span aria-hidden className="ml-2">/</span></li>)}
      </ol></nav>
      {post.languages.length > 0 && <nav aria-label="Article languages" className="mt-4 flex flex-wrap gap-3 text-sm">
        <Link href={blogHref(post.slug)} hrefLang="en" className="underline">English</Link>
        {post.languages.map((lang) => <Link key={lang} href={localized(post.slug, lang)} hrefLang={lang} className="underline">{BLOG_LANGUAGES[lang]}</Link>)}
      </nav>}
      <header className="mb-8 mt-8">
        <h1 className="text-4xl font-medium leading-tight tracking-tight sm:text-5xl">{post.title}</h1>
        {post.excerpt && <p className="mt-5 text-lg leading-8 text-ink-soft">{post.excerpt}</p>}
        <div className="mt-4 flex flex-wrap items-center gap-3 text-sm text-ink-soft">
          {settings.show_author && <span>By {byline}</span>}
          {post.published_at && <time dateTime={post.published_at}>{blogDate(post.published_at)}</time>}
          {post.published_at && blogDate(post.updated_at) !== blogDate(post.published_at) && <time dateTime={post.updated_at}>Updated {blogDate(post.updated_at)}</time>}
          {settings.show_reading_time && <span>{post.reading_time} min read</span>}
        </div>
      </header>
      {post.cover_image && <figure className="mb-8"><img src={post.cover_image} alt={post.cover_image_alt} title={post.cover_image_title || undefined} fetchPriority="high" className="aspect-[16/9] w-full rounded-2xl bg-white object-cover" />
        {post.cover_image_caption && <figcaption className="mt-2 text-sm text-ink-soft">{post.cover_image_caption}</figcaption>}</figure>}
      {settings.show_toc && contents.length > 1 && <nav aria-label="Table of contents" className="mb-8 rounded-xl border border-line bg-white p-5">
        <h2 className="font-medium">On this page</h2>
        <ol className="mt-2 grid gap-1 text-sm">{contents.map((entry) => <li key={entry.id}><a href={`#${entry.id}`} className="underline">{entry.title}</a></li>)}</ol>
      </nav>}
      {post.key_takeaways.length > 0 && <section className="mb-8 rounded-xl border border-line bg-white p-5">
        <h2 className="font-medium">Key takeaways</h2><ul className="mt-3 list-disc space-y-2 pl-5 text-sm leading-6">{post.key_takeaways.map((item, index) => <li key={index}>{item}</li>)}</ul>
      </section>}
      <div className="blog-rich-content overflow-x-auto whitespace-pre-wrap leading-8" dangerouslySetInnerHTML={{ __html: post.content }} />
      {editorial.expert_quote && <figure className="my-8 border-l-2 border-line pl-5"><blockquote>{editorial.expert_quote}</blockquote>
        <figcaption className="mt-2 text-sm text-ink-soft">{[editorial.expert_name, editorial.expert_role, editorial.expert_organization].filter(Boolean).join(", ")}</figcaption>
      </figure>}
      {post.callouts?.map((callout, index) => (callout.title || callout.text) && <aside key={index} className="my-4 rounded-lg border border-line p-4"><strong>{callout.title}</strong><p>{callout.text}</p></aside>)}
      {faqs.length > 0 && <section className="mt-10 border-t border-line pt-8"><h2 className="text-2xl font-medium">Frequently asked questions</h2>
        {faqs.map(({ question, answer }, index) => <details key={index} className="py-3"><summary className="cursor-pointer font-medium">{question}</summary><p className="mt-2">{answer}</p></details>)}
      </section>}
      <div className="my-8 flex flex-wrap gap-2">
        {post.tags.map((tag, index) => {
          const term = post.tag_terms.find(({ name }) => name === tag);
          return term ? <Link key={index} href={termHref(term)} className="rounded-full border border-line px-3 py-1 text-sm">{tag}</Link>
            : <span key={index} className="rounded-full border border-line px-3 py-1 text-sm">{tag}</span>;
        })}
      </div>
      {settings.show_author && post.author?.description && <aside className="my-8 flex items-start gap-4 rounded-xl border border-line p-5">
        {post.author.image && <img alt="" src={post.author.image} loading="lazy" className="size-12 rounded-full object-cover" />}
        <div><h2 className="font-medium">{byline}</h2><p className="mt-1 text-sm text-ink-soft">{post.author.description}</p></div>
      </aside>}
      <ArticleActions slug={post.slug} title={post.title} url={ownUrl} />
      {settings.cta_heading && settings.cta_button && settings.cta_url && <aside className="my-10 rounded-xl border border-line bg-white p-6">
        <h2 className="text-2xl font-medium">{settings.cta_heading}</h2><p className="my-3 text-ink-soft">{settings.cta_description}</p>
        <Link href={settings.cta_url} className="btn-dark inline-flex min-h-11 items-center px-4">{settings.cta_button}</Link>
      </aside>}
    </article>
    {settings.show_related && post.related.length > 0 && <section className="mx-auto mt-12 max-w-5xl space-y-5"><h2 className="text-2xl font-medium">Related articles</h2><ArticleGrid articles={post.related} settings={settings} /></section>}
  </main>;
}
