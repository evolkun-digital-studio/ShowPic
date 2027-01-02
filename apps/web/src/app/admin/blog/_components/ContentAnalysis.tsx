import type { Editorial } from "@/lib/blog";

type Input = {
  title: string;
  slug: string;
  excerpt: string;
  cover_image: string | null;
  cover_image_alt: string;
  seo_title: string | null;
  seo_description: string | null;
  focus_keyword: string | null;
  ai_summary: string | null;
  key_takeaways: string[];
  faq: { question: string; answer: string }[];
  editorial: Editorial;
};

export function ContentAnalysis({ article, content }: { article: Input; content: DocumentFragment }) {
  const headings = [...content.querySelectorAll("h1,h2,h3,h4,h5,h6")];
  const images = [...content.querySelectorAll("img")];
  const links = [...content.querySelectorAll("a[href]")];
  const words = (content.textContent || "").trim().split(/\s+/).filter(Boolean).length;
  const effectiveTitle = (article.seo_title || article.title).trim();
  const description = (article.seo_description || article.excerpt).trim();
  const keyword = article.focus_keyword?.trim().toLowerCase();
  const hasHeadingJump = headings.some((heading, index) => index > 0
    && Number(heading.localName.slice(1)) > Number(headings[index - 1].localName.slice(1)) + 1);
  const checks = [
    { label: "Search (SEO)", items: [
      [effectiveTitle.length > 0 && effectiveTitle.length <= 60, "Search title uses 1 to 60 characters"],
      [description.length >= 70 && description.length <= 160, "Search description uses 70 to 160 characters"],
      [article.slug.length > 0, "Article has a URL slug"],
      [!keyword || effectiveTitle.toLowerCase().includes(keyword), "Search title includes the focus keyword when set"],
      [(!article.cover_image || article.cover_image_alt.trim()) && images.every((image) => image.getAttribute("alt")?.trim()), "Images have descriptive alternative text"],
    ] },
    { label: "Answer engines (AEO)", items: [
      [article.excerpt.trim(), "Article has a short summary"],
      [article.key_takeaways.some((item) => item.trim()), "Article includes a key takeaway"],
      [article.faq.some((item) => item.question?.trim() && item.answer?.trim()), "Article includes a complete FAQ"],
      [headings.length > 0 && !hasHeadingJump, "Section headings follow a clear hierarchy"],
    ] },
    { label: "Generative search (GEO)", items: [
      [article.ai_summary?.trim(), "Article has an editorial AI summary"],
      [article.editorial.ai_context.trim(), "Article includes discovery context"],
      [article.editorial.entity_seo.trim(), "Article identifies relevant entities"],
      [article.editorial.expert_quote.trim() && article.editorial.expert_name.trim(), "Expert quote includes attribution"],
      [links.some((link) => /^https?:/i.test(link.getAttribute("href") || "")), "Article links to external sources"],
    ] },
  ] as const;
  return <section className="space-y-3 p-4 text-xs">
    <h2 className="text-sm font-medium">Content analysis</h2>
    <p className="text-ink-soft">{words} words | {headings.length} headings | {images.length} inline images | {links.length} links</p>
    {checks.map(({ label, items }) => <details key={label} className="rounded-lg border border-line p-3">
      <summary className="cursor-pointer font-medium">{label} | {items.filter(([passed]) => passed).length}/{items.length} checks</summary>
      <ul className="mt-2 space-y-1 text-ink-soft">
        {items.map(([passed, message]) => <li key={message}>{passed ? "Pass" : "Review"} | {message}</li>)}
      </ul>
    </details>)}
  </section>;
}
