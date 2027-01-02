export type BlogStatus = "draft" | "published" | "unpublished" | "archived";
export type BlogSummary = {
  id: string; slug: string; title: string; excerpt: string; cover_image: string | null; cover_image_alt: string;
  author_name: string; category: string | null; status: BlogStatus; featured: boolean; views: number;
  published_at: string | null; updated_at: string; scheduled_at: string | null; deleted_at: string | null;
  reading_time: number;
};
export type BlogTerm = { id: string; kind: "category" | "tag" | "author"; name: string; slug: string; description: string; image: string | null };
export type BlogSettings = {
  heading: string; description: string; seo_title: string; seo_description: string; social_image: string;
  per_page: number; cta_heading: string; cta_description: string; cta_button: string; cta_url: string;
  show_featured: boolean; show_related: boolean; show_author: boolean; show_reading_time: boolean; show_toc: boolean;
};
export type Editorial = {
  content_type: "journal" | "news"; expert_quote: string; expert_name: string; expert_role: string;
  expert_organization: string; ai_context: string; entity_seo: string; custom_meta: string[];
  translations?: Partial<Record<BlogLanguage, BlogTranslation>>;
};
export const BLOG_LANGUAGES = { es: "Español", fr: "Français", it: "Italiano", de: "Deutsch", ar: "العربية" };
export type BlogLanguage = keyof typeof BLOG_LANGUAGES;
export type BlogTranslation = Partial<Record<"title" | "excerpt" | "content" | "seo_title" | "seo_description" | "og_title" | "og_description" | "cover_image_alt" | "cover_image_caption", string>>;
export const DEFAULT_EDITORIAL: Editorial = {
  content_type: "journal", expert_quote: "", expert_name: "", expert_role: "", expert_organization: "",
  ai_context: "", entity_seo: "", custom_meta: [],
};
export type Article = BlogSummary & {
  content: string; cover_image_title: string | null; cover_image_caption: string | null; tags: string[]; key_takeaways: string[];
  faq: { question: string; answer: string }[]; callouts: { title?: string; text?: string }[];
  ai_summary: string | null; seo_title: string | null; seo_description: string | null; canonical_url: string | null;
  robots_index: boolean; robots_follow: boolean; og_title: string | null; og_description: string | null;
  og_image: string | null; twitter_card: string | null; breadcrumb_enabled: boolean; editorial: Editorial;
  toc: { id: string; title: string; level: number }[]; category_term: BlogTerm | null;
  tag_terms: BlogTerm[]; author: BlogTerm | null; settings: BlogSettings; related: BlogSummary[];
  language: BlogLanguage | "en"; languages: BlogLanguage[];
};
export type BlogFeed = {
  items: BlogSummary[]; featured: BlogSummary[]; categories: BlogTerm[]; total: number;
  settings: BlogSettings; term: BlogTerm | null;
};
export type BlogMedia = {
  id: string; file_name: string; content_type: string; size_bytes: number; created_at: string;
  url: string; preview_url: string; alt_text: string; caption: string; archived_at: string | null;
};

export const blogHref = (slug: string) => `/blog/${encodeURIComponent(slug)}`;
export const termHref = (term: BlogTerm) => `/blog/${term.kind}/${encodeURIComponent(term.slug)}`;
export const mediaPreview = (value: string) => value.replace(/^(?:\/api\/v1\/blog\/media\/)([\w-]+)$/, "/internal/admin/backend/blogs/media/$1");
export const previewContent = (value: string) => value.replace(/src="(\/api\/v1\/blog\/media\/[\w-]+)"/g, (_, src: string) => `src="${mediaPreview(src)}"`);
export const blogDate = (value: string) => new Intl.DateTimeFormat("en", { dateStyle: "medium", timeZone: "UTC" }).format(new Date(value));
