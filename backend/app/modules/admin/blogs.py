"""Admin blog management and public published-post endpoints."""

import re
import uuid
from html import escape
from html.parser import HTMLParser
from pathlib import PurePath
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, File, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.core import storage
from app.core.security import CurrentAdmin
from app.db.models import BlogMediaAsset, BlogPost, BlogPostRevision
from app.db.session import get_db
from app.modules.admin.router import site_admin, validated_image

router = APIRouter(tags=["blogs"])
admin = APIRouter(prefix="/v1/admin/blogs", tags=["admin-blogs"])
public = APIRouter(prefix="/v1/blog", tags=["blog"])


class BlogInput(BaseModel):
    title: str = Field(min_length=1, max_length=240)
    slug: str | None = Field(default=None, max_length=240)
    excerpt: str = Field(default="", max_length=1200)
    content: str = ""
    cover_image: str | None = Field(default=None, max_length=1000)
    cover_image_alt: str = Field(default="", max_length=300)
    cover_image_title: str | None = Field(default=None, max_length=240)
    cover_image_caption: str | None = None
    cover_image_description: str | None = None
    author_name: str = Field(default="ShowPic", max_length=100)
    category: str | None = Field(default=None, max_length=120)
    tags: list[str] = Field(default_factory=list, max_length=30)
    seo_title: str | None = Field(default=None, max_length=240)
    seo_description: str | None = Field(default=None, max_length=320)
    ai_summary: str | None = None
    key_takeaways: list[str] = Field(default_factory=list, max_length=20)
    faq: list[dict] = Field(default_factory=list, max_length=30)
    callouts: list[dict] = Field(default_factory=list, max_length=30)
    focus_keyword: str | None = Field(default=None, max_length=120)
    secondary_keywords: list[str] = Field(default_factory=list, max_length=20)
    canonical_url: str | None = Field(default=None, max_length=1000)
    robots_index: bool = True
    og_title: str | None = Field(default=None, max_length=240)
    og_description: str | None = Field(default=None, max_length=320)
    og_image: str | None = Field(default=None, max_length=1000)
    twitter_card: str | None = Field(default=None, max_length=40)
    breadcrumb_enabled: bool = True
    status: str = "draft"


def slugify(value: str) -> str:
    result = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")[:220].strip("-")
    return result or "article"


class SafeArticleHTML(HTMLParser):
    """Keep a small formatting allowlist for rich article content."""
    allowed = {"p", "br", "h1", "h2", "h3", "h4", "blockquote", "pre", "code", "ul", "ol", "li", "strong", "b", "em", "i", "u", "s", "a", "img", "figure", "figcaption", "hr", "table", "thead", "tbody", "tr", "th", "td"}
    void = {"br", "img", "hr"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []

    @staticmethod
    def safe_url(value: str) -> bool:
        value = value.strip().lower()
        return value.startswith(("https://", "http://", "/", "mailto:"))

    def handle_starttag(self, tag: str, attrs):
        if tag not in self.allowed:
            return
        safe_attrs = []
        values = dict(attrs)
        keys = ("href", "title", "target", "rel") if tag == "a" else ("src", "alt", "title", "width") if tag == "img" else ()
        for key in keys:
            value = values.get(key)
            if value is None or (key in {"href", "src"} and not self.safe_url(value)):
                continue
            safe_attrs.append(f' {key}="{escape(value, quote=True)}"')
        self.parts.append(f"<{tag}{''.join(safe_attrs)}>")

    def handle_endtag(self, tag: str):
        if tag in self.allowed and tag not in self.void:
            self.parts.append(f"</{tag}>")

    def handle_data(self, data: str):
        self.parts.append(escape(data))

    def handle_entityref(self, name: str):
        self.parts.append(f"&amp;{escape(name)};")

    def handle_charref(self, name: str):
        self.parts.append(f"&amp;#{escape(name)};")


def sanitize_content(content: str) -> str:
    parser = SafeArticleHTML()
    parser.feed(content)
    parser.close()
    return "".join(parser.parts)


def as_dict(post: BlogPost) -> dict:
    return {"id": str(post.id), "title": post.title, "slug": post.slug, "excerpt": post.excerpt,
            "content": sanitize_content(post.content), "cover_image": post.cover_image, "category": post.category,
            "tags": post.tags or [], "seo_title": post.seo_title, "seo_description": post.seo_description,
            "status": post.status, "published_at": post.published_at.isoformat() if post.published_at else None,
            "scheduled_at": post.scheduled_at.isoformat() if post.scheduled_at else None,
            "deleted_at": post.deleted_at.isoformat() if post.deleted_at else None,
            "author_name": post.author_name, "cover_image_alt": post.cover_image_alt,
            "cover_image_title": post.cover_image_title, "cover_image_caption": post.cover_image_caption,
            "cover_image_description": post.cover_image_description, "ai_summary": post.ai_summary,
            "key_takeaways": post.key_takeaways or [], "faq": post.faq or [], "callouts": post.callouts or [],
            "focus_keyword": post.focus_keyword, "secondary_keywords": post.secondary_keywords or [],
            "canonical_url": post.canonical_url, "robots_index": post.robots_index,
            "og_title": post.og_title, "og_description": post.og_description, "og_image": post.og_image,
            "twitter_card": post.twitter_card, "breadcrumb_enabled": post.breadcrumb_enabled,
            "created_at": post.created_at.isoformat(), "updated_at": post.updated_at.isoformat()}


def apply(post: BlogPost, body: BlogInput) -> None:
    if body.status not in {"draft", "published", "unpublished", "deleted"}:
        raise AppError("invalid_status", "Status must be draft, published, unpublished, or deleted", 422)
    post.title = body.title.strip()
    post.slug = slugify(body.slug or body.title)
    post.excerpt = body.excerpt.strip()
    post.content = sanitize_content(body.content)
    post.cover_image = body.cover_image
    post.cover_image_alt = body.cover_image_alt.strip()
    post.cover_image_title = body.cover_image_title.strip() if body.cover_image_title else None
    post.cover_image_caption = body.cover_image_caption.strip() if body.cover_image_caption else None
    post.cover_image_description = body.cover_image_description.strip() if body.cover_image_description else None
    post.author_name = body.author_name.strip() or "ShowPic"
    post.category = body.category.strip() if body.category else None
    post.tags = [tag.strip()[:80] for tag in body.tags if tag.strip()]
    post.seo_title = body.seo_title.strip() if body.seo_title else None
    post.seo_description = body.seo_description.strip() if body.seo_description else None
    post.ai_summary = body.ai_summary.strip() if body.ai_summary else None
    post.key_takeaways = [item.strip()[:500] for item in body.key_takeaways if item.strip()]
    post.faq = body.faq
    post.callouts = body.callouts
    post.focus_keyword = body.focus_keyword.strip() if body.focus_keyword else None
    post.secondary_keywords = [item.strip()[:120] for item in body.secondary_keywords if item.strip()]
    post.canonical_url = body.canonical_url.strip() if body.canonical_url else None
    post.robots_index = body.robots_index
    post.og_title = body.og_title.strip() if body.og_title else None
    post.og_description = body.og_description.strip() if body.og_description else None
    post.og_image = body.og_image.strip() if body.og_image else None
    post.twitter_card = body.twitter_card
    post.breadcrumb_enabled = body.breadcrumb_enabled
    if body.status == "published" and post.published_at is None:
        post.published_at = datetime.now(UTC)
    elif body.status != "published":
        post.published_at = None
    post.status = body.status
    if body.status in {"published", "unpublished"}:
        post.scheduled_at = None


async def add_revision(db: AsyncSession, post: BlogPost) -> None:
    db.add(BlogPostRevision(id=uuid.uuid4(), blog_id=post.id, author_name=post.author_name,
                            snapshot=as_dict(post)))


@admin.get("")
async def list_admin(_: CurrentAdmin = Depends(site_admin), db: AsyncSession = Depends(get_db)):
    rows = (await db.scalars(select(BlogPost).order_by(BlogPost.updated_at.desc()))).all()
    return [as_dict(post) for post in rows]


@admin.get("/media")
async def list_media(_: CurrentAdmin = Depends(site_admin), db: AsyncSession = Depends(get_db)):
    rows = (await db.scalars(select(BlogMediaAsset).order_by(BlogMediaAsset.created_at.desc()))).all()
    return [{"id": str(row.id), "file_name": row.file_name, "content_type": row.content_type,
             "size_bytes": row.size_bytes, "created_at": row.created_at.isoformat(),
             "url": f"/api/v1/blog/media/{row.id}"} for row in rows]


@admin.post("/media", status_code=201)
async def upload_media(file: UploadFile = File(...), _: CurrentAdmin = Depends(site_admin), db: AsyncSession = Depends(get_db)):
    data = await validated_image(file)
    ext = storage.ALLOWED_TYPES[file.content_type]
    asset_id = uuid.uuid4()
    key = f"site/blog/media/{asset_id}.{ext}"
    storage.put_bytes(key, data, file.content_type)
    row = BlogMediaAsset(id=asset_id, file_key=key, file_name=PurePath(file.filename or f"image.{ext}").name[:300],
                         content_type=file.content_type, size_bytes=len(data))
    db.add(row)
    try:
        await db.commit()
    except Exception:
        await db.rollback()
        storage.delete_key(key)
        raise
    await db.refresh(row)
    return {"id": str(row.id), "file_name": row.file_name, "content_type": row.content_type,
            "size_bytes": row.size_bytes, "created_at": row.created_at.isoformat(),
            "url": f"/api/v1/blog/media/{row.id}"}


@admin.get("/{post_id}")
async def get_admin_post(post_id: uuid.UUID, _: CurrentAdmin = Depends(site_admin), db: AsyncSession = Depends(get_db)):
    post = await db.get(BlogPost, post_id)
    if not post:
        raise AppError("not_found", "Blog post not found", 404)
    return as_dict(post)


@admin.post("", status_code=201)
async def create(body: BlogInput, _: CurrentAdmin = Depends(site_admin), db: AsyncSession = Depends(get_db)):
    post = BlogPost(id=uuid.uuid4())
    apply(post, body)
    db.add(post)
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise AppError("slug_taken", "That blog URL is already in use", 409) from exc
    await db.refresh(post)
    return as_dict(post)


@admin.put("/{post_id}")
async def update(post_id: uuid.UUID, body: BlogInput, _: CurrentAdmin = Depends(site_admin), db: AsyncSession = Depends(get_db)):
    post = await db.get(BlogPost, post_id)
    if not post:
        raise AppError("not_found", "Blog post not found", 404)
    await add_revision(db, post)
    apply(post, body)
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise AppError("slug_taken", "That blog URL is already in use", 409) from exc
    await db.refresh(post)
    return as_dict(post)


@admin.delete("/{post_id}")
async def delete(post_id: uuid.UUID, _: CurrentAdmin = Depends(site_admin), db: AsyncSession = Depends(get_db)):
    post = await db.get(BlogPost, post_id)
    if not post:
        raise AppError("not_found", "Blog post not found", 404)
    await add_revision(db, post)
    post.deleted_at = datetime.now(UTC)
    await db.commit()
    await db.refresh(post)
    return as_dict(post)


class ScheduleInput(BaseModel):
    scheduled_at: datetime


@admin.patch("/{post_id}/schedule")
async def schedule(post_id: uuid.UUID, body: ScheduleInput, _: CurrentAdmin = Depends(site_admin), db: AsyncSession = Depends(get_db)):
    post = await db.get(BlogPost, post_id)
    if not post or post.deleted_at:
        raise AppError("not_found", "Blog post not found", 404)
    if post.status == "published":
        raise AppError("invalid_status", "Unpublish the article before scheduling it", 422)
    when = body.scheduled_at.astimezone(UTC) if body.scheduled_at.tzinfo else body.scheduled_at.replace(tzinfo=UTC)
    if when <= datetime.now(UTC):
        raise AppError("invalid_schedule", "Scheduled time must be in the future", 422)
    await add_revision(db, post)
    post.status = "draft"
    post.scheduled_at = when
    await db.commit()
    await db.refresh(post)
    return as_dict(post)


@admin.patch("/{post_id}/unschedule")
async def unschedule(post_id: uuid.UUID, _: CurrentAdmin = Depends(site_admin), db: AsyncSession = Depends(get_db)):
    post = await db.get(BlogPost, post_id)
    if not post or post.deleted_at:
        raise AppError("not_found", "Blog post not found", 404)
    await add_revision(db, post)
    post.scheduled_at = None
    await db.commit()
    await db.refresh(post)
    return as_dict(post)


@admin.patch("/{post_id}/restore")
async def restore(post_id: uuid.UUID, _: CurrentAdmin = Depends(site_admin), db: AsyncSession = Depends(get_db)):
    post = await db.get(BlogPost, post_id)
    if not post:
        raise AppError("not_found", "Blog post not found", 404)
    post.deleted_at = None
    await db.commit()
    await db.refresh(post)
    return as_dict(post)


@admin.get("/{post_id}/revisions")
async def revisions(post_id: uuid.UUID, _: CurrentAdmin = Depends(site_admin), db: AsyncSession = Depends(get_db)):
    rows = (await db.scalars(select(BlogPostRevision).where(BlogPostRevision.blog_id == post_id).order_by(BlogPostRevision.created_at.desc()).limit(30))).all()
    return [{"id": str(row.id), "title": row.snapshot.get("title", "Untitled article"), "created_at": row.created_at.isoformat(), "author_name": row.author_name} for row in rows]


@admin.post("/{post_id}/revisions/{revision_id}/restore")
async def restore_revision(post_id: uuid.UUID, revision_id: uuid.UUID, _: CurrentAdmin = Depends(site_admin), db: AsyncSession = Depends(get_db)):
    post = await db.get(BlogPost, post_id)
    revision = await db.get(BlogPostRevision, revision_id)
    if not post or not revision or revision.blog_id != post.id:
        raise AppError("not_found", "Revision not found", 404)
    await add_revision(db, post)
    body = BlogInput.model_validate(revision.snapshot)
    apply(post, body)
    await db.commit()
    await db.refresh(post)
    return as_dict(post)


@public.get("")
async def list_public(db: AsyncSession = Depends(get_db)):
    rows = (await db.scalars(select(BlogPost).where(BlogPost.status == "published", BlogPost.deleted_at.is_(None), BlogPost.published_at <= datetime.now(UTC)).order_by(BlogPost.published_at.desc()))).all()
    return [{"id": str(post.id), "title": post.title, "slug": post.slug, "excerpt": post.excerpt,
             "cover_image": post.cover_image, "category": post.category, "published_at": post.published_at.isoformat()}
            for post in rows]


@public.get("/media/{media_id}")
async def public_media(media_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    asset = await db.get(BlogMediaAsset, media_id)
    if not asset:
        raise AppError("not_found", "Media not found", 404)
    return Response(storage.get_bytes(asset.file_key), media_type=asset.content_type,
                    headers={"Cache-Control": "public, max-age=31536000, immutable", "X-Robots-Tag": "noindex, noimageindex"})


@public.get("/{slug}")
async def detail(slug: str, db: AsyncSession = Depends(get_db)):
    post = await db.scalar(select(BlogPost).where(BlogPost.slug == slug, BlogPost.status == "published", BlogPost.deleted_at.is_(None), BlogPost.published_at <= datetime.now(UTC)))
    if not post:
        raise AppError("not_found", "Blog post not found", 404)
    return as_dict(post)
