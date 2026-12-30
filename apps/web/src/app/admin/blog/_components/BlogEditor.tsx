"use client";

import Link from "next/link";
import { useEffect, useMemo, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { AlignLeft, ArrowLeft, Bold, Code2, Eye, Heading2, ImagePlus, Italic, Link2, List, ListOrdered, MoreHorizontal, PanelRight, Quote, Redo2, Underline, Undo2, X } from "lucide-react";
import { adminFetch } from "@/lib/admin-client";

type Status = "draft" | "published" | "unpublished";
type Post = { id: string; title: string; slug: string; excerpt: string; content: string; cover_image: string | null; cover_image_alt: string; cover_image_title: string | null; cover_image_caption: string | null; cover_image_description: string | null; author_name: string; category: string | null; tags: string[]; seo_title: string | null; seo_description: string | null; ai_summary: string | null; key_takeaways: string[]; faq: { question: string; answer: string }[]; callouts: Record<string, string>[]; focus_keyword: string | null; secondary_keywords: string[]; canonical_url: string | null; robots_index: boolean; og_title: string | null; og_description: string | null; og_image: string | null; twitter_card: string | null; breadcrumb_enabled: boolean; status: Status; published_at: string | null; scheduled_at: string | null; deleted_at: string | null; updated_at: string };
type Form = Omit<Post, "id" | "published_at" | "scheduled_at" | "deleted_at" | "updated_at">;
type Revision = { id: string; title: string; author_name: string; created_at: string };
type MediaItem = { id: string; file_name: string; content_type: string; size_bytes: number; created_at: string; url: string };
const blank: Form = { title: "", slug: "", excerpt: "", content: "", cover_image: "", cover_image_alt: "", cover_image_title: "", cover_image_caption: "", cover_image_description: "", author_name: "ShowPic", category: "", tags: [], seo_title: "", seo_description: "", ai_summary: "", key_takeaways: [], faq: [], callouts: [], focus_keyword: "", secondary_keywords: [], canonical_url: "", robots_index: true, og_title: "", og_description: "", og_image: "", twitter_card: "summary_large_image", breadcrumb_enabled: true, status: "draft" };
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
    title: post.title, slug: post.slug, excerpt: post.excerpt, content: post.content,
    cover_image: post.cover_image || "", cover_image_alt: post.cover_image_alt || "",
    cover_image_title: post.cover_image_title || "", cover_image_caption: post.cover_image_caption || "",
    cover_image_description: post.cover_image_description || "", author_name: post.author_name || "ShowPic",
    category: post.category || "", tags: post.tags || [], seo_title: post.seo_title || "",
    seo_description: post.seo_description || "", ai_summary: post.ai_summary || "",
    key_takeaways: post.key_takeaways || [], faq: post.faq || [], callouts: post.callouts || [],
    focus_keyword: post.focus_keyword || "", secondary_keywords: post.secondary_keywords || [],
    canonical_url: post.canonical_url || "", robots_index: post.robots_index ?? true,
    og_title: post.og_title || "", og_description: post.og_description || "", og_image: post.og_image || "",
    twitter_card: post.twitter_card || "summary_large_image", breadcrumb_enabled: post.breadcrumb_enabled ?? true,
    status: post.status,
  };
}
function safePreview(html: string) {
  if (typeof DOMParser === "undefined") return "";
  const doc = new DOMParser().parseFromString(html, "text/html");
  const allowed = new Set(["P", "BR", "H1", "H2", "H3", "H4", "BLOCKQUOTE", "PRE", "CODE", "UL", "OL", "LI", "STRONG", "B", "EM", "I", "U", "S", "A", "IMG", "FIGURE", "FIGCAPTION", "HR", "TABLE", "THEAD", "TBODY", "TR", "TH", "TD"]);
  for (const node of [...doc.body.querySelectorAll("*")]) {
    if (!allowed.has(node.tagName)) { node.replaceWith(...node.childNodes); continue; }
    for (const attr of [...node.attributes]) {
      const permitted = node.tagName === "A" ? ["href", "title", "target", "rel"] : node.tagName === "IMG" ? ["src", "alt", "title", "width"] : [];
      if (!permitted.includes(attr.name) || (["href", "src"].includes(attr.name) && !/^(https?:\/\/|\/|mailto:)/i.test(attr.value.trim()))) node.removeAttribute(attr.name);
    }
  }
  return doc.body.innerHTML;
}

export default function BlogEditor({ postId }: { postId: string | null }) {
  const router = useRouter();
  const editor = useRef<HTMLDivElement>(null);
  const [form, setForm] = useState<Form>(blank);
  const [original, setOriginal] = useState<Form>(blank);
  const [loaded, setLoaded] = useState(!postId);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [panel, setPanel] = useState<"document" | "seo" | "enrich">("document");
  const [panelOpen, setPanelOpen] = useState(true);
  const [preview, setPreview] = useState<string | null>(null);
  const [moreOpen, setMoreOpen] = useState(false);
  const [focusMode, setFocusMode] = useState(false);
  const [savedAt, setSavedAt] = useState<Date | null>(null);
  const [scheduledAt, setScheduledAt] = useState("");
  const [deletedAt, setDeletedAt] = useState<string | null>(null);
  const [scheduleInput, setScheduleInput] = useState("");
  const [revisions, setRevisions] = useState<Revision[]>([]);
  const [mediaOpen, setMediaOpen] = useState(false);
  const [mediaItems, setMediaItems] = useState<MediaItem[]>([]);
  const [mediaTarget, setMediaTarget] = useState<"cover" | "content">("cover");
  const [mediaLoading, setMediaLoading] = useState(false);
  const [mediaError, setMediaError] = useState("");
  const [recoverySnapshot, setRecoverySnapshot] = useState<{ form: Partial<Form>; savedAt: string } | null>(null);
  const recoveryKey = `showpic-blog-draft-v1:${postId || "new"}`;

  useEffect(() => {
    if (!postId) return;
    let cancelled = false;
    void adminFetch(`/blogs/${postId}`).then(async (response) => {
      if (!response.ok) throw new Error(await message(response, "Could not load this article."));
      const post: Post = await response.json();
      const next = formFromPost(post);
      if (!cancelled) { setForm(next); setOriginal(next); setScheduledAt(post.scheduled_at || ""); setScheduleInput(dateInput(post.scheduled_at)); setDeletedAt(post.deleted_at); setLoaded(true); }
    }).catch((err: unknown) => { if (!cancelled) { setError(err instanceof Error ? err.message : "Could not load this article."); setLoaded(true); } });
    return () => { cancelled = true; };
  }, [postId]);
  useEffect(() => { if (loaded && editor.current && editor.current.innerHTML !== form.content) editor.current.innerHTML = form.content; }, [loaded, form.content]);
  useEffect(() => {
    if (!loaded) return;
    try {
      const raw = localStorage.getItem(recoveryKey);
      if (!raw) return;
      const parsed = JSON.parse(raw) as { form?: Partial<Form>; savedAt?: string };
      if (parsed.form && parsed.savedAt && parsed.savedAt !== "") setRecoverySnapshot({ form: parsed.form, savedAt: parsed.savedAt });
    } catch { localStorage.removeItem(recoveryKey); }
  }, [loaded, recoveryKey]);
  useEffect(() => {
    if (!postId) return;
    let active = true;
    void adminFetch(`/blogs/${postId}/revisions`).then(async (response) => {
      if (response.ok && active) setRevisions(await response.json());
    }).catch(() => undefined);
    return () => { active = false; };
  }, [postId]);

  const dirty = JSON.stringify(form) !== JSON.stringify(original);
  const wordCount = useMemo(() => (typeof document === "undefined" ? form.content.replace(/<[^>]*>/g, " ") : new DOMParser().parseFromString(form.content, "text/html").body.textContent || "").trim().split(/\s+/).filter(Boolean).length, [form.content]);
  const readTime = Math.max(1, Math.ceil(wordCount / 220));
  const update = <K extends keyof Form>(key: K, value: Form[K]) => setForm((old) => ({ ...old, [key]: value }));
  useEffect(() => {
    if (!loaded || !dirty) return;
    const timer = window.setTimeout(() => localStorage.setItem(recoveryKey, JSON.stringify({ form, savedAt: new Date().toISOString() })), 1200);
    return () => window.clearTimeout(timer);
  }, [dirty, form, loaded, recoveryKey]);

  function runCommand(command: string, value?: string) {
    editor.current?.focus();
    document.execCommand(command, false, value);
    if (editor.current) update("content", editor.current.innerHTML);
  }
  function addLink() { const url = window.prompt("Paste a link address"); if (url) runCommand("createLink", url); }
  async function openMedia(target: "cover" | "content") {
    setMediaTarget(target); setMediaOpen(true); setMediaLoading(true); setMediaError("");
    try { const response = await adminFetch("/blogs/media"); if (!response.ok) throw new Error(await message(response, "Could not load the media library.")); setMediaItems(await response.json()); }
    catch (err) { setMediaError(err instanceof Error ? err.message : "Could not load the media library."); }
    finally { setMediaLoading(false); }
  }
  async function uploadMedia(file: File) {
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
      const asset: MediaItem = await response.json(); setMediaItems((items) => [asset, ...items]);
    } catch (err) { setMediaError(err instanceof Error ? err.message : "Image upload failed."); }
    finally { setMediaLoading(false); }
  }
  function chooseMedia(asset: MediaItem) {
    if (mediaTarget === "cover") update("cover_image", asset.url);
    else {
      editor.current?.focus();
      document.execCommand("insertHTML", false, `<figure><img src="${asset.url.replace(/[\"<>]/g, "")}" alt="${asset.file_name.replace(/[\"<>]/g, "")}" /></figure><p><br></p>`);
      if (editor.current) update("content", editor.current.innerHTML);
    }
    setMediaOpen(false);
  }
  function addImage() { void openMedia("content"); }

  async function save(status: Status = form.status) {
    if (!form.title.trim()) { setError("Add an article title before saving."); return; }
    setBusy(true); setError("");
    const body = { ...form, content: editor.current?.innerHTML ?? form.content, status };
    try {
      const response = await adminFetch(postId ? `/blogs/${postId}` : "/blogs", { method: postId ? "PUT" : "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
      if (!response.ok) throw new Error(await message(response, "Could not save this article."));
      const post: Post = await response.json();
      const next = formFromPost(post);
      setForm(next); setOriginal(next); setSavedAt(new Date());
      setScheduledAt(post.scheduled_at || ""); setScheduleInput(dateInput(post.scheduled_at));
      setDeletedAt(post.deleted_at);
      localStorage.removeItem(recoveryKey); setRecoverySnapshot(null);
      if (!postId) router.replace(`/admin/blog/${post.id}`);
      if (postId) {
        const result = await adminFetch(`/blogs/${post.id}/revisions`);
        if (result.ok) setRevisions(await result.json());
      }
    } catch (err) { setError(err instanceof Error ? err.message : "Could not save this article."); }
    finally { setBusy(false); }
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
      const post: Post = await response.json(); setScheduledAt(post.scheduled_at || ""); setScheduleInput(dateInput(post.scheduled_at)); setSavedAt(new Date());
    } catch (err) { setError(err instanceof Error ? err.message : "Could not schedule this article."); }
    finally { setBusy(false); }
  }
  async function unschedulePost() {
    if (!postId) return;
    setBusy(true); setError("");
    try {
      const response = await adminFetch(`/blogs/${postId}/unschedule`, { method: "PATCH" });
      if (!response.ok) throw new Error(await message(response, "Could not remove the schedule."));
      setScheduledAt(""); setScheduleInput(""); setSavedAt(new Date());
    } catch (err) { setError(err instanceof Error ? err.message : "Could not remove the schedule."); }
    finally { setBusy(false); }
  }
  async function restoreRevision(revision: Revision) {
    if (!postId || !window.confirm(`Restore the article version “${revision.title}” from ${new Date(revision.created_at).toLocaleString()}?`)) return;
    setBusy(true); setError("");
    try {
      const response = await adminFetch(`/blogs/${postId}/revisions/${revision.id}/restore`, { method: "POST" });
      if (!response.ok) throw new Error(await message(response, "Could not restore this version."));
      const post: Post = await response.json(); const next = formFromPost(post); setForm(next); setOriginal(next); setScheduledAt(post.scheduled_at || ""); setScheduleInput(dateInput(post.scheduled_at)); setDeletedAt(post.deleted_at);
      if (editor.current) editor.current.innerHTML = next.content;
      const history = await adminFetch(`/blogs/${postId}/revisions`); if (history.ok) setRevisions(await history.json());
    } catch (err) { setError(err instanceof Error ? err.message : "Could not restore this version."); }
    finally { setBusy(false); }
  }
  function restoreRecovery() {
    if (!recoverySnapshot) return;
    const next = { ...form, ...recoverySnapshot.form };
    setForm(next); if (editor.current) editor.current.innerHTML = next.content;
    setRecoverySnapshot(null);
  }
  function discardRecovery() { localStorage.removeItem(recoveryKey); setRecoverySnapshot(null); }
  async function restorePost() {
    if (!postId) return;
    setBusy(true); setError("");
    try { const response = await adminFetch(`/blogs/${postId}/restore`, { method: "PATCH" }); if (!response.ok) throw new Error(await message(response, "Could not restore this article.")); const post: Post = await response.json(); setDeletedAt(post.deleted_at); }
    catch (err) { setError(err instanceof Error ? err.message : "Could not restore this article."); }
    finally { setBusy(false); }
  }
  function downloadHtml() {
    const blob = new Blob([`<!doctype html><html><head><meta charset="utf-8"><title>${form.title.replace(/[<>]/g, "")}</title></head><body><h1>${form.title.replace(/[<>]/g, "")}</h1>${safePreview(editor.current?.innerHTML || form.content)}</body></html>`], { type: "text/html" });
    const href = URL.createObjectURL(blob); const link = document.createElement("a"); link.href = href; link.download = `${form.slug || slugify(form.title) || "article"}.html`; link.click(); URL.revokeObjectURL(href);
  }

  if (!loaded) return <main className="grid min-h-[100dvh] place-items-center text-sm text-ink-mute">Loading article…</main>;
  const statusLabel = deletedAt ? "Deleted" : scheduledAt ? "Scheduled" : form.status === "published" ? "Published" : form.status === "unpublished" ? "Unpublished" : "Draft";
  return <main className={`min-h-[100dvh] bg-[#F8F8F6] text-[#111] ${focusMode ? "blog-editor-focus" : ""}`}>
    <header className="sticky top-0 z-30 flex min-h-16 flex-wrap items-center justify-between gap-2 border-b border-line bg-white/95 px-3 backdrop-blur sm:px-5">
      <div className="flex min-w-0 items-center gap-2"><Link href="/admin/blog" aria-label="Back to articles" className="grid size-9 place-items-center rounded-lg hover:bg-[#F3F3F1]"><ArrowLeft size={18} /></Link><div className="hidden min-w-0 sm:block"><p className="max-w-56 truncate text-sm font-medium">{form.title || "Untitled article"}</p><p className={`text-[11px] ${dirty ? "text-[#9A671B]" : "text-ink-mute"}`}>{busy ? "Saving…" : dirty ? "Unsaved changes" : savedAt ? `Saved at ${savedAt.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })}` : postId ? "All changes saved" : "New article"}</p></div></div>
      <div className="flex items-center gap-1"><span className="mr-1 hidden rounded-full bg-[#F2F2F0] px-2.5 py-1 text-xs capitalize text-ink-soft md:inline-flex">{statusLabel}</span><button type="button" title="Undo" onClick={() => runCommand("undo")} className="hidden size-9 place-items-center rounded-lg hover:bg-[#F3F3F1] sm:grid"><Undo2 size={16} /></button><button type="button" title="Redo" onClick={() => runCommand("redo")} className="hidden size-9 place-items-center rounded-lg hover:bg-[#F3F3F1] sm:grid"><Redo2 size={16} /></button><button type="button" onClick={() => setPreview(safePreview(editor.current?.innerHTML || form.content))} title="Preview article" className="grid size-9 place-items-center rounded-lg hover:bg-[#F3F3F1]"><Eye size={17} /></button><button type="button" onClick={() => setPanelOpen((value) => !value)} title="Toggle settings" className="grid size-9 place-items-center rounded-lg hover:bg-[#F3F3F1]"><PanelRight size={17} /></button><div className="relative"><button type="button" onClick={() => setMoreOpen((value) => !value)} title="More actions" className="grid size-9 place-items-center rounded-lg hover:bg-[#F3F3F1]"><MoreHorizontal size={18} /></button>{moreOpen && <div className="absolute right-0 top-10 z-50 w-48 rounded-xl border border-line bg-white p-1 shadow-lg"><button type="button" onClick={() => { setFocusMode((value) => !value); setMoreOpen(false); }} className="block w-full rounded-lg px-3 py-2 text-left text-sm hover:bg-[#F5F5F3]">{focusMode ? "Exit focus mode" : "Focus mode"}</button><button type="button" onClick={() => { downloadHtml(); setMoreOpen(false); }} className="block w-full rounded-lg px-3 py-2 text-left text-sm hover:bg-[#F5F5F3]">Download as HTML</button>{postId && deletedAt ? <button type="button" onClick={() => { void restorePost(); setMoreOpen(false); }} className="block w-full rounded-lg px-3 py-2 text-left text-sm">Restore article</button> : postId && <button type="button" onClick={() => { void deletePost(); setMoreOpen(false); }} className="block w-full rounded-lg px-3 py-2 text-left text-sm text-red-700 hover:bg-red-50">Move to Deleted</button>}{postId && form.status === "published" && <button type="button" onClick={() => { void save("unpublished"); setMoreOpen(false); }} className="block w-full rounded-lg px-3 py-2 text-left text-sm text-[#8A5A16] hover:bg-[#FCF2E5]">Unpublish</button>}</div>}</div>{form.status !== "published" && <button type="button" disabled={busy || !!deletedAt} onClick={() => void save("draft")} className="ml-1 rounded-full border border-line px-3 py-2 text-xs font-medium disabled:opacity-50 sm:px-4 sm:text-sm">Save draft</button>}<button type="button" disabled={busy || !!deletedAt || !form.title.trim() || !wordCount} onClick={() => void save("published")} className="rounded-full bg-[#111] px-3 py-2 text-xs font-medium text-white disabled:opacity-50 sm:px-4 sm:text-sm">{busy ? "Saving…" : form.status === "published" ? "Update" : scheduledAt ? "Publish now" : "Publish"}</button></div>
    </header>
    {error && <p role="alert" className="mx-auto mt-4 max-w-6xl rounded-lg bg-red-50 px-4 py-3 text-sm text-red-700">{error}</p>}
    {recoverySnapshot && <div role="status" className="mx-auto mt-4 flex max-w-6xl flex-wrap items-center justify-between gap-3 rounded-xl bg-[#FFF7E9] px-4 py-3 text-sm"><div><strong className="block text-[#4F3C1B]">Unsaved work found on this device</strong><span className="text-xs text-[#79643F]">Backed up {new Date(recoverySnapshot.savedAt).toLocaleString()}. This copy was not sent to the server.</span></div><div className="flex gap-2"><button type="button" onClick={restoreRecovery} className="rounded-full bg-[#171715] px-3 py-2 text-xs text-white">Restore</button><button type="button" onClick={discardRecovery} className="rounded-full border border-[#E8DCC6] px-3 py-2 text-xs">Discard</button></div></div>}
    <div className={`mx-auto flex max-w-[1440px] ${panelOpen ? "" : "max-w-[900px]"}`}>
      <section className="min-w-0 flex-1 px-4 pb-24 pt-7 sm:px-8 sm:pt-10 lg:px-12"><div className="mx-auto max-w-[780px] rounded-2xl bg-white px-5 py-6 shadow-[0_1px_3px_rgba(0,0,0,.04)] sm:px-12 sm:py-10">
        <div className="mb-8">{form.cover_image ? <div className="group relative"><img src={form.cover_image} alt={form.cover_image_alt || "Article cover"} className="max-h-[380px] w-full rounded-xl bg-[#F2F2F0] object-cover" /><button type="button" onClick={() => update("cover_image", "")} className="absolute right-3 top-3 rounded-full bg-white/90 px-3 py-1.5 text-xs">Remove cover</button></div> : <button type="button" onClick={() => void openMedia("cover")} className="flex min-h-32 w-full flex-col items-center justify-center gap-2 rounded-xl border border-dashed border-[#D7D7D2] bg-[#FAFAF9] text-sm text-ink-soft hover:bg-[#F5F5F3]"><span className="grid size-9 place-items-center rounded-full bg-white"><ImagePlus size={15} /></span>Add cover from media library</button>}</div>
        <input aria-label="Article title" value={form.title} onChange={(event) => { const title = event.target.value; update("title", title); if (!form.slug || form.slug === slugify(form.title)) update("slug", slugify(title)); }} placeholder="Title" className="w-full border-0 bg-transparent p-0 text-[clamp(34px,5vw,48px)] font-semibold leading-[1.1] tracking-[-.04em] outline-none placeholder:text-[#B7B7B2]" />
        <div className="mt-3 flex flex-wrap items-center text-xs text-ink-mute"><span>showpic.com/blog/</span><input aria-label="URL slug" value={form.slug} onChange={(event) => update("slug", slugify(event.target.value))} placeholder="your-article-link" className="min-w-28 flex-1 border-0 bg-transparent p-0 text-xs text-ink-soft outline-none" /></div>
        <textarea aria-label="Article summary" value={form.excerpt} onChange={(event) => update("excerpt", event.target.value)} rows={2} maxLength={1200} placeholder="Add a short summary…" className="mt-7 w-full resize-y border-0 bg-transparent p-0 text-lg leading-7 text-[#666660] outline-none placeholder:text-[#B7B7B2]" />
        <div className="sticky top-[68px] z-10 mt-7 flex flex-wrap items-center gap-1 border-y border-line bg-white py-2">{toolbar.map(({ label, icon: Icon, command, value }) => <button key={label} type="button" title={label} onMouseDown={(event) => event.preventDefault()} onClick={() => runCommand(command, value)} className="grid size-8 place-items-center rounded-md text-ink-soft hover:bg-[#F2F2F0]"><Icon size={16} /></button>)}<span className="mx-1 h-5 w-px bg-line" /><button type="button" title="Insert link" onMouseDown={(event) => event.preventDefault()} onClick={addLink} className="grid size-8 place-items-center rounded-md text-ink-soft hover:bg-[#F2F2F0]"><Link2 size={16} /></button><button type="button" title="Insert image" onMouseDown={(event) => event.preventDefault()} onClick={addImage} className="grid size-8 place-items-center rounded-md text-ink-soft hover:bg-[#F2F2F0]"><ImagePlus size={16} /></button><button type="button" title="Code block" onMouseDown={(event) => event.preventDefault()} onClick={() => runCommand("formatBlock", "pre")} className="grid size-8 place-items-center rounded-md text-ink-soft hover:bg-[#F2F2F0]"><Code2 size={16} /></button></div>
        <div ref={editor} contentEditable suppressContentEditableWarning role="textbox" aria-label="Article body" aria-multiline="true" data-placeholder="Start writing your article…" onInput={(event) => update("content", event.currentTarget.innerHTML)} className="blog-rich-editor mt-5 min-h-[48vh] text-[16px] leading-[1.8] outline-none" />
      </div><footer className="mx-auto flex max-w-[780px] items-center gap-2 px-1 py-3 text-xs text-ink-mute"><AlignLeft size={13} />{wordCount.toLocaleString()} words <span>·</span>{readTime} min read<span className="ml-auto">{dirty ? "Unsaved" : "Saved"}</span></footer></section>
      {panelOpen && <aside className="fixed inset-y-16 right-0 z-20 w-[min(360px,92vw)] overflow-y-auto border-l border-line bg-white xl:static xl:inset-auto xl:w-[340px] xl:flex-none"><div className="sticky top-0 z-10 flex items-center border-b border-line bg-white px-2 py-2"><div className="grid flex-1 grid-cols-3 rounded-lg bg-[#F3F3F1] p-1">{(["document", "seo", "enrich"] as const).map((tab) => <button type="button" key={tab} onClick={() => setPanel(tab)} className={`rounded-md px-2 py-2 text-xs capitalize ${panel === tab ? "bg-white font-medium shadow-sm" : "text-ink-soft"}`}>{tab}</button>)}</div><button type="button" aria-label="Close settings" onClick={() => setPanelOpen(false)} className="ml-2 grid size-8 place-items-center rounded-lg hover:bg-[#F3F3F1] xl:hidden"><X size={16} /></button></div>
        {panel === "document" && <div className="space-y-5 p-4">
          <section className="space-y-3"><p className="text-sm font-medium">Document</p><label className="grid gap-1.5 text-xs text-ink-soft">Author<input value={form.author_name} onChange={(event) => update("author_name", event.target.value)} className="rounded-lg border border-line px-3 py-2.5 text-sm" /></label><label className="grid gap-1.5 text-xs text-ink-soft">Category<input value={form.category || ""} onChange={(event) => update("category", event.target.value)} placeholder="Journal, Guides…" className="rounded-lg border border-line px-3 py-2.5 text-sm" /></label><label className="grid gap-1.5 text-xs text-ink-soft">Tags<span className="text-[11px] text-ink-mute">Comma separated</span><input value={form.tags.join(", ")} onChange={(event) => update("tags", event.target.value.split(",").map((tag) => tag.trim()).filter(Boolean).slice(0, 30))} placeholder="styling, fashion" className="rounded-lg border border-line px-3 py-2.5 text-sm" /></label></section>
          <section className="space-y-3 border-t border-line pt-4"><p className="text-sm font-medium">Cover image details</p><label className="grid gap-1.5 text-xs text-ink-soft">Alt text<input value={form.cover_image_alt} onChange={(event) => update("cover_image_alt", event.target.value)} placeholder="Describe what the image shows" className="rounded-lg border border-line px-3 py-2.5 text-sm" /></label><label className="grid gap-1.5 text-xs text-ink-soft">Image title<input value={form.cover_image_title || ""} onChange={(event) => update("cover_image_title", event.target.value)} className="rounded-lg border border-line px-3 py-2.5 text-sm" /></label><label className="grid gap-1.5 text-xs text-ink-soft">Caption<input value={form.cover_image_caption || ""} onChange={(event) => update("cover_image_caption", event.target.value)} className="rounded-lg border border-line px-3 py-2.5 text-sm" /></label><label className="grid gap-1.5 text-xs text-ink-soft">Description<textarea rows={2} value={form.cover_image_description || ""} onChange={(event) => update("cover_image_description", event.target.value)} className="rounded-lg border border-line px-3 py-2.5 text-sm" /></label></section>
          <section className="space-y-3 border-t border-line pt-4"><p className="text-sm font-medium">Publishing</p>{scheduledAt && <p className="rounded-lg bg-[#EEF1FB] px-3 py-2 text-xs text-[#465A9B]">Scheduled for {new Date(scheduledAt).toLocaleString()}</p>}<label className="grid gap-1.5 text-xs text-ink-soft">Schedule publication<input type="datetime-local" value={scheduleInput} onChange={(event) => setScheduleInput(event.target.value)} disabled={busy || form.status === "published" || !!deletedAt} className="rounded-lg border border-line px-3 py-2.5 text-sm" /></label><div className="flex flex-wrap gap-2"><button type="button" disabled={!postId || dirty || busy || !scheduleInput || form.status === "published" || !!deletedAt} onClick={() => void schedulePost()} className="rounded-full bg-[#171715] px-3 py-2 text-xs text-white disabled:opacity-40">{scheduledAt ? "Update schedule" : "Schedule"}</button>{scheduledAt && <button type="button" disabled={busy} onClick={() => void unschedulePost()} className="rounded-full border border-line px-3 py-2 text-xs">Unschedule</button>}{deletedAt && <button type="button" disabled={busy} onClick={() => void restorePost()} className="rounded-full border border-line px-3 py-2 text-xs">Restore article</button>}</div>{dirty && postId && <p className="text-[11px] text-ink-mute">Save your changes before scheduling.</p>}</section>
          {postId && revisions.length > 0 && <section className="space-y-2 border-t border-line pt-4"><p className="text-sm font-medium">Version history</p>{revisions.slice(0, 8).map((revision) => <div key={revision.id} className="flex items-center justify-between gap-2 rounded-lg bg-[#F7F7F5] px-3 py-2"><div className="min-w-0"><p className="truncate text-xs font-medium">{revision.title || "Untitled version"}</p><p className="text-[10px] text-ink-mute">{new Date(revision.created_at).toLocaleString()} · {revision.author_name}</p></div><button type="button" disabled={busy} onClick={() => void restoreRevision(revision)} className="shrink-0 text-[11px] underline">Restore</button></div>)}</section>}
          <div className="rounded-xl bg-[#F7F7F5] p-3 text-xs leading-5 text-ink-soft"><p className="font-medium text-[#111]">Current state</p><p className="mt-1">{deletedAt ? "This article is in Deleted and hidden from readers." : scheduledAt ? "This article will publish automatically at its scheduled time." : form.status === "published" ? "This article is live on your blog." : "Save as a draft until it is ready to publish."}</p></div>
        </div>}
        {panel === "seo" && <div className="space-y-4 p-4"><p className="text-sm font-medium">Search and sharing</p><label className="grid gap-1.5 text-xs text-ink-soft">SEO title<input maxLength={240} value={form.seo_title || ""} onChange={(event) => update("seo_title", event.target.value)} placeholder={form.title || "Falls back to article title"} className="rounded-lg border border-line px-3 py-2.5 text-sm" /><span className="text-right text-[11px] text-ink-mute">{(form.seo_title || "").length}/60</span></label><label className="grid gap-1.5 text-xs text-ink-soft">Meta description<textarea rows={3} maxLength={320} value={form.seo_description || ""} onChange={(event) => update("seo_description", event.target.value)} placeholder={form.excerpt || "Add a search description"} className="resize-y rounded-lg border border-line px-3 py-2.5 text-sm" /><span className="text-right text-[11px] text-ink-mute">{(form.seo_description || "").length}/160</span></label><div className="rounded-xl bg-[#F7F7F5] p-3"><p className="text-xs font-medium">Search preview</p><p className="mt-2 text-[11px] text-[#49765C]">showpic.com › blog › {form.slug || "your-article-link"}</p><p className="mt-1 line-clamp-2 text-base text-[#315D9C]">{form.seo_title || form.title || "Article title"}</p><p className="mt-1 line-clamp-3 text-xs leading-5 text-ink-soft">{form.seo_description || form.excerpt || "Your article summary appears here."}</p></div><div className="overflow-hidden rounded-xl border border-line"><div className="grid aspect-[1.9] place-items-center bg-[#F5F5F3]">{form.cover_image ? <img src={form.cover_image} alt="Social share preview" className="size-full object-cover" /> : <span className="text-xs text-ink-mute">Cover image preview</span>}</div><div className="p-3"><p className="text-[11px] uppercase text-ink-mute">showpic.com</p><p className="mt-1 text-sm font-medium">{form.seo_title || form.title || "Article title"}</p><p className="mt-1 line-clamp-2 text-xs text-ink-soft">{form.seo_description || form.excerpt || "Article summary"}</p></div></div></div>}
        {panel === "seo" && <div className="space-y-4 border-t border-line p-4 pt-5"><p className="text-sm font-medium">Search controls</p><label className="grid gap-1.5 text-xs text-ink-soft">Focus keyword<input maxLength={120} value={form.focus_keyword || ""} onChange={(event) => update("focus_keyword", event.target.value)} className="rounded-lg border border-line px-3 py-2.5 text-sm" /></label><label className="grid gap-1.5 text-xs text-ink-soft">Related keywords<span className="text-[11px] text-ink-mute">Comma separated</span><input value={form.secondary_keywords.join(", ")} onChange={(event) => update("secondary_keywords", event.target.value.split(",").map((item) => item.trim()).filter(Boolean).slice(0, 20))} className="rounded-lg border border-line px-3 py-2.5 text-sm" /></label><label className="grid gap-1.5 text-xs text-ink-soft">Canonical URL<input value={form.canonical_url || ""} onChange={(event) => update("canonical_url", event.target.value)} placeholder="https://…" className="rounded-lg border border-line px-3 py-2.5 text-sm" /></label><label className="flex items-center justify-between gap-3 rounded-lg bg-[#F7F7F5] p-3 text-xs"><span><strong className="block text-[#111]">Show in search results</strong><span className="text-ink-mute">Allow indexing for this article.</span></span><input type="checkbox" checked={form.robots_index} onChange={(event) => update("robots_index", event.target.checked)} className="size-4 accent-[#171715]" /></label><label className="flex items-center justify-between gap-3 rounded-lg bg-[#F7F7F5] p-3 text-xs"><span><strong className="block text-[#111]">Breadcrumbs</strong><span className="text-ink-mute">Include article navigation trail.</span></span><input type="checkbox" checked={form.breadcrumb_enabled} onChange={(event) => update("breadcrumb_enabled", event.target.checked)} className="size-4 accent-[#171715]" /></label><details className="rounded-lg border border-line p-3"><summary className="cursor-pointer text-xs font-medium">Social and advanced metadata</summary><div className="mt-3 space-y-3"><label className="grid gap-1 text-xs text-ink-soft">Share title<input value={form.og_title || ""} onChange={(event) => update("og_title", event.target.value)} className="rounded-lg border border-line px-3 py-2 text-sm" /></label><label className="grid gap-1 text-xs text-ink-soft">Share description<textarea rows={2} value={form.og_description || ""} onChange={(event) => update("og_description", event.target.value)} className="rounded-lg border border-line px-3 py-2 text-sm" /></label><label className="grid gap-1 text-xs text-ink-soft">Share image URL<input value={form.og_image || ""} onChange={(event) => update("og_image", event.target.value)} className="rounded-lg border border-line px-3 py-2 text-sm" /></label><label className="grid gap-1 text-xs text-ink-soft">Twitter card<select value={form.twitter_card || "summary_large_image"} onChange={(event) => update("twitter_card", event.target.value)} className="rounded-lg border border-line px-3 py-2 text-sm"><option value="summary_large_image">Large image</option><option value="summary">Summary</option><option value="player">Player</option></select></label></div></details></div>}
        {panel === "enrich" && <div className="space-y-4 p-4"><p className="text-sm font-medium">Content analysis</p><div className="grid grid-cols-2 gap-2"><div className="rounded-xl bg-[#F7F7F5] p-3"><p className="text-xs text-ink-soft">Words</p><p className="mt-1 text-xl font-medium">{wordCount}</p></div><div className="rounded-xl bg-[#F7F7F5] p-3"><p className="text-xs text-ink-soft">Read time</p><p className="mt-1 text-xl font-medium">{readTime} min</p></div></div><p className="text-xs leading-5 text-ink-soft">A clear title, useful summary, descriptive cover image and relevant headings help readers and search engines understand your article.</p><div className="rounded-xl border border-line p-3 text-xs"><p className="font-medium">Checklist</p><p className="mt-2 text-ink-soft">{form.title.trim() ? "✓" : "○"} Article title</p><p className="mt-1 text-ink-soft">{form.excerpt.trim() ? "✓" : "○"} Short summary</p><p className="mt-1 text-ink-soft">{form.cover_image ? "✓" : "○"} Cover image</p><p className="mt-1 text-ink-soft">{wordCount >= 100 ? "✓" : "○"} Article body (100+ words)</p></div></div>}
        {panel === "enrich" && <div className="space-y-4 border-t border-line p-4 pt-5"><p className="text-sm font-medium">Article enrichments</p><label className="grid gap-1.5 text-xs text-ink-soft">AI summary<textarea rows={3} value={form.ai_summary || ""} onChange={(event) => update("ai_summary", event.target.value)} placeholder="Short summary for assistants and search previews" className="rounded-lg border border-line px-3 py-2.5 text-sm" /></label><label className="grid gap-1.5 text-xs text-ink-soft">Key takeaways<span className="text-[11px] text-ink-mute">One takeaway per line</span><textarea rows={4} value={form.key_takeaways.join("\n")} onChange={(event) => update("key_takeaways", event.target.value.split("\n").map((item) => item.trim()).filter(Boolean).slice(0, 20))} className="rounded-lg border border-line px-3 py-2.5 text-sm" /></label><section className="space-y-2"><div className="flex items-center justify-between"><p className="text-xs font-medium">Frequently asked questions</p><button type="button" onClick={() => update("faq", [...form.faq, { question: "", answer: "" }])} className="text-xs underline">Add FAQ</button></div>{form.faq.map((item, index) => <div key={`${index}-${item.question}`} className="space-y-2 rounded-lg bg-[#F7F7F5] p-3"><input aria-label={`Question ${index + 1}`} value={item.question} onChange={(event) => update("faq", form.faq.map((faq, row) => row === index ? { ...faq, question: event.target.value } : faq))} placeholder="Question" className="w-full rounded-md border border-line px-2.5 py-2 text-xs" /><textarea aria-label={`Answer ${index + 1}`} value={item.answer} onChange={(event) => update("faq", form.faq.map((faq, row) => row === index ? { ...faq, answer: event.target.value } : faq))} placeholder="Answer" rows={2} className="w-full rounded-md border border-line px-2.5 py-2 text-xs" /><button type="button" onClick={() => update("faq", form.faq.filter((_, row) => row !== index))} className="text-[11px] text-red-700 underline">Remove</button></div>)}</section></div>}
      </aside>}
    </div>
    {preview !== null && <div className="fixed inset-0 z-50 grid place-items-center bg-[#111]/50 p-4" role="dialog" aria-modal="true" aria-label="Article preview"><div className="max-h-[92dvh] w-full max-w-3xl overflow-y-auto rounded-2xl bg-white"><header className="sticky top-0 flex items-center justify-between border-b border-line bg-white px-5 py-3"><p className="text-sm font-medium">Article preview</p><button type="button" aria-label="Close preview" onClick={() => setPreview(null)} className="grid size-8 place-items-center rounded-lg hover:bg-[#F3F3F1]"><X size={17} /></button></header><article className="mx-auto max-w-2xl px-5 py-8"><p className="text-xs text-ink-mute">{form.category || "Journal"}</p><h1 className="mt-3 text-4xl font-semibold tracking-tight">{form.title || "Untitled article"}</h1>{form.excerpt && <p className="mt-4 text-lg text-ink-soft">{form.excerpt}</p>}{form.cover_image && <img src={form.cover_image} alt={form.cover_image_alt || ""} className="mt-7 max-h-80 w-full rounded-xl object-cover" />}<div className="blog-rich-content mt-7" dangerouslySetInnerHTML={{ __html: preview }} /></article></div></div>}
    {mediaOpen && <div className="fixed inset-0 z-[60] grid place-items-center bg-[#111]/50 p-4" role="dialog" aria-modal="true" aria-label="Media library"><div className="flex max-h-[90dvh] w-full max-w-4xl flex-col overflow-hidden rounded-2xl bg-white"><header className="flex items-center justify-between border-b border-line px-5 py-4"><div><p className="text-sm font-medium">Media library</p><p className="mt-1 text-xs text-ink-mute">Choose an image for {mediaTarget === "cover" ? "the cover" : "your article"} or upload a new one.</p></div><button type="button" aria-label="Close media library" onClick={() => setMediaOpen(false)} className="grid size-8 place-items-center rounded-lg hover:bg-[#F3F3F1]"><X size={17} /></button></header><div className="flex flex-wrap items-center justify-between gap-3 border-b border-line px-5 py-3"><label className="inline-flex cursor-pointer items-center gap-2 rounded-full bg-[#171715] px-4 py-2.5 text-xs font-medium text-white"><ImagePlus size={14} /> Upload image<input type="file" accept="image/jpeg,image/png,image/webp" disabled={mediaLoading} className="sr-only" onChange={(event) => { const file = event.target.files?.[0]; if (file) void uploadMedia(file); event.currentTarget.value = ""; }} /></label><p className="text-xs text-ink-mute">JPEG, PNG or WebP · up to 20 MB</p></div>{mediaError && <p role="alert" className="mx-5 mt-3 rounded-lg bg-red-50 px-3 py-2 text-xs text-red-700">{mediaError}</p>}<div className="min-h-0 flex-1 overflow-y-auto p-4 sm:p-5">{mediaLoading && mediaItems.length === 0 ? <p className="py-10 text-center text-sm text-ink-mute">Loading media…</p> : mediaItems.length === 0 ? <div className="py-12 text-center"><ImagePlus className="mx-auto text-ink-mute" size={24} /><p className="mt-3 text-sm font-medium">Your media library is empty</p><p className="mt-1 text-xs text-ink-soft">Upload a reference image to use it in this article.</p></div> : <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4">{mediaItems.map((asset) => <button key={asset.id} type="button" disabled={mediaLoading} onClick={() => chooseMedia(asset)} className="overflow-hidden rounded-xl border border-line text-left hover:border-[#888880]"><span className="relative block aspect-[4/3] bg-[#F2F2F0]"><img src={asset.url} alt={asset.file_name} className="size-full object-cover" /></span><span className="block truncate px-3 py-2 text-xs">{asset.file_name}</span></button>)}</div>}</div></div></div>}
  </main>;
}
