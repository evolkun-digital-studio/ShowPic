"""Admin blog management and public published-post endpoints."""

import re
import uuid
from datetime import UTC, datetime
from pathlib import PurePath
from typing import Literal

from fastapi import APIRouter, Depends, File, Query, Request, UploadFile
from fastapi.responses import Response
from PIL import Image
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import and_, case, func, or_, select
from sqlalchemy import delete as sql_delete
from sqlalchemy import update as sql_update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import load_only
from starlette.concurrency import run_in_threadpool

from app.core import storage
from app.core.errors import AppError
from app.core.redis import rate_limit
from app.core.security import CurrentAdmin, ensure, permit
from app.db.models import (
    AuditLog,
    BlogMediaAsset,
    BlogPost,
    BlogPostMedia,
    BlogPostRevision,
    BlogPostTerm,
    BlogRedirect,
    BlogSettings,
    BlogTerm,
)
from app.db.session import get_db
from app.modules.admin.blog_html import ArticleHTML, media_id, media_url, normalize_media, safe_url, sanitize_content
from app.modules.admin.pictures import prepare
from app.modules.admin.router import validated_image

router = APIRouter(tags=["blogs"])
admin = APIRouter(prefix="/v1/admin/blogs", tags=["admin-blogs"])
public = APIRouter(prefix="/v1/blog", tags=["blog"])


class BlogInput(BaseModel):
    title: str = Field(min_length=1, max_length=240)
    slug: str | None = Field(default=None, max_length=240)
    excerpt: str = Field(default="", max_length=1200)
    content: str = Field(default="", max_length=400_000)
    cover_image: str | None = Field(default=None, max_length=1000)
    cover_image_alt: str = Field(default="", max_length=300)
    cover_image_title: str | None = Field(default=None, max_length=240)
    cover_image_caption: str | None = None
    cover_image_description: str | None = None
    author_name: str = Field(default="", max_length=100)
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
    twitter_card: Literal["summary", "summary_large_image"] | None = None
    breadcrumb_enabled: bool = True
    status: Literal["draft", "published", "unpublished", "archived", "deleted"] = "draft"
    robots_follow: bool = True
    featured: bool = False
    related_ids: list[uuid.UUID] = Field(default_factory=list, max_length=12)
    editorial: "Editorial" = Field(default_factory=lambda: Editorial())
    published_at: datetime | None = None
    expected_updated_at: datetime | None = None

    @field_validator("faq", "callouts")
    @classmethod
    def check_editorial_text(cls, entries, info):
        fields = ("question", "answer") if info.field_name == "faq" else ("title", "text")
        for entry in entries:
            for key in fields:
                if key in entry and entry[key] is not None and not isinstance(entry[key], str):
                    raise ValueError(f"{key.capitalize()} must be text")
        return entries

    @field_validator("canonical_url", "cover_image", "og_image")
    @classmethod
    def validate_url(cls, value, info):
        value = value.strip() if value else None
        if value and not safe_url(value, absolute=info.field_name == "canonical_url"):
            raise ValueError("Enter a valid URL")
        return value if info.field_name == "canonical_url" else normalize_media(value)


def slugify(value: str) -> str:
    result = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")[:220].strip("-")
    return result or "article"


class Editorial(BaseModel):
    content_type: Literal["journal", "news"] = "journal"
    expert_quote: str = Field(default="", max_length=1500)
    expert_name: str = Field(default="", max_length=150)
    expert_role: str = Field(default="", max_length=150)
    expert_organization: str = Field(default="", max_length=150)
    ai_context: str = Field(default="", max_length=3000)
    entity_seo: str = Field(default="", max_length=1600)
    custom_meta: list[str] = Field(default_factory=list, max_length=20)
    translations: dict[Literal["es", "fr", "it", "de", "ar"], "Translation"] = Field(default_factory=dict)


class Translation(BaseModel):
    title: str = Field(default="", max_length=240)
    excerpt: str = Field(default="", max_length=1200)
    content: str = Field(default="", max_length=400_000)
    seo_title: str = Field(default="", max_length=240)
    seo_description: str = Field(default="", max_length=320)
    og_title: str = Field(default="", max_length=240)
    og_description: str = Field(default="", max_length=320)
    cover_image_alt: str = Field(default="", max_length=300)
    cover_image_caption: str = Field(default="", max_length=600)

    @field_validator("content")
    @classmethod
    def sanitize(cls, value):
        return sanitize_content(value)


def as_dict(post: BlogPost, *, public_view=False) -> dict:
    parser = ArticleHTML(headings=public_view)
    content = parser.finish(post.content)
    return {"id": str(post.id), "title": post.title, "slug": post.slug, "excerpt": post.excerpt,
            "content": content, "cover_image": post.cover_image, "category": post.category,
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
            "created_at": post.created_at.isoformat(), "updated_at": post.updated_at.isoformat(),
            "robots_follow": post.robots_follow, "featured": post.featured, "views": post.views,
            "related_ids": post.related_ids, "editorial": post.editorial, "review_status": post.review_status,
            "review_note": post.review_note, "draft_publication_at": post.editorial.get("draft_publication_at"),
            "reading_time": reading_time(" ".join(parser.text)), "toc": parser.toc}


def apply(post: BlogPost, body: BlogInput) -> None:
    post.title = body.title.strip()
    if not post.title:
        raise AppError("missing_title", "Enter an article title", 422)
    post.slug = slugify(body.slug or body.title)
    if post.slug in {"media", "category", "tag", "feed", "sitemap"}:
        raise AppError("reserved_slug", "Choose another URL slug", 422)
    post.excerpt = body.excerpt.strip()
    parser = ArticleHTML()
    post.content = parser.finish(body.content)
    post.reading_minutes = reading_time(" ".join(parser.text))
    post.cover_image = body.cover_image
    post.cover_image_alt = body.cover_image_alt.strip()
    post.cover_image_title = body.cover_image_title.strip() if body.cover_image_title else None
    post.cover_image_caption = body.cover_image_caption.strip() if body.cover_image_caption else None
    post.cover_image_description = body.cover_image_description.strip() if body.cover_image_description else None
    post.author_name = body.author_name.strip()
    post.category = body.category.strip() if body.category else None
    post.tags = list(dict.fromkeys(tag.strip()[:120] for tag in body.tags if tag.strip()))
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
    post.robots_follow = body.robots_follow
    post.featured = body.featured
    post.related_ids = list(dict.fromkeys(str(value) for value in body.related_ids if value != post.id))
    post.editorial = body.editorial.model_dump()
    old_status = post.status
    post.status = "archived" if body.status == "deleted" else body.status
    if post.status == "published":
        publish(post, body.published_at)
        return
    if body.published_at:
        if body.published_at.tzinfo is None:
            raise AppError("invalid_publish_date", "Choose a publication date with a time zone", 422)
        post.editorial["draft_publication_at"] = body.published_at.isoformat()
    if post.status != "draft" or old_status == "published":
        post.scheduled_at = None
    elif post.scheduled_at:
        require_publishable(post)


def reading_time(text):
    return max(1, (len(text.split()) + 219) // 220)


def require_publishable(post):
    parser = ArticleHTML()
    parser.finish(post.content)
    if not "".join(parser.text).strip():
        raise AppError("empty_article", "Write some article content before publishing", 422)


def publish(post, date=None):
    require_publishable(post)
    if date is not None and (date.tzinfo is None or date > datetime.now(UTC)):
        raise AppError("invalid_publish_date", "Use a publication date in the past or schedule the article", 422)
    post.status = "published"
    post.published_at = date or post.published_at or datetime.now(UTC)
    post.scheduled_at = None
    if "draft_publication_at" in post.editorial:
        post.editorial = {key: value for key, value in post.editorial.items() if key != "draft_publication_at"}


def audit(db, actor, action, entity, entity_id, *, before=None, after=None):
    db.add(AuditLog(actor_id=actor.user_id, action=action, entity=entity, entity_id=str(entity_id),
                    before=before, after=after))


async def locked_post(db, post_id, *, include_deleted=False):
    post = await db.get(BlogPost, post_id, with_for_update=True)
    if not post or post.deleted_at and not include_deleted:
        raise AppError("not_found", "Blog post not found", 404)
    return post


async def commit_post(db, post):
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise AppError("slug_taken", "That blog URL is already in use", 409) from exc
    await db.refresh(post)
    return as_dict(post)


async def reserve_slug(db, post, old_slug=None):
    # All rename and create operations take the same transaction lock before checking redirects.
    await db.execute(select(func.pg_advisory_xact_lock(740298)))
    with db.no_autoflush:
        redirect = await db.get(BlogRedirect, post.slug)
    if redirect and redirect.post_id != post.id:
        raise AppError("slug_taken", "That URL is reserved by an existing redirect", 409)
    if redirect:
        await db.delete(redirect)
    if old_slug and old_slug != post.slug:
        db.add(BlogRedirect(slug=old_slug, post_id=post.id))


async def sync_post_links(db, post):
    ids = [uuid.UUID(value) for value in post.related_ids]
    if ids:
        known = set((await db.scalars(select(BlogPost.id).where(BlogPost.id.in_(ids)))).all())
        if known != set(ids):
            raise AppError("unknown_related_article", "A selected related article no longer exists", 422)
    groups = {"category": [post.category], "author": [post.author_name], "tag": post.tags}
    terms = []
    for kind, names in groups.items():
        for name in sorted({name for name in names if name}):
            row = await db.scalar(select(BlogTerm).where(BlogTerm.kind == kind, BlogTerm.name == name))
            if not row:
                slug = slugify(name)[:110].rstrip("-")
                if await db.scalar(select(BlogTerm.id).where(BlogTerm.kind == kind, BlogTerm.slug == slug)):
                    slug = f"{slug}-{uuid.uuid4().hex[:8]}"
                row = BlogTerm(id=uuid.uuid4(), kind=kind, name=name, slug=slug)
                db.add(row)
            terms.append(row.id)
    await db.flush()
    await db.execute(sql_delete(BlogPostTerm).where(BlogPostTerm.post_id == post.id))
    db.add_all(BlogPostTerm(post_id=post.id, term_id=term_id) for term_id in terms)


async def sync_post_media(db, post):
    images = {media_id(post.cover_image), media_id(post.og_image)} - {None}
    translations = post.editorial.get("translations", {})
    bodies = [post.content, *(value["content"] for value in translations.values() if value["title"] and value["content"])]
    for content in bodies:
        parser = ArticleHTML()
        parser.finish(content)
        images.update(parser.media_ids)
    await db.execute(sql_delete(BlogPostMedia).where(BlogPostMedia.post_id == post.id))
    if images:
        assets = (await db.scalars(select(BlogMediaAsset.id).where(BlogMediaAsset.id.in_(images)))).all()
        db.add_all(BlogPostMedia(post_id=post.id, media_id=asset) for asset in assets)


async def write_links(db, post):
    try:
        await sync_post_links(db, post)
        await sync_post_media(db, post)
    except IntegrityError as exc:
        await db.rollback()
        raise AppError("blog_conflict", "The article URL or its taxonomy is already in use", 409) from exc


async def add_revision(db: AsyncSession, post: BlogPost) -> None:
    db.add(BlogPostRevision(id=uuid.uuid4(), blog_id=post.id, author_name=post.author_name,
                            snapshot=as_dict(post)))


SUMMARY_FIELDS = (
    "title", "slug", "excerpt", "cover_image", "cover_image_alt", "category", "author_name", "status",
    "featured", "views", "published_at", "updated_at", "scheduled_at", "deleted_at",
)
SUMMARY_COLUMNS = load_only(*(getattr(BlogPost, key) for key in (*SUMMARY_FIELDS, "id", "reading_minutes")))


def summary(post):
    data = {key: getattr(post, key) for key in SUMMARY_FIELDS}
    data["id"] = str(post.id)
    data["reading_time"] = post.reading_minutes
    return data


def search_filter(query):
    pattern = "%" + query.strip().replace("!", "!!").replace("%", "!%").replace("_", "!_") + "%"
    return or_(*(column.ilike(pattern, escape="!") for column in
                 (BlogPost.title, BlogPost.slug, BlogPost.category, BlogPost.excerpt, BlogPost.author_name)))


LIVE = and_(BlogPost.status == "published", BlogPost.deleted_at.is_(None), BlogPost.published_at <= func.now())
STATES = {
    "published": LIVE,
    "scheduled": and_(BlogPost.deleted_at.is_(None), BlogPost.scheduled_at.is_not(None)),
    "draft": and_(BlogPost.deleted_at.is_(None), BlogPost.scheduled_at.is_(None), BlogPost.status == "draft"),
    "unpublished": and_(BlogPost.deleted_at.is_(None), BlogPost.status == "unpublished"),
    "archived": and_(BlogPost.deleted_at.is_(None), BlogPost.status == "archived"),
    "deleted": BlogPost.deleted_at.is_not(None),
}
SORT = {
    "updated": BlogPost.updated_at.desc(), "published": BlogPost.published_at.desc().nulls_last(),
    "title": func.lower(BlogPost.title), "scheduled": BlogPost.scheduled_at.asc().nulls_last(),
    "views": BlogPost.views.desc(),
}


@admin.get("")
async def list_admin(_: CurrentAdmin = Depends(permit("blogs.view")), db: AsyncSession = Depends(get_db),
                     page: int = Query(default=1, ge=1, le=10000), limit: int = Query(default=20, ge=1, le=100),
                     status: Literal["all", "draft", "published", "unpublished", "archived", "scheduled", "deleted"] = "all",
                     sort: Literal["updated", "published", "title", "scheduled", "views"] = "updated",
                     content_type: Literal["journal", "news"] | None = None,
                     q: str = Query(default="", max_length=200), category: str = Query(default="", max_length=120)):
    query = select(BlogPost)
    if status != "all":
        query = query.where(STATES[status])
    if q.strip():
        query = query.where(search_filter(q))
    if category:
        query = query.where(BlogPost.category == category)
    if content_type:
        query = query.where(func.coalesce(BlogPost.editorial["content_type"].astext, "journal") == content_type)
    total = await db.scalar(query.with_only_columns(func.count(BlogPost.id)))
    rows = (await db.scalars(query.options(SUMMARY_COLUMNS).order_by(SORT[sort], BlogPost.id)
                            .offset((page - 1) * limit).limit(limit))).all()
    stats = (await db.execute(select(
        func.count(BlogPost.id).filter(BlogPost.deleted_at.is_(None)).label("total"),
        func.coalesce(func.sum(BlogPost.views), 0).label("views"),
        *(func.count(BlogPost.id).filter(condition).label(name) for name, condition in STATES.items()),
    ))).mappings().one()
    return {"items": [summary(post) for post in rows], "total": total, "stats": dict(stats)}


def media_dict(row):
    return {"id": str(row.id), "file_name": row.file_name, "content_type": row.content_type,
            "size_bytes": row.size_bytes, "created_at": row.created_at.isoformat(), "url": media_url(row.id),
            "preview_url": f"/internal/admin/backend/blogs/media/{row.id}", "alt_text": row.alt_text,
            "caption": row.caption, "archived_at": row.archived_at}


@admin.get("/media")
async def list_media(_: CurrentAdmin = Depends(permit("blogs.view")), db: AsyncSession = Depends(get_db),
                     page: int = Query(default=1, ge=1, le=10000), limit: int = Query(default=48, ge=1, le=100),
                     q: str = Query(default="", max_length=200), archived: bool = False):
    query = select(BlogMediaAsset).where(
        BlogMediaAsset.archived_at.is_not(None) if archived else BlogMediaAsset.archived_at.is_(None))
    if q:
        query = query.where(BlogMediaAsset.file_name.icontains(q, autoescape=True))
    rows = (await db.scalars(query.order_by(BlogMediaAsset.created_at.desc(), BlogMediaAsset.id)
                            .offset((page - 1) * limit).limit(limit + 1))).all()
    return {"items": [media_dict(row) for row in rows[:limit]], "more": len(rows) > limit}


@admin.post("/media", status_code=201)
async def upload_media(file: UploadFile = File(...), actor: CurrentAdmin = Depends(permit("blogs.edit")),
                       db: AsyncSession = Depends(get_db)):
    await rate_limit(f"blog-media:{actor.user_id}", 30)
    data = await validated_image(file)
    try:
        data = await run_in_threadpool(prepare, data)
    except (OSError, ValueError, Image.DecompressionBombError) as exc:
        raise AppError("invalid_file", "Upload a valid image", 400) from exc
    asset_id = uuid.uuid4()
    key = f"site/blog/media/{asset_id}.webp"
    await run_in_threadpool(storage.put_bytes, key, data, "image/webp")
    row = BlogMediaAsset(id=asset_id, file_key=key, file_name=PurePath(file.filename or "image.webp").name[:300],
                         content_type="image/webp", size_bytes=len(data))
    db.add(row)
    audit(db, actor, "blog_media_uploaded", "blog_media", asset_id)
    try:
        await db.commit()
    except Exception:
        await db.rollback()
        await run_in_threadpool(storage.delete_key, key)
        raise
    await db.refresh(row)
    return media_dict(row)


class MediaInput(BaseModel):
    alt_text: str = Field(default="", max_length=300)
    caption: str = Field(default="", max_length=400)
    archived: bool = False


async def serve_media(asset, *, private=False):
    if not asset:
        raise AppError("not_found", "Media not found", 404)
    return Response(await run_in_threadpool(storage.get_bytes, asset.file_key), media_type=asset.content_type,
                    headers={"Cache-Control": "private, no-store" if private else "public, no-cache",
                             "X-Content-Type-Options": "nosniff"})


@admin.get("/media/{media_id}")
async def private_media(media_id: uuid.UUID, _: CurrentAdmin = Depends(permit("blogs.view")), db: AsyncSession = Depends(get_db)):
    return await serve_media(await db.get(BlogMediaAsset, media_id), private=True)


@admin.patch("/media/{media_id}")
async def update_media(media_id: uuid.UUID, body: MediaInput, actor: CurrentAdmin = Depends(permit("blogs.edit")),
                       db: AsyncSession = Depends(get_db)):
    row = await db.get(BlogMediaAsset, media_id, with_for_update=True)
    if not row:
        raise AppError("not_found", "Media not found", 404)
    row.alt_text, row.caption = body.alt_text.strip(), body.caption.strip()
    row.archived_at = datetime.now(UTC) if body.archived else None
    audit(db, actor, "blog_media_updated", "blog_media", row.id, after=body.model_dump())
    await db.commit()
    return media_dict(row)


@admin.get("/{post_id}")
async def get_admin_post(post_id: uuid.UUID, _: CurrentAdmin = Depends(permit("blogs.view")), db: AsyncSession = Depends(get_db)):
    post = await db.get(BlogPost, post_id)
    if not post:
        raise AppError("not_found", "Blog post not found", 404)
    return as_dict(post)


@admin.post("", status_code=201)
async def create(body: BlogInput, actor: CurrentAdmin = Depends(permit("blogs.create")), db: AsyncSession = Depends(get_db)):
    if body.status != "draft":
        await ensure(db, actor, "blogs.publish")
    post = BlogPost(id=uuid.uuid4())
    apply(post, body)
    await reserve_slug(db, post)
    db.add(post)
    await write_links(db, post)
    audit(db, actor, "blog_created", "blog_post", post.id, after={"slug": post.slug, "status": post.status})
    return await commit_post(db, post)


@admin.put("/{post_id}")
async def update(post_id: uuid.UUID, body: BlogInput, actor: CurrentAdmin = Depends(permit("blogs.edit")), db: AsyncSession = Depends(get_db)):
    post = await locked_post(db, post_id)
    if body.expected_updated_at and body.expected_updated_at != post.updated_at:
        raise AppError("stale_article", "This article changed elsewhere. Reload before saving.", 409)
    if body.status != post.status:  # going live or offline is publishing, whichever endpoint does it
        await ensure(db, actor, "blogs.publish")
    old_slug = post.slug if post.published_at else None
    await add_revision(db, post)
    apply(post, body)
    await reserve_slug(db, post, old_slug)
    await write_links(db, post)
    audit(db, actor, "blog_updated", "blog_post", post.id, after={"slug": post.slug, "status": post.status})
    return await commit_post(db, post)


class ScheduleInput(BaseModel):
    scheduled_at: datetime


@admin.patch("/{post_id}/schedule")
async def schedule(post_id: uuid.UUID, body: ScheduleInput, actor: CurrentAdmin = Depends(permit("blogs.publish")), db: AsyncSession = Depends(get_db)):
    post = await locked_post(db, post_id)
    if post.status == "published":
        raise AppError("invalid_status", "Unpublish the article before scheduling it", 422)
    when = body.scheduled_at
    if when.tzinfo is None or when <= datetime.now(UTC):
        raise AppError("invalid_schedule", "Choose a future publication time", 422)
    require_publishable(post)
    await add_revision(db, post)
    post.status, post.scheduled_at = "draft", when
    audit(db, actor, "blog_scheduled", "blog_post", post.id, after={"scheduled_at": when.isoformat()})
    return await commit_post(db, post)


@admin.patch("/{post_id}/unschedule")
async def unschedule(post_id: uuid.UUID, actor: CurrentAdmin = Depends(permit("blogs.publish")), db: AsyncSession = Depends(get_db)):
    post = await locked_post(db, post_id)
    await add_revision(db, post)
    post.scheduled_at = None
    audit(db, actor, "blog_unscheduled", "blog_post", post.id)
    return await commit_post(db, post)


BlogAction = Literal["publish", "unpublish", "archive", "restore", "delete"]
ACTION_PERMISSIONS = {"publish": "blogs.publish", "unpublish": "blogs.publish", "archive": "blogs.publish",
                      "restore": "blogs.delete", "delete": "blogs.delete"}


async def transition(db, actor, post, action):
    await add_revision(db, post)
    if action == "publish":
        planned = post.editorial.get("draft_publication_at")
        publish(post, datetime.fromisoformat(planned) if planned else None)
    elif action == "restore":
        if post.deleted_at:
            post.deleted_at = None
        elif post.status == "archived":
            post.status = "draft"
    elif action == "delete":
        post.deleted_at = datetime.now(UTC)
        post.scheduled_at = None
    else:
        post.status = "archived" if action == "archive" else "unpublished"
        post.scheduled_at = None
    audit(db, actor, f"blog_{action}", "blog_post", post.id)


class BulkInput(BaseModel):
    ids: list[uuid.UUID] = Field(min_length=1, max_length=100)
    action: BlogAction


@admin.post("/bulk")
async def bulk(body: BulkInput, actor: CurrentAdmin = Depends(permit("blogs.view")), db: AsyncSession = Depends(get_db)):
    await ensure(db, actor, ACTION_PERMISSIONS[body.action])
    ids = sorted(set(body.ids))
    for post_id in ids:
        post = await locked_post(db, post_id, include_deleted=body.action == "restore")
        await transition(db, actor, post, body.action)
    await db.commit()
    return {"updated": len(ids)}


@admin.patch("/{post_id}/status/{action}")
async def status(post_id: uuid.UUID, action: BlogAction, actor: CurrentAdmin = Depends(permit("blogs.view")), db: AsyncSession = Depends(get_db)):
    await ensure(db, actor, ACTION_PERMISSIONS[action])
    post = await locked_post(db, post_id, include_deleted=action == "restore")
    await transition(db, actor, post, action)
    return await commit_post(db, post)


@admin.delete("/{post_id}")
async def delete(post_id: uuid.UUID, actor: CurrentAdmin = Depends(permit("blogs.delete")), db: AsyncSession = Depends(get_db)):
    return await status(post_id, "delete", actor, db)


@admin.patch("/{post_id}/restore")
async def restore(post_id: uuid.UUID, actor: CurrentAdmin = Depends(permit("blogs.delete")), db: AsyncSession = Depends(get_db)):
    return await status(post_id, "restore", actor, db)


@admin.post("/{post_id}/duplicate", status_code=201)
async def duplicate(post_id: uuid.UUID, actor: CurrentAdmin = Depends(permit("blogs.create")), db: AsyncSession = Depends(get_db)):
    post = await locked_post(db, post_id)
    data = as_dict(post)
    data.update(title=f"{post.title[:228]} (copy)", slug=f"{post.slug[:205]}-copy-{uuid.uuid4().hex[:8]}",
                status="draft", featured=False, published_at=None)
    return await create(BlogInput.model_validate(data), actor, db)


class ReviewInput(BaseModel):
    status: Literal["draft", "in_review", "changes_requested", "approved"]
    note: str | None = Field(default=None, max_length=3000)


@admin.patch("/{post_id}/review")
async def review(post_id: uuid.UUID, body: ReviewInput, actor: CurrentAdmin = Depends(permit("blogs.publish")), db: AsyncSession = Depends(get_db)):
    post = await locked_post(db, post_id)
    post.review_status, post.review_note = body.status, body.note
    audit(db, actor, "blog_reviewed", "blog_post", post.id, after=body.model_dump())
    return await commit_post(db, post)


@admin.get("/{post_id}/revisions")
async def revisions(post_id: uuid.UUID, _: CurrentAdmin = Depends(permit("blogs.view")), db: AsyncSession = Depends(get_db)):
    rows = (await db.scalars(select(BlogPostRevision).where(BlogPostRevision.blog_id == post_id)
                            .order_by(BlogPostRevision.created_at.desc()).limit(50))).all()
    return [{"id": str(row.id), "title": row.snapshot.get("title", "Untitled article"),
             "created_at": row.created_at.isoformat(), "author_name": row.author_name} for row in rows]


async def get_revision(db, post_id, revision_id):
    revision = await db.get(BlogPostRevision, revision_id)
    if not revision or revision.blog_id != post_id:
        raise AppError("not_found", "Revision not found", 404)
    return revision


@admin.get("/{post_id}/revisions/{left_id}/compare/{right_id}")
async def compare(post_id: uuid.UUID, left_id: uuid.UUID, right_id: uuid.UUID,
                  _: CurrentAdmin = Depends(permit("blogs.view")), db: AsyncSession = Depends(get_db)):
    left = (await get_revision(db, post_id, left_id)).snapshot
    right = (await get_revision(db, post_id, right_id)).snapshot
    return {key: {"before": left.get(key), "after": right.get(key)} for key in left.keys() | right.keys()
            if left.get(key) != right.get(key)}


@admin.post("/{post_id}/revisions/{revision_id}/restore")
async def restore_revision(post_id: uuid.UUID, revision_id: uuid.UUID, actor: CurrentAdmin = Depends(permit("blogs.edit")),
                           db: AsyncSession = Depends(get_db)):
    post = await locked_post(db, post_id)
    revision = await get_revision(db, post_id, revision_id)
    body = BlogInput.model_validate({**revision.snapshot, "status": post.status, "published_at": post.published_at})
    return await update(post_id, body, actor, db)

class SettingsInput(BaseModel):
    heading: str = Field(default="Ideas for better product imagery", min_length=1, max_length=200)
    description: str = Field(default="Practical notes on apparel photography, styling and building a stronger visual brand.", max_length=600)
    seo_title: str = Field(default="", max_length=240)
    seo_description: str = Field(default="", max_length=320)
    social_image: str = Field(default="", max_length=1000)
    per_page: int = Field(default=12, ge=3, le=48)
    cta_heading: str = Field(default="Create your next fashion campaign", max_length=200)
    cta_description: str = Field(default="Turn apparel photos into on-model product imagery with AI.", max_length=500)
    cta_button: str = Field(default="Explore the studio", max_length=100)
    cta_url: str = Field(default="/shoot", max_length=1000)
    show_featured: bool = True
    show_related: bool = True
    show_author: bool = True
    show_reading_time: bool = True
    show_toc: bool = True

    @field_validator("social_image", "cta_url")
    @classmethod
    def check_url(cls, value, info):
        value = value.strip()
        if value and not safe_url(value):
            raise ValueError("Enter a valid URL")
        return normalize_media(value) if info.field_name == "social_image" else value


async def blog_settings(db):
    row = await db.get(BlogSettings, 1)
    return SettingsInput.model_validate(row.config if row else {})


@admin.get("/configuration/settings")
async def get_settings(_: CurrentAdmin = Depends(permit("blogs.view")), db: AsyncSession = Depends(get_db)):
    return await blog_settings(db)


@admin.put("/configuration/settings")
async def save_settings(body: SettingsInput, actor: CurrentAdmin = Depends(permit("blogs.configure")), db: AsyncSession = Depends(get_db)):
    config = body.model_dump()
    query = insert(BlogSettings).values(id=1, config=config)
    await db.execute(query.on_conflict_do_update(index_elements=[BlogSettings.id], set_={"config": config}))
    audit(db, actor, "blog_settings_updated", "blog_settings", 1, after=config)
    await db.commit()
    return body


TermKind = Literal["category", "tag", "author"]


class TermInput(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    slug: str = Field(default="", max_length=120)
    description: str = Field(default="", max_length=2000)
    image: str | None = Field(default=None, max_length=1000)

    @field_validator("name")
    @classmethod
    def require_name(cls, value):
        if not value.strip():
            raise ValueError("Enter a name")
        return value.strip()

    @field_validator("image")
    @classmethod
    def check_image(cls, value):
        if value and not safe_url(value.strip()):
            raise ValueError("Enter a valid image URL")
        return normalize_media(value.strip()) if value else None


def term_dict(row):
    return {"id": str(row.id), "kind": row.kind, "name": row.name, "slug": row.slug,
            "description": row.description, "image": row.image}


async def terms_for(db, kind):
    return (await db.scalars(select(BlogTerm).where(BlogTerm.kind == kind).order_by(BlogTerm.name))).all()


@admin.get("/catalog/{kind}")
async def list_terms(kind: TermKind, _: CurrentAdmin = Depends(permit("blogs.view")), db: AsyncSession = Depends(get_db)):
    return [term_dict(row) for row in await terms_for(db, kind)]


def term_usage(row):
    column = {"category": BlogPost.category, "author": BlogPost.author_name, "tag": BlogPost.tags}[row.kind]
    match = column.contains([row.name]) if row.kind == "tag" else column == row.name
    return column, match


async def save_term(db, actor, row, body):
    values = body.model_dump()
    if row.kind == "author" and len(body.name) > 100:
        raise AppError("invalid_author_name", "Author names can contain up to 100 characters", 422)
    values["slug"] = slugify(body.slug or body.name)[:120].rstrip("-")
    if row.name and row.name != body.name:
        column, match = term_usage(row)
        if row.kind == "tag":
            posts = (await db.scalars(select(BlogPost).where(match).order_by(BlogPost.id).with_for_update())).all()
            for post in posts:
                post.tags = list(dict.fromkeys(body.name if tag == row.name else tag for tag in post.tags))
        else:
            await db.execute(sql_update(BlogPost).where(match).values({column: body.name}))
    for key, value in values.items():
        setattr(row, key, value)
    audit(db, actor, "blog_term_saved", "blog_term", row.id, after=values)
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise AppError("term_exists", "That name or URL is already in use", 409) from exc
    return term_dict(row)


@admin.post("/catalog/{kind}", status_code=201)
async def create_term(kind: TermKind, body: TermInput, actor: CurrentAdmin = Depends(permit("blogs.configure")), db: AsyncSession = Depends(get_db)):
    row = BlogTerm(id=uuid.uuid4(), kind=kind)
    db.add(row)
    return await save_term(db, actor, row, body)


async def get_term(db, kind, term_id):
    row = await db.get(BlogTerm, term_id, with_for_update=True)
    if not row or row.kind != kind:
        raise AppError("not_found", "Entry not found", 404)
    return row


@admin.put("/catalog/{kind}/{term_id}")
async def update_term(kind: TermKind, term_id: uuid.UUID, body: TermInput, actor: CurrentAdmin = Depends(permit("blogs.configure")),
                      db: AsyncSession = Depends(get_db)):
    return await save_term(db, actor, await get_term(db, kind, term_id), body)


@admin.delete("/catalog/{kind}/{term_id}")
async def delete_term(kind: TermKind, term_id: uuid.UUID, actor: CurrentAdmin = Depends(permit("blogs.configure")), db: AsyncSession = Depends(get_db)):
    row = await get_term(db, kind, term_id)
    _, match = term_usage(row)
    if await db.scalar(select(BlogPost.id).where(match).limit(1)):
        raise AppError("term_in_use", "Remove this entry from its articles before deleting it", 409)
    await db.delete(row)
    audit(db, actor, "blog_term_deleted", "blog_term", row.id)
    await db.commit()
    return {"deleted": True}


class RedirectInput(BaseModel):
    slug: str = Field(min_length=1, max_length=220)
    post_id: uuid.UUID


@admin.get("/configuration/redirects")
async def list_redirects(_: CurrentAdmin = Depends(permit("blogs.view")), db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(select(BlogRedirect.slug, BlogPost.slug, BlogPost.id)
                             .join(BlogPost, BlogPost.id == BlogRedirect.post_id).order_by(BlogRedirect.slug))).all()
    return [{"slug": slug, "target": target, "post_id": str(post_id)} for slug, target, post_id in rows]


@admin.put("/configuration/redirects")
async def save_redirect(body: RedirectInput, actor: CurrentAdmin = Depends(permit("blogs.configure")), db: AsyncSession = Depends(get_db)):
    post = await locked_post(db, body.post_id)
    await db.execute(select(func.pg_advisory_xact_lock(740298)))
    slug = slugify(body.slug)
    if slug in {"media", "category", "tag", "feed", "sitemap"} or await db.scalar(select(BlogPost.id).where(BlogPost.slug == slug)):
        raise AppError("slug_taken", "That URL is already in use", 409)
    row = await db.get(BlogRedirect, slug)
    if row:
        row.post_id = post.id
    else:
        db.add(BlogRedirect(slug=slug, post_id=post.id))
    audit(db, actor, "blog_redirect_saved", "blog_redirect", slug, after={"post_id": str(post.id)})
    await db.commit()
    return {"slug": slug, "target": post.slug}


@admin.delete("/configuration/redirects/{slug}")
async def delete_redirect(slug: str, actor: CurrentAdmin = Depends(permit("blogs.configure")), db: AsyncSession = Depends(get_db)):
    row = await db.get(BlogRedirect, slug, with_for_update=True)
    if not row:
        raise AppError("not_found", "Redirect not found", 404)
    await db.delete(row)
    audit(db, actor, "blog_redirect_deleted", "blog_redirect", slug)
    await db.commit()
    return {"deleted": True}


@public.get("/feed")
async def feed(db: AsyncSession = Depends(get_db), q: str = Query(default="", max_length=200),
               page: int = Query(default=1, ge=1, le=10000),
               kind: Literal["category", "tag"] | None = None, slug: str = Query(default="", max_length=120)):
    config = await blog_settings(db)
    live_terms = select(BlogPostTerm.term_id).join(BlogPost, BlogPost.id == BlogPostTerm.post_id).where(LIVE)
    categories = (await db.scalars(select(BlogTerm).where(BlogTerm.kind == "category", BlogTerm.id.in_(live_terms))
                                  .order_by(BlogTerm.name))).all()
    query = select(BlogPost).where(LIVE)
    current_term = None
    if kind and slug:
        current_term = await db.scalar(select(BlogTerm).where(BlogTerm.kind == kind, BlogTerm.slug == slug))
        if not current_term or not await db.scalar(live_terms.where(BlogPostTerm.term_id == current_term.id).limit(1)):
            raise AppError("not_found", "Blog filter not found", 404)
        query = query.where(BlogPost.id.in_(select(BlogPostTerm.post_id).where(BlogPostTerm.term_id == current_term.id)))
    if q.strip():
        query = query.where(search_filter(q))
    total = await db.scalar(query.with_only_columns(func.count(BlogPost.id)))
    rows = (await db.scalars(query.options(SUMMARY_COLUMNS).order_by(BlogPost.published_at.desc(), BlogPost.id)
                            .offset((page - 1) * config.per_page).limit(config.per_page))).all()
    featured = []
    if config.show_featured and not kind and not q.strip() and page == 1:
        featured = (await db.scalars(query.options(SUMMARY_COLUMNS).where(BlogPost.featured.is_(True))
                                     .order_by(BlogPost.published_at.desc(), BlogPost.id).limit(3))).all()
    return {"items": [summary(row) for row in rows], "total": total, "settings": config,
            "categories": [term_dict(row) for row in categories],
            "featured": [summary(row) for row in featured], "term": term_dict(current_term) if current_term else None}


@public.get("")
async def list_public(db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(select(BlogPost.id, BlogPost.title, BlogPost.slug, BlogPost.excerpt,
                                   BlogPost.cover_image, BlogPost.category, BlogPost.published_at)
                             .where(LIVE).order_by(BlogPost.published_at.desc(), BlogPost.id))).mappings().all()
    return [dict(row) for row in rows]


@public.get("/sitemap")
async def sitemap(db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(select(BlogPost.slug, BlogPost.updated_at, BlogPost.canonical_url)
                             .where(LIVE, BlogPost.robots_index.is_(True))
                             .order_by(BlogPost.published_at.desc()).limit(49_999))).all()
    return [{"slug": slug, "updated_at": updated_at, "canonical_url": canonical}
            for slug, updated_at, canonical in rows]


@public.get("/media/{asset_id}")
async def public_media(asset_id: uuid.UUID, request: Request, db: AsyncSession = Depends(get_db)):
    used = await db.scalar(select(BlogPostMedia.post_id).join(BlogPost, BlogPost.id == BlogPostMedia.post_id)
                           .where(BlogPostMedia.media_id == asset_id, LIVE).limit(1))
    if not used:
        config = await blog_settings(db)
        used = media_id(config.social_image) == asset_id
        if not used and config.show_author:
            path = media_url(asset_id)
            used = await db.scalar(select(BlogPostTerm.post_id).join(BlogPost, BlogPost.id == BlogPostTerm.post_id)
                                   .join(BlogTerm, BlogTerm.id == BlogPostTerm.term_id)
                                   .where(LIVE, BlogTerm.kind == "author", BlogTerm.image == path).limit(1))
        if not used:
            raise AppError("not_found", "Media not found", 404)
    asset = await db.get(BlogMediaAsset, asset_id)
    if not asset:
        raise AppError("not_found", "Media not found", 404)
    etag = f'"{asset.id}"'
    headers = {"ETag": etag, "Cache-Control": "public, no-cache"}
    if etag in (tag.strip().removeprefix("W/") for tag in request.headers.get("if-none-match", "").split(",")):
        return Response(status_code=304, headers=headers)
    response = await serve_media(asset)
    response.headers.update(headers)
    return response


@public.get("/{slug}")
async def detail(slug: str, db: AsyncSession = Depends(get_db), lang: Literal["es", "fr", "it", "de", "ar"] | None = None):
    post = await db.scalar(select(BlogPost).where(BlogPost.slug == slug, LIVE))
    if not post:
        canonical_slug = await db.scalar(select(BlogPost.slug).join(BlogRedirect, BlogRedirect.post_id == BlogPost.id)
                                         .where(BlogRedirect.slug == slug, LIVE))
        if canonical_slug:
            return {"redirect": canonical_slug}
        raise AppError("not_found", "Blog post not found", 404)
    data = as_dict(post, public_view=True)
    translations = data["editorial"].get("translations", {})
    data["languages"] = [key for key, value in translations.items() if value.get("title") and value.get("content")]
    data["editorial"] = Editorial.model_validate(data["editorial"]).model_dump(exclude={"translations"})
    if lang in data["languages"]:
        data.update({key: value for key, value in translations[lang].items() if value})
        parser = ArticleHTML(headings=True)
        data["content"] = parser.finish(data["content"])
        data["toc"] = parser.toc
        data["reading_time"] = reading_time(" ".join(parser.text))
        data["language"] = lang
    else:
        data["language"] = "en"
    for private_key in ("review_note", "review_status", "related_ids", "draft_publication_at"):
        data.pop(private_key)
    config = await blog_settings(db)
    terms = (await db.scalars(select(BlogTerm).join(BlogPostTerm, BlogPostTerm.term_id == BlogTerm.id)
                              .where(BlogPostTerm.post_id == post.id))).all()
    data["settings"] = config
    data["category_term"] = next((term_dict(term) for term in terms if term.kind == "category"), None)
    data["author"] = next((term_dict(term) for term in terms if term.kind == "author"), None) if config.show_author else None
    data["tag_terms"] = [term_dict(term) for term in terms if term.kind == "tag"]
    related = []
    if config.show_related:
        query = select(BlogPost).where(LIVE, BlogPost.id != post.id)
        if post.related_ids:
            ids = [uuid.UUID(value) for value in post.related_ids]
            query = query.where(BlogPost.id.in_(ids)).order_by(case({value: index for index, value in enumerate(ids)}, value=BlogPost.id))
        else:
            query = query.order_by(case((BlogPost.category == post.category, 0), else_=1), BlogPost.published_at.desc())
        related = (await db.scalars(query.options(SUMMARY_COLUMNS).limit(3))).all()
    data["related"] = [summary(row) for row in related]
    return data


@public.post("/{slug}/views", status_code=204)
async def count_view(slug: str, request: Request, db: AsyncSession = Depends(get_db)):
    address = request.client.host if request.client else "unknown"
    await rate_limit(f"blog-view-ip:{address}", 180)
    await db.execute(sql_update(BlogPost).where(BlogPost.slug == slug, LIVE)
                     .values(views=BlogPost.views + 1, updated_at=BlogPost.updated_at))
    await db.commit()
    return Response(status_code=204)
