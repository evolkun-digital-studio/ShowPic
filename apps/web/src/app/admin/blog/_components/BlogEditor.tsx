"use client";

/* eslint-disable @next/next/no-img-element -- the blog media service resizes CMS images. */

import Link from "next/link";
import { useEffect, useMemo, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { AlignLeft, ArrowLeft, Bold, Code2, Eye, Heading2, ImagePlus, Italic, Link2, List, ListOrdered, MoreHorizontal, PanelRight, Quote, Redo2, Underline, Undo2, X } from "lucide-react";
import { adminFetch } from "@/lib/admin-client";
import { adminBlog } from "@/lib/blog-admin";
import { BRAND_NAME } from "@/lib/brand";
import { BLOG_LANGUAGES, DEFAULT_EDITORIAL, blogDate, mediaPreview, previewContent, type BlogLanguage, type BlogMedia, type BlogStatus, type BlogSummary, type BlogTerm, type BlogTranslation, type Editorial } from "@/lib/blog";
import { safeEditorUrl, sanitizeEditorHTML } from "@/lib/blog-editor";

import { ContentAnalysis } from "./ContentAnalysis";

type Status = BlogStatus;
type Post = { id: string; title: string; slug: string; excerpt: string; content: string; cover_image: string | null; cover_image_alt: string; cover_image_title: string | null; cover_image_caption: string | null; cover_image_description: string | null; author_name: string; category: string | null; tags: string[]; seo_title: string | null; seo_description: string | null; ai_summary: string | null; key_takeaways: string[]; faq: { question: string; answer: string }[]; callouts: Record<string, string>[]; focus_keyword: string | null; secondary_keywords: string[]; canonical_url: string | null; robots_index: boolean; og_title: string | null; og_description: string | null; og_image: string | null; twitter_card: string | null; breadcrumb_enabled: boolean; status: Status; robots_follow: boolean; featured: boolean; related_ids: string[]; editorial: Editorial; review_status: string; review_note: string | null; draft_publication_at?: string | null; published_at: string | null; scheduled_at: string | null; deleted_at: string | null; updated_at: string };
type Form = Omit<Post, "id" | "scheduled_at" | "deleted_at" | "updated_at" | "review_status" | "review_note" | "draft_publication_at">;
type Revision = { id: string; title: string; author_name: string; created_at: string };
type MediaItem = BlogMedia;
const blank: Form = { title: "", slug: "", excerpt: "", content: "", cover_image: "", cover_image_alt: "", cover_image_title: "", cover_image_caption: "", cover_image_description: "", author_name: "", category: "", tags: [], seo_title: "", seo_description: "", ai_summary: "", key_takeaways: [], faq: [], callouts: [], focus_keyword: "", secondary_keywords: [], canonical_url: "", robots_index: true, og_title: "", og_description: "", og_image: "", twitter_card: "summary_large_image", breadcrumb_enabled: true, status: "draft", published_at: null, robots_follow: true, featured: false, related_ids: [], editorial: DEFAULT_EDITORIAL };
const toolbar = [
  { label: "Heading", icon: Heading2, command: "formatBlock", value: "h2" },
  { label: "Bold", icon: Bold, command: "bold" }, { label: "Italic", icon: Italic, command: "italic" },
  { label: "Underline", icon: Underline, command: "underline" }, { label: "Quote", icon: Quote, command: "formatBlock", value: "blockquote" },
  { label: "Bulleted list", icon: List, command: "insertUnorderedList" }, { label: "Numbered list", icon: ListOrdered, command: "insertOrderedList" },
];

async function message(response: Response, fallback: string) { const body = await response.json().catch(() => null); return body?.error?.message || fallback; }
function slugify(value: string) { return value.toLowerCase().normalize("NFKD").replace(/[\u0300-\u036f]/g, "").replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, ""); }
function dateInput(value: string | null) {
  if (!value) return "";
  const date = new Date(value);
  return new Date(date.getTime() - date.getTimezoneOffset() * 60_000).toISOString().slice(0, 16);
}
function formFromPost(post: Post): Form {
  return {
    title: post.title, slug: post.slug, excerpt: post.excerpt, content: previewContent(post.content),
    cover_image: post.cover_image || "", cover_image_alt: post.cover_image_alt || "",
    cover_image_title: post.cover_image_title || "", cover_image_caption: post.cover_image_caption || "",
    cover_image_description: post.cover_image_description || "", author_name: post.author_name || "",
    category: post.category || "", tags: post.tags || [], seo_title: post.seo_title || "",
    seo_description: post.seo_description || "", ai_summary: post.ai_summary || "",
    key_takeaways: post.key_takeaways || [], faq: post.faq || [], callouts: post.callouts || [],
    focus_keyword: post.focus_keyword || "", secondary_keywords: post.secondary_keywords || [],
    canonical_url: post.canonical_url || "", robots_index: post.robots_index ?? true,
    og_title: post.og_title || "", og_description: post.og_description || "", og_image: post.og_image || "",
    twitter_card: post.twitter_card || "summary_large_image", breadcrumb_enabled: post.breadcrumb_enabled ?? true,
    status: post.status, published_at: post.draft_publication_at || post.published_at, robots_follow: post.robots_follow ?? true,
    featured: post.featured ?? false, related_ids: post.related_ids || [], editorial: { ...DEFAULT_EDITORIAL, ...post.editorial },
  };
}
function safePreview(html: string) { return previewContent(sanitizeEditorHTML(html)); }

function openDialog(element: HTMLDialogElement | null) {
  if (element && !element.open) element.showModal();
}

function escapeText(value: string) {
  return value.replace(/[&<>"']/g, (char) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[char] || char);
}

const input = "rounded-lg border border-line px-3 py-2 text-sm";

export default function BlogEditor({ postId: initialPostId }: { postId: string | null }) {
  const router = useRouter();
  const [createdId, setCreatedId] = useState<string | null>(null);
  const postId = initialPostId || createdId;
  const editor = useRef<HTMLDivElement>(null);
  const mediaDialog = useRef<HTMLDialogElement>(null);
  const savedRange = useRef<Range | null>(null);
  const commandRange = useRef<Range | null>(null);
  const [lastUpdated, setLastUpdated] = useState<string | null>(null);
  const inFlight = useRef(false);
  const [htmlMode, setHtmlMode] = useState(false);
  const [language, setLanguage] = useState<BlogLanguage>("es");
  const [terms, setTerms] = useState<BlogTerm[]>([]);
  const [related, setRelated] = useState<BlogSummary[]>([]);
  const [relatedQuery, setRelatedQuery] = useState("");
  const [review, setReview] = useState("draft");
  const [reviewNote, setReviewNote] = useState("");
  const [compareId, setCompareId] = useState("");
  const [changes, setChanges] = useState<Record<string, { before: unknown; after: unknown }> | null>(null);
  const [mediaPage, setMediaPage] = useState(1);
  const [mediaMore, setMediaMore] = useState(false);
  const [mediaSearch, setMediaSearch] = useState("");

  const [form, setForm] = useState<Form>(blank);
  const [original, setOriginal] = useState<Form>(blank);
  const [loaded, setLoaded] = useState(!postId);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [panel, setPanel] = useState<"document" | "seo" | "enrich">("document");
  const [panelOpen, setPanelOpen] = useState(true);
  const [preview, setPreview] = useState(false);
  const [moreOpen, setMoreOpen] = useState(false);
  const [focusMode, setFocusMode] = useState(false);
  const [savedAt, setSavedAt] = useState<Date | null>(null);
  const [scheduledAt, setScheduledAt] = useState("");
  const [deletedAt, setDeletedAt] = useState<string | null>(null);
  const [scheduleInput, setScheduleInput] = useState("");
  const [revisions, setRevisions] = useState<Revision[]>([]);
  const [mediaOpen, setMediaOpen] = useState(false);
  const [mediaItems, setMediaItems] = useState<MediaItem[]>([]);
  const [mediaTarget, setMediaTarget] = useState<"cover" | "content" | "social">("cover");
  const [mediaLoading, setMediaLoading] = useState(false);
  const [mediaError, setMediaError] = useState("");
  const [recoverySnapshot, setRecoverySnapshot] = useState<{ form: Partial<Form>; savedAt: string } | null>(null);
  const recoveryKey = `showpic-blog-draft-v1:${postId || "new"}`;

  useEffect(() => {
    if (!postId || postId === createdId) return;
    let cancelled = false;
    void adminFetch(`/blogs/${postId}`).then(async (response) => {
      if (!response.ok) throw new Error(await message(response, "Could not load this article."));
      const post: Post = await response.json();
      const next = formFromPost(post);
      if (!cancelled) { setLastUpdated(post.updated_at); setReview(post.review_status); setReviewNote(post.review_note || ""); setForm(next); setOriginal(next); setScheduledAt(post.scheduled_at || ""); setScheduleInput(dateInput(post.scheduled_at)); setDeletedAt(post.deleted_at); setLoaded(true); }
    }).catch((err: unknown) => { if (!cancelled) { setError(err instanceof Error ? err.message : "Could not load this article."); setLoaded(true); } });
    return () => { cancelled = true; };
  }, [postId, createdId]);
  useEffect(() => { if (loaded && editor.current && editor.current.innerHTML !== form.content) editor.current.innerHTML = form.content; }, [loaded, form.content, htmlMode]);
  useEffect(() => {
    if (!loaded) return;
    try {
      const raw = localStorage.getItem(recoveryKey);
      if (!raw) return;
      const parsed = JSON.parse(raw) as { form?: Partial<Form>; savedAt?: string };
      if (parsed.form && parsed.savedAt && parsed.savedAt !== "") setRecoverySnapshot({ form: parsed.form, savedAt: parsed.savedAt });
    } catch { /* Storage may be disabled or contain an unreadable backup. */ }
  }, [loaded, recoveryKey]);
  useEffect(() => {
    if (!postId) return;
    let active = true;
    void adminFetch(`/blogs/${postId}/revisions`).then(async (response) => {
      if (response.ok && active) setRevisions(await response.json());
    }).catch(() => undefined);
    return () => { active = false; };
  }, [postId]);

  useEffect(() => {
    const controller = new AbortController();
    void Promise.all(["category", "tag", "author"].map((kind) => adminBlog<BlogTerm[]>(`/catalog/${kind}`, "GET", undefined, controller.signal)))
      .then((groups) => { if (!controller.signal.aborted) setTerms(groups.flat()); }).catch(() => {});
    return () => controller.abort();
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    const timer = window.setTimeout(() => {
      const query = new URLSearchParams({ status: "published", q: relatedQuery, limit: "20" });
      void adminBlog<{ items: BlogSummary[] }>(`?${query}`, "GET", undefined, controller.signal)
        .then(({ items }) => { if (!controller.signal.aborted) setRelated(items.filter(({ id }) => id !== postId)); }).catch(() => {});
    }, 240);
    return () => { window.clearTimeout(timer); controller.abort(); };
  }, [postId, relatedQuery]);

  const dirty = JSON.stringify(form) !== JSON.stringify(original);
  const analysisContent = useMemo(() => {
    if (typeof document === "undefined") return null;
    const template = document.createElement("template");
    template.innerHTML = sanitizeEditorHTML(form.content).replace(/></g, "> <");
    return template.content;
  }, [form.content]);
  const wordCount = (analysisContent?.textContent || "").trim().split(/\s+/).filter(Boolean).length;
  const readTime = Math.max(1, Math.ceil(wordCount / 220));
  const update = <K extends keyof Form>(key: K, value: Form[K]) => setForm((old) => ({ ...old, [key]: value }));
  useEffect(() => {
    if (!loaded || !dirty) return;
    const timer = window.setTimeout(() => {
      try { localStorage.setItem(recoveryKey, JSON.stringify({ form, savedAt: new Date().toISOString() })); }
      catch { /* A full or disabled browser store cannot hold a recovery copy. */ }
    }, 600);
    return () => window.clearTimeout(timer);
  }, [dirty, form, loaded, recoveryKey]);

  function runCommand(command: string, value?: string) {
    if (!editor.current || deletedAt) return;
    editor.current.focus();
    const selection = window.getSelection();
    if (selection && !editor.current.contains(selection.anchorNode) && commandRange.current
      && editor.current.contains(commandRange.current.commonAncestorContainer)) {
      selection.removeAllRanges();
      selection.addRange(commandRange.current);
    }
    document.execCommand(command, false, value);
    if (editor.current) update("content", editor.current.innerHTML);
  }
  function addLink() {
    const url = window.prompt("Enter a URL or a page path");
    if (!url) return;
    if (!safeEditorUrl(url, true)) { setError("Enter a valid link."); return; }
    runCommand("createLink", url.trim());
  }

  function addTable() {
    const rows = Number(window.prompt("Number of rows", "3"));
    const columns = Number(window.prompt("Number of columns", "3"));
    if (!Number.isInteger(rows) || !Number.isInteger(columns) || rows < 1 || columns < 1 || rows > 20 || columns > 12) return;
    runCommand("insertHTML", `<table><thead><tr>${"<th>Heading</th>".repeat(columns)}</tr></thead><tbody>${`<tr>${"<td><br></td>".repeat(columns)}</tr>`.repeat(rows - 1)}</tbody></table><p><br></p>`);
  }

  function editTable(action: "row" | "column" | "remove") {
    const selection = window.getSelection();
    const selected = selection?.anchorNode;
    const anchor = selected && editor.current?.contains(selected) ? selected : commandRange.current?.startContainer;
    const node = anchor instanceof Element ? anchor : anchor?.parentElement;
    const cell = node?.closest<HTMLTableCellElement>("th,td");
    const row = cell?.parentElement as HTMLTableRowElement | null;
    const table = cell?.closest("table");
    if (!selection || !row || !cell || !table || !editor.current?.contains(table)) {
      setError("Place the cursor in a table cell first.");
      return;
    }
    if (action === "remove" && !window.confirm("Remove this table?")) return;
    const next = table.cloneNode(true) as HTMLTableElement;
    if (action !== "remove") {
      const rows = [...next.rows];
      if (rows.some((item) => [...item.cells].some((entry) => entry.colSpan > 1 || entry.rowSpan > 1))) {
        setError("Use HTML editing to change the shape of a table with merged cells.");
        return;
      }
      if (action === "row") {
        const body = next.tBodies[0] || next.createTBody();
        const nextRow = row.parentElement?.tagName === "TABLE" || row.parentElement?.tagName === "TBODY"
          ? rows[row.rowIndex].parentElement as HTMLTableSectionElement
          : body;
        const inserted = nextRow.tagName === "TABLE" ? next.insertRow(row.rowIndex + 1)
          : nextRow.insertRow(row.parentElement?.tagName === "TBODY" ? row.sectionRowIndex + 1 : -1);
        for (let index = 0; index < row.cells.length; index++) inserted.insertCell().innerHTML = "<br>";
      } else {
        for (const item of rows) {
          const after = item.cells[cell.cellIndex];
          const entry = document.createElement(after?.tagName === "TH" ? "th" : "td");
          entry.innerHTML = "<br>";
          item.insertBefore(entry, after?.nextSibling || null);
        }
      }
    }
    editor.current.focus();
    const range = document.createRange();
    range.selectNode(table);
    selection.removeAllRanges();
    selection.addRange(range);
    runCommand("insertHTML", action === "remove" ? "<p><br></p>" : next.outerHTML);
    setError("");
  }

  function insertImage(url: string, alt: string, caption: string) {
    runCommand("insertHTML", `<figure><img src="${escapeText(url)}" alt="${escapeText(alt)}" />${caption ? `<figcaption>${escapeText(caption)}</figcaption>` : ""}</figure><p><br></p>`);
  }

  function imageFromUrl() {
    const url = window.prompt("Image URL");
    if (!url) return;
    if (!safeEditorUrl(url)) { setError("Enter a valid image URL."); return; }
    const alt = window.prompt("Alternative text");
    if (alt === null) return;
    const caption = window.prompt("Image caption (optional)");
    if (caption !== null) insertImage(mediaPreview(url.trim()), alt, caption);
  }

  function editImage(element: HTMLImageElement) {
    const alt = window.prompt("Alternative text", element.alt);
    if (alt === null) return;
    const figure = element.closest("figure");
    const before = figure?.querySelector("figcaption");
    const caption = window.prompt("Image caption (optional)", before?.textContent || "");
    if (caption === null) return;
    const title = window.prompt("Image title (optional)", element.getAttribute("title") || "");
    if (title === null) return;
    const width = window.prompt("Image width in pixels (blank for automatic)", element.getAttribute("width") || "");
    if (width === null) return;
    if (width && !/^[1-9]\d{0,3}$/.test(width)) { setError("Enter a width from 1 to 9999 pixels."); return; }
    element.alt = alt;
    if (title) element.title = title;
    else element.removeAttribute("title");
    if (width) element.width = Number(width);
    else element.removeAttribute("width");
    element.removeAttribute("height");
    if (before) {
      if (caption) before.textContent = caption;
      else before.remove();
    } else if (caption) {
      const parent = figure || document.createElement("figure");
      if (!figure) { element.replaceWith(parent); parent.append(element); }
      const label = document.createElement("figcaption");
      label.textContent = caption;
      parent.append(label);
    }
    if (editor.current) update("content", editor.current.innerHTML);
  }

  async function loadMedia(page: number, query: string) {
    setMediaLoading(true); setMediaError("");
    try {
      const data = await adminBlog<{ items: MediaItem[]; more: boolean }>(`/media?${new URLSearchParams({ page: String(page), q: query })}`);
      setMediaItems(data.items); setMediaPage(page); setMediaMore(data.more);
    } catch (err) { setMediaError((err as Error).message); }
    finally { setMediaLoading(false); }
  }

  function openMedia(target: "cover" | "content" | "social") {
    const selection = window.getSelection();
    savedRange.current = selection?.rangeCount && editor.current?.contains(selection.anchorNode) ? selection.getRangeAt(0).cloneRange() : null;
    setMediaTarget(target); setMediaOpen(true); setMediaSearch("");
    void loadMedia(1, "");
  }
  async function uploadMedia(file: File, insert = false) {
    const allowedTypes = new Set(["image/jpeg", "image/png", "image/webp"]);
    if (!allowedTypes.has(file.type)) {
      setMediaError("Choose a JPEG, PNG or WebP image.");
      return;
    }
    if (file.size > 20 * 1024 * 1024) {
      setMediaError("This image is larger than the 20 MB upload limit.");
      return;
    }
    setMediaLoading(true); setMediaError("");
    try {
      const body = new FormData(); body.append("file", file);
      const response = await adminFetch("/blogs/media", { method: "POST", body });
      if (!response.ok) throw new Error(await message(response, `Image upload failed (${response.status}).`));
      const asset: MediaItem = await response.json();
      if (insert && editor.current) {
        editor.current.focus();
        const selection = window.getSelection();
        if (selection && savedRange.current && editor.current.contains(savedRange.current.commonAncestorContainer)) {
          selection.removeAllRanges();
          selection.addRange(savedRange.current);
        }
        insertImage(asset.preview_url, "", "");
      } else setMediaItems((items) => [asset, ...items]);
    } catch (err) { setMediaError(err instanceof Error ? err.message : "Image upload failed."); }
    finally { setMediaLoading(false); }
  }
  function chooseMedia(asset: MediaItem) {
    if (mediaTarget === "cover") {
      update("cover_image", asset.url); update("cover_image_alt", asset.alt_text); update("cover_image_caption", asset.caption);
    } else if (mediaTarget === "social") {
      update("og_image", asset.url);
    } else {
      const alt = window.prompt("Alternative text", asset.alt_text);
      if (alt === null) return;
      const caption = window.prompt("Image caption (optional)", asset.caption);
      if (caption === null) return;
      mediaDialog.current?.close();
      editor.current?.focus();
      const selection = window.getSelection();
      if (savedRange.current && selection) {
        selection.removeAllRanges(); selection.addRange(savedRange.current);
      }
      insertImage(asset.preview_url, alt, caption);
    }
    setMediaOpen(false);
  }

  async function save(status: Status = form.status, autosave = false) {
    if (!form.title.trim()) { setError("Add an article title before saving."); return; }
    if (inFlight.current) return;
    inFlight.current = true;
    setBusy(true); setError("");
    const snapshot = form;
    const body = { ...form, content: sanitizeEditorHTML(form.content), status, expected_updated_at: lastUpdated };
    try {
      const response = await adminFetch(postId ? `/blogs/${postId}` : "/blogs", { method: postId ? "PUT" : "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
      if (!response.ok) throw new Error(await message(response, "Could not save this article."));
      const post: Post = await response.json();
      const next = formFromPost(post);
      setLastUpdated(post.updated_at);
      setForm((current) => current === snapshot ? next : { ...current, status: next.status });
      setOriginal(next); setSavedAt(new Date());
      setScheduledAt(post.scheduled_at || ""); setScheduleInput(dateInput(post.scheduled_at));
      setDeletedAt(post.deleted_at);
      try { localStorage.removeItem(recoveryKey); } catch { /* Storage may be disabled. */ }
      setRecoverySnapshot(null);
      if (!postId) {
        if (autosave) {
          setCreatedId(post.id);
          window.history.replaceState(null, "", `/admin/blog/${post.id}`);
        } else router.replace(`/admin/blog/${post.id}`);
      }
      if (postId) {
        const result = await adminFetch(`/blogs/${post.id}/revisions`);
        if (result.ok) setRevisions(await result.json());
      }
    } catch (err) { setError(err instanceof Error ? err.message : "Could not save this article."); }
    finally { inFlight.current = false; setBusy(false); }
  }

  const saveDraft = useRef(save);
  useEffect(() => { saveDraft.current = save; });
  useEffect(() => {
    if (!loaded || deletedAt || !dirty || busy || error || !form.title.trim() || form.status !== "draft" || scheduledAt || (!postId && !wordCount)) return;
    const timer = window.setTimeout(() => { void saveDraft.current("draft", true); }, 2500);
    return () => window.clearTimeout(timer);
  }, [postId, loaded, deletedAt, dirty, busy, error, form, scheduledAt, wordCount]);

  async function setReviewStatus(status: string) {
    if (!postId) return;
    setBusy(true); setError("");
    try {
      const post = await adminBlog<Post>(`/${postId}/review`, "PATCH", { status, note: reviewNote });
      setLastUpdated(post.updated_at); setReview(post.review_status); setReviewNote(post.review_note || "");
    } catch (reason) { setError((reason as Error).message); }
    finally { setBusy(false); }
  }

  async function compareVersion(id: string) {
    if (!postId || !compareId || id === compareId) return;
    try {
      setChanges(await adminBlog(`/${postId}/revisions/${compareId}/compare/${id}`));
    } catch (reason) { setError((reason as Error).message); }
  }

  async function deletePost() {
    if (!postId || !window.confirm("Move this article to Deleted? You can restore it later.")) return;
    setBusy(true); setError("");
    try { const response = await adminFetch(`/blogs/${postId}`, { method: "DELETE" }); if (!response.ok) throw new Error(await message(response, "Could not delete this article.")); router.push("/admin/blog"); }
    catch (err) { setError(err instanceof Error ? err.message : "Could not delete this article."); }
    finally { setBusy(false); }
  }
  async function schedulePost() {
    if (!postId || dirty || !scheduleInput) return;
    setBusy(true); setError("");
    try {
      const response = await adminFetch(`/blogs/${postId}/schedule`, { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ scheduled_at: new Date(scheduleInput).toISOString() }) });
      if (!response.ok) throw new Error(await message(response, "Could not schedule this article."));
      const post: Post = await response.json(); setLastUpdated(post.updated_at); setScheduledAt(post.scheduled_at || ""); setScheduleInput(dateInput(post.scheduled_at)); setSavedAt(new Date());
    } catch (err) { setError(err instanceof Error ? err.message : "Could not schedule this article."); }
    finally { setBusy(false); }
  }
  async function unschedulePost() {
    if (!postId) return;
    setBusy(true); setError("");
    try {
      const response = await adminFetch(`/blogs/${postId}/unschedule`, { method: "PATCH" });
      if (!response.ok) throw new Error(await message(response, "Could not remove the schedule."));
      const post: Post = await response.json(); setLastUpdated(post.updated_at); setScheduledAt(""); setScheduleInput(""); setSavedAt(new Date());
    } catch (err) { setError(err instanceof Error ? err.message : "Could not remove the schedule."); }
    finally { setBusy(false); }
  }
  async function restoreRevision(revision: Revision) {
    if (!postId || !window.confirm(`Restore the article version “${revision.title}” from ${new Date(revision.created_at).toLocaleString()}?`)) return;
    setBusy(true); setError("");
    try {
      const response = await adminFetch(`/blogs/${postId}/revisions/${revision.id}/restore`, { method: "POST" });
      if (!response.ok) throw new Error(await message(response, "Could not restore this version."));
      const post: Post = await response.json(); setLastUpdated(post.updated_at); const next = formFromPost(post); setForm(next); setOriginal(next); setScheduledAt(post.scheduled_at || ""); setScheduleInput(dateInput(post.scheduled_at)); setDeletedAt(post.deleted_at);
      if (editor.current) editor.current.innerHTML = next.content;
      const history = await adminFetch(`/blogs/${postId}/revisions`); if (history.ok) setRevisions(await history.json());
    } catch (err) { setError(err instanceof Error ? err.message : "Could not restore this version."); }
    finally { setBusy(false); }
  }
  function restoreRecovery() {
    if (!recoverySnapshot) return;
    const next = { ...form, ...recoverySnapshot.form, content: safePreview(recoverySnapshot.form.content || "") };
    setForm(next); if (editor.current) editor.current.innerHTML = next.content;
    setRecoverySnapshot(null);
  }
  function discardRecovery() { localStorage.removeItem(recoveryKey); setRecoverySnapshot(null); }
  async function restorePost() {
    if (!postId) return;
    setBusy(true); setError("");
    try { const response = await adminFetch(`/blogs/${postId}/restore`, { method: "PATCH" }); if (!response.ok) throw new Error(await message(response, "Could not restore this article.")); const post: Post = await response.json(); setLastUpdated(post.updated_at); setDeletedAt(post.deleted_at); update("status", post.status); setOriginal((current) => ({ ...current, status: post.status })); }
    catch (err) { setError(err instanceof Error ? err.message : "Could not restore this article."); }
    finally { setBusy(false); }
  }
  function downloadHtml() {
    const blob = new Blob([`<!doctype html><html><head><meta charset="utf-8"><title>${form.title.replace(/[<>]/g, "")}</title></head><body><h1>${form.title.replace(/[<>]/g, "")}</h1>${safePreview(editor.current?.innerHTML || form.content)}</body></html>`], { type: "text/html" });
    const href = URL.createObjectURL(blob); const link = document.createElement("a"); link.href = href; link.download = `${form.slug || slugify(form.title) || "article"}.html`; link.click(); URL.revokeObjectURL(href);
  }

  if (!loaded) return <main className="grid min-h-[100dvh] place-items-center text-sm text-ink-mute">Loading article…</main>;
  const statusLabel = deletedAt ? "Deleted" : scheduledAt ? "Scheduled" : form.status === "published" ? "Published" : form.status === "unpublished" ? "Unpublished" : form.status === "archived" ? "Archived" : "Draft";
  return <main className={`min-h-[100dvh] bg-sp-page text-[#111] ${focusMode ? "blog-editor-focus" : ""}`}>
    <header className="sticky top-0 z-30 flex min-h-16 flex-wrap items-center justify-between gap-2 border-b border-line bg-white/95 px-3 backdrop-blur sm:px-5">
      <div className="flex min-w-0 items-center gap-2"><Link href="/admin/blog" aria-label="Back to articles" className="grid size-9 place-items-center rounded-lg hover:bg-[#F3F3F1]"><ArrowLeft size={18} /></Link><div className="hidden min-w-0 sm:block"><p className="max-w-56 truncate text-sm font-medium">{form.title || "Untitled article"}</p><p className={`text-[11px] ${dirty ? "text-[#9A671B]" : "text-ink-mute"}`}>{busy ? "Saving…" : dirty ? "Unsaved changes" : savedAt ? `Saved at ${savedAt.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })}` : postId ? "All changes saved" : "New article"}</p></div></div>
      <div className="flex items-center gap-1"><span className="mr-1 hidden rounded-full bg-[#F2F2F0] px-2.5 py-1 text-xs capitalize text-ink-soft md:inline-flex">{statusLabel}</span><button type="button" title="Undo" onClick={() => runCommand("undo")} className="hidden size-9 place-items-center rounded-lg hover:bg-[#F3F3F1] sm:grid"><Undo2 size={16} /></button><button type="button" title="Redo" onClick={() => runCommand("redo")} className="hidden size-9 place-items-center rounded-lg hover:bg-[#F3F3F1] sm:grid"><Redo2 size={16} /></button><button type="button" onClick={() => setPreview(true)} title="Preview article" className="grid size-9 place-items-center rounded-lg hover:bg-[#F3F3F1]"><Eye size={17} /></button><button type="button" onClick={() => setPanelOpen((value) => !value)} title="Toggle settings" className="grid size-9 place-items-center rounded-lg hover:bg-[#F3F3F1]"><PanelRight size={17} /></button><div className="relative"><button type="button" onClick={() => setMoreOpen((value) => !value)} title="More actions" className="grid size-9 place-items-center rounded-lg hover:bg-[#F3F3F1]"><MoreHorizontal size={18} /></button>{moreOpen && <div className="absolute right-0 top-10 z-50 w-48 rounded-xl border border-line bg-white p-1 shadow-lg"><button type="button" onClick={() => { setPanelOpen(focusMode); setFocusMode(!focusMode); setMoreOpen(false); }} className="block w-full rounded-lg px-3 py-2 text-left text-sm hover:bg-[#F5F5F3]">{focusMode ? "Exit focus mode" : "Focus mode"}</button><button type="button" onClick={() => { downloadHtml(); setMoreOpen(false); }} className="block w-full rounded-lg px-3 py-2 text-left text-sm hover:bg-[#F5F5F3]">Download as HTML</button>{postId && deletedAt ? <button type="button" onClick={() => { void restorePost(); setMoreOpen(false); }} className="block w-full rounded-lg px-3 py-2 text-left text-sm">Restore article</button> : postId && <button type="button" onClick={() => { void deletePost(); setMoreOpen(false); }} className="block w-full rounded-lg px-3 py-2 text-left text-sm text-red-700 hover:bg-red-50">Move to Deleted</button>}{postId && form.status === "published" && <button type="button" onClick={() => { void save("unpublished"); setMoreOpen(false); }} className="block w-full rounded-lg px-3 py-2 text-left text-sm text-[#8A5A16] hover:bg-[#FCF2E5]">Unpublish</button>}</div>}</div>{form.status !== "published" && <button type="button" disabled={busy || !!deletedAt} onClick={() => void save("draft")} className="ml-1 rounded-full border border-line px-3 py-2 text-xs font-medium disabled:opacity-50 sm:px-4 sm:text-sm">Save draft</button>}<button type="button" disabled={busy || !!deletedAt || !form.title.trim() || !wordCount} onClick={() => void save("published")} className="btn-dark px-3 py-2 text-xs font-medium text-white disabled:opacity-50 sm:px-4 sm:text-sm">{busy ? "Saving…" : form.status === "published" ? "Update" : scheduledAt ? "Publish now" : "Publish"}</button></div>
    </header>
    {(error || (!mediaOpen && mediaError)) && <p role="alert" className="mx-auto mt-4 max-w-6xl rounded-lg bg-red-50 px-4 py-3 text-sm text-red-700">{error || mediaError}</p>}
    {recoverySnapshot && <div role="status" className="mx-auto mt-4 flex max-w-6xl flex-wrap items-center justify-between gap-3 rounded-xl bg-[#FFF7E9] px-4 py-3 text-sm"><div><strong className="block text-[#4F3C1B]">Unsaved work found on this device</strong><span className="text-xs text-[#79643F]">Backed up {new Date(recoverySnapshot.savedAt).toLocaleString()}. This copy was not sent to the server.</span></div><div className="flex gap-2"><button type="button" onClick={restoreRecovery} className="btn-dark px-3 py-2 text-xs text-white">Restore</button><button type="button" onClick={discardRecovery} className="rounded-full border border-[#E8DCC6] px-3 py-2 text-xs">Discard</button></div></div>}
    <div className={`mx-auto flex max-w-[1440px] ${panelOpen ? "" : "max-w-[900px]"}`}>
      <section className="min-w-0 flex-1 px-4 pb-24 pt-7 sm:px-8 sm:pt-10 lg:px-12"><div className="mx-auto max-w-[780px] rounded-2xl bg-white px-5 py-6 shadow-[0_1px_3px_rgba(0,0,0,.04)] sm:px-12 sm:py-10">
        <div className="mb-8">{form.cover_image ? <div className="group relative"><img src={mediaPreview(form.cover_image)} alt={form.cover_image_alt || "Article cover"} className="max-h-[380px] w-full rounded-xl bg-[#F2F2F0] object-cover" /><button type="button" onClick={() => update("cover_image", "")} className="absolute right-3 top-3 rounded-full bg-white/90 px-3 py-1.5 text-xs">Remove cover</button></div> : <button type="button" onClick={() => void openMedia("cover")} className="flex min-h-32 w-full flex-col items-center justify-center gap-2 rounded-xl border border-dashed border-[#D7D7D2] bg-[#FAFAF9] text-sm text-ink-soft hover:bg-[#F5F5F3]"><span className="grid size-9 place-items-center rounded-full bg-white"><ImagePlus size={15} /></span>Add cover from media library</button>}</div>
        <input aria-label="Article title" maxLength={240} value={form.title} onChange={(event) => { const title = event.target.value; update("title", title); if (!form.slug || form.slug === slugify(form.title)) update("slug", slugify(title)); }} placeholder="Title" className="w-full border-0 bg-transparent p-0 text-[clamp(34px,5vw,48px)] font-semibold leading-[1.1] tracking-[-.04em] outline-none placeholder:text-[#B7B7B2]" />
        <div className="mt-3 flex flex-wrap items-center text-xs text-ink-mute"><span>/blog/</span><input aria-label="URL slug" maxLength={220} value={form.slug} onChange={(event) => update("slug", event.target.value.toLowerCase().replace(/[^a-z0-9-]+/g, "-"))} placeholder="your-article-link" className="min-w-28 flex-1 border-0 bg-transparent p-0 text-xs text-ink-soft outline-none" /></div>
        <textarea aria-label="Article summary" value={form.excerpt} onChange={(event) => update("excerpt", event.target.value)} rows={2} maxLength={1200} placeholder="Add a short summary…" className="mt-7 w-full resize-y border-0 bg-transparent p-0 text-lg leading-7 text-[#666660] outline-none placeholder:text-[#B7B7B2]" />
        <div className="sticky top-[68px] z-10 mt-7 flex flex-wrap items-center gap-1 border-y border-line bg-white py-2">{toolbar.map(({ label, icon: Icon, command, value }) => <button key={label} type="button" title={label} onMouseDown={(event) => event.preventDefault()} onClick={() => runCommand(command, value)} className="grid size-8 place-items-center rounded-md text-ink-soft hover:bg-[#F2F2F0]"><Icon size={16} /></button>)}<span className="mx-1 h-5 w-px bg-line" /><button type="button" title="Insert link" onMouseDown={(event) => event.preventDefault()} onClick={addLink} className="grid size-8 place-items-center rounded-md text-ink-soft hover:bg-[#F2F2F0]"><Link2 size={16} /></button><button type="button" title="Insert image" onMouseDown={(event) => event.preventDefault()} onClick={() => openMedia("content")} className="grid size-8 place-items-center rounded-md text-ink-soft hover:bg-[#F2F2F0]"><ImagePlus size={16} /></button><button type="button" title="Code block" onMouseDown={(event) => event.preventDefault()} onClick={() => runCommand("formatBlock", "pre")} className="grid size-8 place-items-center rounded-md text-ink-soft hover:bg-[#F2F2F0]"><Code2 size={16} /></button></div>
        <div className="mt-2 flex flex-wrap items-center gap-2 text-xs">
          <label>Heading <select aria-label="Heading level" className="rounded border border-line p-1" value="" onChange={(event) => runCommand("formatBlock", event.target.value)}>
            <option value="" disabled>Select</option><option value="p">Paragraph</option>{[1, 2, 3, 4, 5, 6].map((level) => <option key={level} value={`h${level}`}>H{level}</option>)}
          </select></label>
          <label>Align <select aria-label="Text alignment" className="rounded border border-line p-1" value="" onChange={(event) => runCommand(event.target.value)}>
            <option value="" disabled>Select</option><option value="justifyLeft">Left</option><option value="justifyCenter">Center</option><option value="justifyRight">Right</option><option value="justifyFull">Justified</option>
          </select></label>
          {[["Strikethrough", "strikeThrough"], ["Divider", "insertHorizontalRule"]].map(([label, command]) => <button key={command} type="button" className="min-h-8 underline" onMouseDown={(event) => event.preventDefault()} onClick={() => runCommand(command)}>{label}</button>)}
          <button type="button" className="min-h-8 underline" disabled={htmlMode || !!deletedAt} onMouseDown={(event) => event.preventDefault()} onClick={addTable}>Insert table</button>
          {(["row", "column", "remove"] as const).map((action) =>
            <button type="button" key={action} className="min-h-8 underline" disabled={htmlMode || !!deletedAt}
              onMouseDown={(event) => event.preventDefault()} onClick={() => editTable(action)}>
              {action === "remove" ? "Remove table" : action === "row" ? "Add table row" : "Add table column"}
            </button>)}
          <button type="button" className="min-h-8 underline" disabled={htmlMode || !!deletedAt} onMouseDown={(event) => event.preventDefault()} onClick={imageFromUrl}>Image URL</button>
          <button type="button" className="min-h-8 underline" aria-pressed={htmlMode} onClick={() => { if (htmlMode) update("content", safePreview(form.content)); setHtmlMode(!htmlMode); }}>{htmlMode ? "Visual editor" : "Edit HTML"}</button>
        </div>
        {htmlMode ? <textarea aria-label="Article HTML" className="mt-5 min-h-[48vh] w-full rounded-lg border border-line p-3 font-mono text-sm" value={form.content} onChange={(event) => update("content", event.target.value)} />
          : <div ref={editor} contentEditable={!deletedAt} suppressContentEditableWarning role="textbox" aria-label="Article body" aria-multiline="true" data-placeholder="Start writing your article?"
            onBlur={() => {
              const selection = window.getSelection();
              if (selection?.rangeCount && editor.current?.contains(selection.anchorNode)) {
                commandRange.current = selection.getRangeAt(0).cloneRange();
              }
            }}
            onInput={(event) => update("content", event.currentTarget.innerHTML)}
            onPaste={(event) => {
              event.preventDefault();
              const html = event.clipboardData.getData("text/html");
              const plain = event.clipboardData.getData("text/plain");
              const image = [...event.clipboardData.files].find((file) => file.type.startsWith("image/"));
              if (image && !plain.trim() && !mediaLoading) {
                const selection = window.getSelection();
                savedRange.current = selection?.rangeCount ? selection.getRangeAt(0).cloneRange() : null;
                void uploadMedia(image, true);
              } else if (html) runCommand("insertHTML", safePreview(html));
              else runCommand("insertText", plain);
            }}
            onDrop={(event) => event.preventDefault()}
            onDoubleClick={(event) => { if (!deletedAt && event.target instanceof HTMLImageElement) editImage(event.target); }}
            className="blog-rich-editor mt-5 min-h-[48vh] text-[16px] leading-[1.8] outline-none" />}

      </div><footer className="mx-auto flex max-w-[780px] items-center gap-2 px-1 py-3 text-xs text-ink-mute"><AlignLeft size={13} />{wordCount.toLocaleString()} words <span>·</span>{readTime} min read<span className="ml-auto">{dirty ? "Unsaved" : "Saved"}</span></footer></section>
      {panelOpen && <aside className="fixed inset-y-16 right-0 z-20 w-[min(360px,92vw)] overflow-y-auto border-l border-line bg-white xl:static xl:inset-auto xl:w-[340px] xl:flex-none"><div className="sticky top-0 z-10 flex items-center border-b border-line bg-white px-2 py-2"><div className="grid flex-1 grid-cols-3 rounded-lg bg-[#F3F3F1] p-1">{(["document", "seo", "enrich"] as const).map((tab) => <button type="button" key={tab} onClick={() => setPanel(tab)} className={`rounded-md px-2 py-2 text-xs capitalize ${panel === tab ? "bg-white font-medium shadow-sm" : "text-ink-soft"}`}>{tab}</button>)}</div><button type="button" aria-label="Close settings" onClick={() => setPanelOpen(false)} className="ml-2 grid size-8 place-items-center rounded-lg hover:bg-[#F3F3F1] xl:hidden"><X size={16} /></button></div>
        {panel === "document" && <div className="space-y-5 p-4">
          <section className="space-y-3">
            <h2 className="text-sm font-medium">Document</h2>
            <label className="grid gap-1 text-xs">Author<select className={input} value={form.author_name} onChange={(event) => update("author_name", event.target.value)}>
              <option value="">{BRAND_NAME}</option>{form.author_name && !terms.some((term) => term.kind === "author" && term.name === form.author_name) && <option>{form.author_name}</option>}
              {terms.filter((term) => term.kind === "author").map((term) => <option key={term.id}>{term.name}</option>)}
            </select></label>
            <label className="grid gap-1 text-xs">Category<select className={input} value={form.category || ""} onChange={(event) => update("category", event.target.value)}>
              <option value="">Choose a category</option>{form.category && !terms.some((term) => term.kind === "category" && term.name === form.category) && <option>{form.category}</option>}
              {terms.filter((term) => term.kind === "category").map((term) => <option key={term.id}>{term.name}</option>)}
            </select></label>
            <label className="grid gap-1 text-xs">Add tag<select className={input} value="" onChange={(event) => update("tags", [...form.tags, event.target.value].slice(0, 30))}>
              <option value="" disabled>Choose a tag</option>{terms.filter((term) => term.kind === "tag" && !form.tags.includes(term.name)).map((term) => <option key={term.id}>{term.name}</option>)}
            </select></label>
            <div className="flex flex-wrap gap-2">{form.tags.map((tag) => <button key={tag} type="button" aria-label={`Remove tag ${tag}`} className="rounded-full border border-line px-2 py-1 text-xs" onClick={() => update("tags", form.tags.filter((item) => item !== tag))}>{tag} ?</button>)}</div>
            <Link href="/admin/blog/categories" className="text-xs underline">Manage categories</Link>{" ? "}<Link href="/admin/blog/tags" className="text-xs underline">Tags</Link>{" ? "}<Link href="/admin/blog/authors" className="text-xs underline">Authors</Link>
            <label className="block text-xs"><input type="checkbox" checked={form.featured} onChange={(event) => update("featured", event.target.checked)} /> Feature this article</label>
            <label className="grid gap-1 text-xs">Publication date<input type="datetime-local" value={dateInput(form.published_at)} className={input} onChange={(event) => update("published_at", event.target.value ? new Date(event.target.value).toISOString() : null)} /></label>
            {lastUpdated && <p className="text-xs text-ink-soft">Last updated {blogDate(lastUpdated)}</p>}
            <label className="grid gap-1 text-xs">Find related articles<input value={relatedQuery} className={input} onChange={(event) => setRelatedQuery(event.target.value)} /></label>
            <label className="grid gap-1 text-xs">Add related article<select className={input} value="" onChange={(event) => update("related_ids", [...form.related_ids, event.target.value].slice(0, 12))}>
              <option value="" disabled>Choose an article</option>{related.filter(({ id }) => !form.related_ids.includes(id)).map(({ id, title }) => <option key={id} value={id}>{title}</option>)}
            </select></label>
            {form.related_ids.map((id) => <div key={id} className="flex items-center justify-between gap-2 text-xs"><Link href={`/admin/blog/${id}`} className="min-w-0 truncate underline">{related.find((item) => item.id === id)?.title || "Selected article"}</Link><button type="button" className="underline" onClick={() => update("related_ids", form.related_ids.filter((item) => item !== id))}>Remove</button></div>)}
          </section>
          {postId && <section className="space-y-2 border-t border-line pt-4">
            <h2 className="text-sm font-medium">Editorial review</h2>
            <p className="text-xs capitalize">{review.replaceAll("_", " ")}</p>
            <label className="grid gap-1 text-xs">Review notes<textarea className={input} maxLength={3000} rows={3} value={reviewNote} onChange={(event) => setReviewNote(event.target.value)} /></label>
            <div className="flex flex-wrap gap-2 text-xs">{[["in_review", "Request review"], ["changes_requested", "Request changes"], ["approved", "Approve"]].map(([status, label]) => <button key={status} type="button" className="underline" disabled={busy || !!deletedAt || dirty} onClick={() => void setReviewStatus(status)}>{label}</button>)}</div>
          </section>}

          <section className="space-y-3 border-t border-line pt-4"><p className="text-sm font-medium">Cover image details</p><label className="grid gap-1.5 text-xs text-ink-soft">Alt text<input value={form.cover_image_alt} onChange={(event) => update("cover_image_alt", event.target.value)} placeholder="Describe what the image shows" className="rounded-lg border border-line px-3 py-2.5 text-sm" /></label><label className="grid gap-1.5 text-xs text-ink-soft">Image title<input value={form.cover_image_title || ""} onChange={(event) => update("cover_image_title", event.target.value)} className="rounded-lg border border-line px-3 py-2.5 text-sm" /></label><label className="grid gap-1.5 text-xs text-ink-soft">Caption<input value={form.cover_image_caption || ""} onChange={(event) => update("cover_image_caption", event.target.value)} className="rounded-lg border border-line px-3 py-2.5 text-sm" /></label><label className="grid gap-1.5 text-xs text-ink-soft">Description<textarea rows={2} value={form.cover_image_description || ""} onChange={(event) => update("cover_image_description", event.target.value)} className="rounded-lg border border-line px-3 py-2.5 text-sm" /></label></section>
          <section className="space-y-3 border-t border-line pt-4"><p className="text-sm font-medium">Publishing</p>{scheduledAt && <p className="rounded-lg bg-[#EEF1FB] px-3 py-2 text-xs text-[#465A9B]">Scheduled for {new Date(scheduledAt).toLocaleString()}</p>}<label className="grid gap-1.5 text-xs text-ink-soft">Schedule publication<input type="datetime-local" value={scheduleInput} onChange={(event) => setScheduleInput(event.target.value)} disabled={busy || form.status === "published" || !!deletedAt} className="rounded-lg border border-line px-3 py-2.5 text-sm" /></label><div className="flex flex-wrap gap-2"><button type="button" disabled={!postId || dirty || busy || !scheduleInput || form.status === "published" || !!deletedAt} onClick={() => void schedulePost()} className="btn-dark px-3 py-2 text-xs text-white disabled:opacity-40">{scheduledAt ? "Update schedule" : "Schedule"}</button>{scheduledAt && <button type="button" disabled={busy} onClick={() => void unschedulePost()} className="rounded-full border border-line px-3 py-2 text-xs">Unschedule</button>}{deletedAt && <button type="button" disabled={busy} onClick={() => void restorePost()} className="rounded-full border border-line px-3 py-2 text-xs">Restore article</button>}</div>{dirty && postId && <p className="text-[11px] text-ink-mute">Save your changes before scheduling.</p>}</section>
          {postId && revisions.length > 0 && <section className="space-y-2 border-t border-line pt-4"><p className="text-sm font-medium">Version history</p><label className="grid gap-1 text-xs">Compare from<select value={compareId} className={input} onChange={(event) => setCompareId(event.target.value)}><option value="">Choose a version</option>{revisions.map((revision) => <option key={revision.id} value={revision.id}>{new Date(revision.created_at).toLocaleString()}</option>)}</select></label>{revisions.slice(0, 8).map((revision) => <div key={revision.id} className="flex items-center justify-between gap-2 rounded-lg bg-[#F7F7F5] px-3 py-2"><div className="min-w-0"><p className="truncate text-xs font-medium">{revision.title || "Untitled version"}</p><p className="text-[10px] text-ink-mute">{new Date(revision.created_at).toLocaleString()} · {revision.author_name}</p></div><button type="button" disabled={busy} onClick={() => void restoreRevision(revision)} className="shrink-0 text-[11px] underline">Restore</button>{compareId && compareId !== revision.id && <button type="button" className="text-xs underline" onClick={() => void compareVersion(revision.id)}>Compare</button>}</div>)}</section>}
          <div className="rounded-xl bg-[#F7F7F5] p-3 text-xs leading-5 text-ink-soft"><p className="font-medium text-[#111]">Current state</p><p className="mt-1">{deletedAt ? "This article is in Deleted and hidden from readers." : scheduledAt ? "This article will publish automatically at its scheduled time." : form.status === "published" ? "This article is live on your blog." : "Save as a draft until it is ready to publish."}</p></div>
        </div>}
        {panel === "seo" && <div className="space-y-4 p-4"><p className="text-sm font-medium">Search and sharing</p><label className="grid gap-1.5 text-xs text-ink-soft">SEO title<input maxLength={240} value={form.seo_title || ""} onChange={(event) => update("seo_title", event.target.value)} placeholder={form.title || "Falls back to article title"} className="rounded-lg border border-line px-3 py-2.5 text-sm" /><span className="text-right text-[11px] text-ink-mute">{(form.seo_title || "").length}/60</span></label><label className="grid gap-1.5 text-xs text-ink-soft">Meta description<textarea rows={3} maxLength={320} value={form.seo_description || ""} onChange={(event) => update("seo_description", event.target.value)} placeholder={form.excerpt || "Add a search description"} className="resize-y rounded-lg border border-line px-3 py-2.5 text-sm" /><span className="text-right text-[11px] text-ink-mute">{(form.seo_description || "").length}/160</span></label><div className="rounded-xl bg-[#F7F7F5] p-3"><p className="text-xs font-medium">Search preview</p><p className="mt-2 text-[11px] text-[#49765C]">{BRAND_NAME} › blog › {form.slug || "your-article-link"}</p><p className="mt-1 line-clamp-2 text-base text-[#315D9C]">{form.seo_title || form.title || "Article title"}</p><p className="mt-1 line-clamp-3 text-xs leading-5 text-ink-soft">{form.seo_description || form.excerpt || "Your article summary appears here."}</p></div><div className="overflow-hidden rounded-xl border border-line"><div className="grid aspect-[1.9] place-items-center bg-[#F5F5F3]">{(form.og_image || form.cover_image) ? <img src={mediaPreview(form.og_image || form.cover_image || "")} alt="Social preview" className="size-full object-cover" /> : <span className="text-xs text-ink-mute">Cover image preview</span>}</div><div className="p-3"><p className="text-[11px] uppercase text-ink-mute">{BRAND_NAME}</p><p className="mt-1 text-sm font-medium">{form.og_title || form.seo_title || form.title || "Article title"}</p><p className="mt-1 line-clamp-2 text-xs text-ink-soft">{form.og_description || form.seo_description || form.excerpt || "Article summary"}</p></div></div></div>}
        {panel === "seo" && <div className="space-y-4 border-t border-line p-4 pt-5"><p className="text-sm font-medium">Search controls</p>
        <label className="block text-xs"><input type="checkbox" checked={form.robots_follow} onChange={(event) => update("robots_follow", event.target.checked)} /> Allow search engines to follow links</label>
        {((form.seo_title || form.title).length > 60 || (form.seo_description || form.excerpt).length > 160) && <p className="text-xs text-ink-soft">Search engines may shorten your title or description.</p>}
        {form.cover_image && !form.cover_image_alt && <p className="text-xs text-ink-soft">Add descriptive alt text for the cover image.</p>}
        {form.focus_keyword && !form.title.toLowerCase().includes(form.focus_keyword.toLowerCase()) && <p className="text-xs text-ink-soft">Consider using the focus keyword in the title where it reads naturally.</p>}
        <button type="button" className="text-xs underline" onClick={() => openMedia("social")}>Choose social image</button><label className="grid gap-1.5 text-xs text-ink-soft">Focus keyword<input maxLength={120} value={form.focus_keyword || ""} onChange={(event) => update("focus_keyword", event.target.value)} className="rounded-lg border border-line px-3 py-2.5 text-sm" /></label><label className="grid gap-1.5 text-xs text-ink-soft">Related keywords<span className="text-[11px] text-ink-mute">Comma separated</span><input value={form.secondary_keywords.join(", ")} onChange={(event) => update("secondary_keywords", event.target.value.split(",").map((item) => item.trimStart()).slice(0, 20))} className="rounded-lg border border-line px-3 py-2.5 text-sm" /></label><label className="grid gap-1.5 text-xs text-ink-soft">Canonical URL<input value={form.canonical_url || ""} onChange={(event) => update("canonical_url", event.target.value)} placeholder="https://…" className="rounded-lg border border-line px-3 py-2.5 text-sm" /></label><label className="flex items-center justify-between gap-3 rounded-lg bg-[#F7F7F5] p-3 text-xs"><span><strong className="block text-[#111]">Show in search results</strong><span className="text-ink-mute">Allow indexing for this article.</span></span><input type="checkbox" checked={form.robots_index} onChange={(event) => update("robots_index", event.target.checked)} className="size-4 accent-[#171715]" /></label><label className="flex items-center justify-between gap-3 rounded-lg bg-[#F7F7F5] p-3 text-xs"><span><strong className="block text-[#111]">Breadcrumbs</strong><span className="text-ink-mute">Include article navigation trail.</span></span><input type="checkbox" checked={form.breadcrumb_enabled} onChange={(event) => update("breadcrumb_enabled", event.target.checked)} className="size-4 accent-[#171715]" /></label><details className="rounded-lg border border-line p-3"><summary className="cursor-pointer text-xs font-medium">Social and advanced metadata</summary><div className="mt-3 space-y-3"><label className="grid gap-1 text-xs text-ink-soft">Share title<input value={form.og_title || ""} onChange={(event) => update("og_title", event.target.value)} className="rounded-lg border border-line px-3 py-2 text-sm" /></label><label className="grid gap-1 text-xs text-ink-soft">Share description<textarea rows={2} value={form.og_description || ""} onChange={(event) => update("og_description", event.target.value)} className="rounded-lg border border-line px-3 py-2 text-sm" /></label><label className="grid gap-1 text-xs text-ink-soft">Share image URL<input value={form.og_image || ""} onChange={(event) => update("og_image", event.target.value)} className="rounded-lg border border-line px-3 py-2 text-sm" /></label><label className="grid gap-1 text-xs text-ink-soft">Social card<select value={form.twitter_card || "summary_large_image"} onChange={(event) => update("twitter_card", event.target.value)} className="rounded-lg border border-line px-3 py-2 text-sm"><option value="summary_large_image">Large image</option><option value="summary">Summary</option></select></label></div></details></div>}
        {panel === "enrich" && analysisContent && <ContentAnalysis article={form} content={analysisContent} />}
        {panel === "enrich" && <div className="space-y-4 border-t border-line p-4 pt-5"><p className="text-sm font-medium">Article enrichments</p><label className="grid gap-1.5 text-xs text-ink-soft">AI summary<textarea rows={3} value={form.ai_summary || ""} onChange={(event) => update("ai_summary", event.target.value)} placeholder="Short summary for assistants and search previews" className="rounded-lg border border-line px-3 py-2.5 text-sm" /></label><label className="grid gap-1.5 text-xs text-ink-soft">Key takeaways<span className="text-[11px] text-ink-mute">One takeaway per line</span><textarea rows={4} value={form.key_takeaways.join("\n")} onChange={(event) => update("key_takeaways", event.target.value.split("\n").slice(0, 20))} className="rounded-lg border border-line px-3 py-2.5 text-sm" /></label><section className="space-y-2"><div className="flex items-center justify-between"><p className="text-xs font-medium">Frequently asked questions</p><button type="button" onClick={() => update("faq", [...form.faq, { question: "", answer: "" }])} className="text-xs underline">Add FAQ</button></div>{form.faq.map((item, index) => <div key={index} className="space-y-2 rounded-lg bg-[#F7F7F5] p-3"><input aria-label={`Question ${index + 1}`} value={item.question} onChange={(event) => update("faq", form.faq.map((faq, row) => row === index ? { ...faq, question: event.target.value } : faq))} placeholder="Question" className="w-full rounded-md border border-line px-2.5 py-2 text-xs" /><textarea aria-label={`Answer ${index + 1}`} value={item.answer} onChange={(event) => update("faq", form.faq.map((faq, row) => row === index ? { ...faq, answer: event.target.value } : faq))} placeholder="Answer" rows={2} className="w-full rounded-md border border-line px-2.5 py-2 text-xs" /><button type="button" onClick={() => update("faq", form.faq.filter((_, row) => row !== index))} className="text-[11px] text-red-700 underline">Remove</button></div>)}</section></div>}
        {panel === "enrich" && <section className="grid gap-3 border-t border-line p-4">
          <h2 className="text-sm font-medium">Editorial metadata</h2>
          <label className="grid gap-1 text-xs">Article type<select className={input} value={form.editorial.content_type} onChange={(event) => update("editorial", { ...form.editorial, content_type: event.target.value as Editorial["content_type"] })}><option value="journal">Journal</option><option value="news">News</option></select></label>
          {([["expert_quote", "Expert quote"], ["expert_name", "Expert name"], ["expert_role", "Expert role"], ["expert_organization", "Expert organization"], ["ai_context", "AI context"], ["entity_seo", "Entity SEO"]] as const).map(([key, label]) => <label key={key} className="grid gap-1 text-xs">{label}<textarea rows={2} className={input} value={form.editorial[key]} onChange={(event) => update("editorial", { ...form.editorial, [key]: event.target.value })} /></label>)}
          <label className="grid gap-1 text-xs">Custom metadata (name=value, one per line)<textarea className={input} rows={3}
            value={form.editorial.custom_meta.join("\n")} onChange={(event) => update("editorial", { ...form.editorial, custom_meta: event.target.value.split("\n") })} /></label>
          <button type="button" className="justify-self-start text-xs underline" onClick={() => update("callouts", [...form.callouts, { title: "", text: "" }])}>Add callout</button>
          {form.callouts.map((callout, index) => <div key={index} className="grid gap-2 rounded border border-line p-2">
            <label className="grid gap-1 text-xs">Callout title<input className={input} value={callout.title || ""} onChange={(event) => update("callouts", form.callouts.map((item, row) => row === index ? { ...item, title: event.target.value } : item))} /></label>
            <label className="grid gap-1 text-xs">Callout text<textarea className={input} value={callout.text || ""} onChange={(event) => update("callouts", form.callouts.map((item, row) => row === index ? { ...item, text: event.target.value } : item))} /></label>
            <button type="button" className="justify-self-start text-xs underline" onClick={() => update("callouts", form.callouts.filter((_, row) => row !== index))}>Remove callout</button>
          </div>)}
          <details className="space-y-3 rounded border border-line p-3">
            <summary className="cursor-pointer text-sm font-medium">Translations</summary>
            <label className="grid gap-1 text-xs">Language<select className={input} value={language} onChange={(event) => setLanguage(event.target.value as BlogLanguage)}>
              {Object.entries(BLOG_LANGUAGES).map(([code, name]) => <option key={code} value={code}>{name}</option>)}
            </select></label>
            {Object.entries({ title: "Title", excerpt: "Excerpt", content: "Article HTML", seo_title: "SEO title",
              seo_description: "Meta description", og_title: "Social title", og_description: "Social description",
              cover_image_alt: "Cover alt text", cover_image_caption: "Cover caption" }).map(([field, label]) => {
              const key = field as keyof BlogTranslation;
              const translations = form.editorial.translations || {};
              return <label key={key} className="grid gap-1 text-xs">{label}<textarea rows={key === "content" ? 6 : 2} className={input}
                dir={language === "ar" ? "rtl" : undefined} value={translations[language]?.[key] || ""}
                onChange={(event) => update("editorial", { ...form.editorial, translations: {
                  ...translations, [language]: { ...translations[language], [key]: event.target.value },
                } })} /></label>;
            })}
          </details>
        </section>}
      </aside>}
    </div>
    {changes && <div className="fixed inset-0 z-50 grid place-items-center bg-black/40 p-4" role="dialog" aria-modal="true" aria-label="Revision comparison"><div className="max-h-[85dvh] w-full max-w-3xl overflow-auto rounded-xl bg-white p-5">
      <button type="button" className="float-right underline" onClick={() => setChanges(null)}>Close</button><h2 className="text-lg font-medium">Revision changes</h2>
      {Object.keys(changes).length === 0 && <p className="my-3 text-sm">These versions match.</p>}
      {Object.entries(changes).map(([key, change]) => <div key={key} className="mt-4 border-t border-line pt-3"><h3 className="text-sm font-medium">{key.replaceAll("_", " ")}</h3><div className="grid gap-2 sm:grid-cols-2"><pre className="whitespace-pre-wrap break-all text-xs">{JSON.stringify(change.before, null, 2)}</pre><pre className="whitespace-pre-wrap break-all text-xs">{JSON.stringify(change.after, null, 2)}</pre></div></div>)}
    </div></div>}
    {preview && <dialog ref={openDialog} onClose={() => setPreview(false)} aria-label="Article preview" className="m-auto max-h-[92dvh] w-[calc(100%-2rem)] max-w-3xl overflow-y-auto rounded-2xl bg-white backdrop:bg-black/50"><header className="sticky top-0 flex items-center justify-between border-b border-line bg-white px-5 py-3"><p className="text-sm font-medium">Article preview</p><button type="button" aria-label="Close preview" onClick={() => setPreview(false)} className="grid size-8 place-items-center rounded-lg hover:bg-[#F3F3F1]"><X size={17} /></button></header><article className="mx-auto max-w-2xl px-5 py-8"><p className="text-xs text-ink-mute">{form.category || "Journal"}</p><h1 className="mt-3 text-4xl font-semibold tracking-tight">{form.title || "Untitled article"}</h1>{form.excerpt && <p className="mt-4 text-lg text-ink-soft">{form.excerpt}</p>}{form.cover_image && <img src={mediaPreview(form.cover_image)} alt={form.cover_image_alt || ""} className="mt-7 max-h-80 w-full rounded-xl object-cover" />}<div className="blog-rich-content mt-7" dangerouslySetInnerHTML={{ __html: safePreview(form.content) }} /></article></dialog>}
    {mediaOpen && <dialog ref={(element) => { mediaDialog.current = element; openDialog(element); }} onClose={() => setMediaOpen(false)} aria-label="Media library" className="m-auto w-[calc(100%-2rem)] max-w-4xl overflow-hidden rounded-2xl bg-white backdrop:bg-black/50"><div className="flex max-h-[90dvh] flex-col"><header className="flex items-center justify-between border-b border-line px-5 py-4"><div><p className="text-sm font-medium">Media library</p><p className="mt-1 text-xs text-ink-mute">Choose an image for {mediaTarget === "cover" ? "the cover" : "your article"} or upload a new one.</p></div><button type="button" aria-label="Close media library" onClick={() => setMediaOpen(false)} className="grid size-8 place-items-center rounded-lg hover:bg-[#F3F3F1]"><X size={17} /></button></header><div className="flex flex-wrap items-center justify-between gap-3 border-b border-line px-5 py-3"><label className="inline-flex cursor-pointer items-center gap-2 btn-dark px-4 py-2.5 text-xs font-medium text-white"><ImagePlus size={14} /> Upload image<input type="file" accept="image/jpeg,image/png,image/webp" disabled={mediaLoading} className="sr-only" onChange={(event) => { const file = event.target.files?.[0]; if (file) void uploadMedia(file); event.currentTarget.value = ""; }} /></label><p className="text-xs text-ink-mute">JPEG, PNG or WebP · up to 20 MB</p></div><form className="flex flex-wrap items-center gap-2 px-5 py-2 text-xs" onSubmit={(event) => { event.preventDefault(); void loadMedia(1, mediaSearch); }}>
      <input aria-label="Find media" className={input} type="search" value={mediaSearch} onChange={(event) => setMediaSearch(event.target.value)} />
      <button className="underline">Search</button>
      {mediaPage > 1 && <button type="button" className="underline" onClick={() => void loadMedia(mediaPage - 1, mediaSearch)}>Previous</button>}
      {mediaMore && <button type="button" className="underline" onClick={() => void loadMedia(mediaPage + 1, mediaSearch)}>Next</button>}
    </form>{mediaError && <p role="alert" className="mx-5 mt-3 rounded-lg bg-red-50 px-3 py-2 text-xs text-red-700">{mediaError}</p>}<div className="min-h-0 flex-1 overflow-y-auto p-4 sm:p-5">{mediaLoading && mediaItems.length === 0 ? <p className="py-10 text-center text-sm text-ink-mute">Loading media…</p> : mediaItems.length === 0 ? <div className="py-12 text-center"><ImagePlus className="mx-auto text-ink-mute" size={24} /><p className="mt-3 text-sm font-medium">Your media library is empty</p><p className="mt-1 text-xs text-ink-soft">Upload a reference image to use it in this article.</p></div> : <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4">{mediaItems.map((asset) => <button key={asset.id} type="button" disabled={mediaLoading} onClick={() => chooseMedia(asset)} className="overflow-hidden rounded-xl border border-line text-left hover:border-[#888880]"><span className="relative block aspect-[4/3] bg-[#F2F2F0]"><img src={asset.preview_url} loading="lazy" alt={asset.file_name} className="size-full object-cover" /></span><span className="block truncate px-3 py-2 text-xs">{asset.file_name}</span></button>)}</div>}</div></div></dialog>}
  </main>;
}
