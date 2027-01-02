"""SQLAlchemy models. Postgres is the source of truth; every customer table carries workspace_id."""

import uuid
from datetime import datetime
from decimal import Decimal

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

EMBEDDING_DIM = 64  # colour/print signature size used by the built-in QA; raise when you add a learned embedder


class Base(DeclarativeBase):
    pass


class LearningSettings(Base):
    """Application-wide administrator intent; enabling this does not imply a learning worker is running."""

    __tablename__ = "learning_settings"
    __table_args__ = (
        CheckConstraint("id = 1", name="ck_learning_settings_singleton"),
        CheckConstraint("revision >= 1", name="ck_learning_settings_revision"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    enabled: Mapped[bool] = mapped_column(Boolean, server_default="false", nullable=False)
    revision: Mapped[int] = mapped_column(Integer, server_default="1", nullable=False)
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    worker_heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    worker_revision: Mapped[int | None] = mapped_column(Integer)


class AuthPageSettings(Base):
    """Picture beside the login and sign-up forms (app.modules.admin.appearance). NULL published = bundled default."""

    __tablename__ = "auth_page_settings"
    __table_args__ = (CheckConstraint("id = 1", name="ck_auth_page_settings_singleton"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    published: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True))
    draft: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True))
    revision: Mapped[int] = mapped_column(Integer, server_default="1", nullable=False)
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class StyleLibraryEntry(Base):
    __tablename__ = "style_library_entries"
    id: Mapped[str] = mapped_column(String(100), primary_key=True)
    metadata_json: Mapped[dict] = mapped_column(JSONB, nullable=False)
    photo_key: Mapped[str | None] = mapped_column(String(500))
    retired: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false", nullable=False)


def uuid_pk() -> Mapped[uuid.UUID]:
    return mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)


def created_at_col() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class BlogPost(Base):
    __tablename__ = "blog_posts"
    __table_args__ = (UniqueConstraint("slug", name="uq_blog_posts_slug"),)
    id: Mapped[uuid.UUID] = uuid_pk()
    title: Mapped[str] = mapped_column(String(240), nullable=False, default="")
    slug: Mapped[str] = mapped_column(String(240), nullable=False)
    excerpt: Mapped[str] = mapped_column(Text, nullable=False, default="")
    content: Mapped[str] = mapped_column(Text, nullable=False, default="")
    cover_image: Mapped[str | None] = mapped_column(String(1000))
    category: Mapped[str | None] = mapped_column(String(120))
    tags: Mapped[list] = mapped_column(JSONB, nullable=False, default=list, server_default="[]")
    seo_title: Mapped[str | None] = mapped_column(String(240))
    seo_description: Mapped[str | None] = mapped_column(String(320))
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="draft", server_default="draft")
    author_name: Mapped[str] = mapped_column(String(100), nullable=False, default="ShowPic", server_default="ShowPic")
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    scheduled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cover_image_alt: Mapped[str] = mapped_column(String(300), nullable=False, default="", server_default="")
    cover_image_title: Mapped[str | None] = mapped_column(String(240))
    cover_image_caption: Mapped[str | None] = mapped_column(Text)
    cover_image_description: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = created_at_col()
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
    ai_summary: Mapped[str | None] = mapped_column(Text)
    key_takeaways: Mapped[list] = mapped_column(JSONB, nullable=False, default=list, server_default="[]")
    faq: Mapped[list] = mapped_column(JSONB, nullable=False, default=list, server_default="[]")
    callouts: Mapped[list] = mapped_column(JSONB, nullable=False, default=list, server_default="[]")
    focus_keyword: Mapped[str | None] = mapped_column(String(120))
    secondary_keywords: Mapped[list] = mapped_column(JSONB, nullable=False, default=list, server_default="[]")
    canonical_url: Mapped[str | None] = mapped_column(String(1000))
    robots_index: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="true")
    og_title: Mapped[str | None] = mapped_column(String(240))
    og_description: Mapped[str | None] = mapped_column(String(320))
    og_image: Mapped[str | None] = mapped_column(String(1000))
    twitter_card: Mapped[str | None] = mapped_column(String(40))
    breadcrumb_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="true")
    robots_follow: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="true")
    featured: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    views: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0, server_default="0")
    reading_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    related_ids: Mapped[list] = mapped_column(JSONB, nullable=False, default=list, server_default="[]")
    editorial: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict, server_default="{}")
    review_status: Mapped[str] = mapped_column(String(24), nullable=False, default="draft", server_default="draft")
    review_note: Mapped[str | None] = mapped_column(Text)


class BlogPostRevision(Base):
    __tablename__ = "blog_post_revisions"
    id: Mapped[uuid.UUID] = uuid_pk()
    blog_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("blog_posts.id", ondelete="CASCADE"), nullable=False, index=True)
    author_name: Mapped[str] = mapped_column(String(100), nullable=False, default="ShowPic", server_default="ShowPic")
    snapshot: Mapped[dict] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = created_at_col()


class BlogMediaAsset(Base):
    __tablename__ = "blog_media_assets"
    id: Mapped[uuid.UUID] = uuid_pk()
    file_key: Mapped[str] = mapped_column(String(500), nullable=False, unique=True)
    file_name: Mapped[str] = mapped_column(String(300), nullable=False)
    content_type: Mapped[str] = mapped_column(String(100), nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    created_at: Mapped[datetime] = created_at_col()
    alt_text: Mapped[str] = mapped_column(String(300), nullable=False, default="", server_default="")
    caption: Mapped[str] = mapped_column(String(400), nullable=False, default="", server_default="")
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class BlogTerm(Base):
    __tablename__ = "blog_terms"
    __table_args__ = (UniqueConstraint("kind", "slug"), UniqueConstraint("kind", "name"))
    id: Mapped[uuid.UUID] = uuid_pk()
    kind: Mapped[str] = mapped_column(String(12), nullable=False)
    slug: Mapped[str] = mapped_column(String(120), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    image: Mapped[str | None] = mapped_column(String(1000))


class BlogPostMedia(Base):
    __tablename__ = "blog_post_media"
    post_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("blog_posts.id", ondelete="CASCADE"), primary_key=True)
    media_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("blog_media_assets.id", ondelete="RESTRICT"), primary_key=True, index=True)


class BlogSettings(Base):
    __tablename__ = "blog_settings"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    config: Mapped[dict] = mapped_column(JSONB, nullable=False)


class BlogPostTerm(Base):
    __tablename__ = "blog_post_terms"
    post_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("blog_posts.id", ondelete="CASCADE"), primary_key=True)
    term_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("blog_terms.id", ondelete="RESTRICT"), primary_key=True, index=True)


class BlogRedirect(Base):
    __tablename__ = "blog_redirects"
    slug: Mapped[str] = mapped_column(String(240), primary_key=True)
    post_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("blog_posts.id", ondelete="CASCADE"), nullable=False, index=True)


class User(Base):
    __tablename__ = "users"
    id: Mapped[uuid.UUID] = uuid_pk()
    email: Mapped[str] = mapped_column(String(320), unique=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(200), nullable=False)
    site_role: Mapped[str] = mapped_column(String(20), default="user", server_default="user", nullable=False)
    name: Mapped[str | None] = mapped_column(String(200))
    locale: Mapped[str] = mapped_column(String(10), default="en", nullable=False)
    country: Mapped[str | None] = mapped_column(String(2))
    avatar_url: Mapped[str | None] = mapped_column(String(1000))
    email_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # NULL = never proven
    # active | restricted | suspended | blocked. Read it with app.security.accounts.status_of: an expiry may have passed
    account_status: Mapped[str] = mapped_column(String(12), default="active", server_default="active", nullable=False)
    status_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    restricted_features: Mapped[list] = mapped_column(JSONB, default=list, server_default="[]", nullable=False)
    permissions_revision: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_active_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = created_at_col()
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), onupdate=func.now())


class UserIdentity(Base):
    """An external sign-in (Google) that opens a user's account. Its own table: signing in with a password never reads it."""

    __tablename__ = "user_identities"
    __table_args__ = (UniqueConstraint("provider", "subject", name="uq_user_identities_subject"),)
    id: Mapped[uuid.UUID] = uuid_pk()
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    provider: Mapped[str] = mapped_column(String(20), nullable=False)
    subject: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = created_at_col()


class Workspace(Base):
    __tablename__ = "workspaces"
    id: Mapped[uuid.UUID] = uuid_pk()
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    plan: Mapped[str] = mapped_column(String(30), default="free", nullable=False)
    region: Mapped[str] = mapped_column(String(20), default="us", nullable=False)
    # Opt-in to using this workspace's generated images to improve ShowPic's models (the dataset views require it).
    # Off by default; the owner changes it in Settings (PATCH /v1/workspace/ml-consent), every change is audit-logged.
    ml_consent: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false", nullable=False)
    ml_consent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # when given; NULL while off
    consent_policy_version: Mapped[str | None] = mapped_column(String(40))  # text agreed to; NULL while off
    created_at: Mapped[datetime] = created_at_col()


class Member(Base):
    __tablename__ = "members"
    __table_args__ = (UniqueConstraint("workspace_id", "user_id"),)
    id: Mapped[uuid.UUID] = uuid_pk()
    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    role: Mapped[str] = mapped_column(String(20), default="owner", nullable=False)  # owner | admin | member
    created_at: Mapped[datetime] = created_at_col()


class BrandModel(Base):
    """The consistent face of a brand."""

    __tablename__ = "brand_models"
    id: Mapped[uuid.UUID] = uuid_pk()
    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    reference_keys: Mapped[list] = mapped_column(JSONB, default=list, nullable=False)
    attributes: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    # Required when references show a real person: record of their consent
    consent_confirmed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # Curated house models owned by the system workspace and visible to every workspace (read-only to brands)
    is_house: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false", nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    created_at: Mapped[datetime] = created_at_col()


class SubscriptionSettings(Base):
    """Free trial and popup configuration (app.modules.subscriptions.config). NULL published = the defaults."""

    __tablename__ = "subscription_settings"
    __table_args__ = (CheckConstraint("id = 1", name="ck_subscription_settings_singleton"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    published: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True))
    draft: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True))
    revision: Mapped[int] = mapped_column(Integer, server_default="1", nullable=False)
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class WorkspaceTrial(Base):
    """One free trial, written with the account and never changed. No row = an account older than trials."""

    __tablename__ = "workspace_trials"
    __table_args__ = (
        CheckConstraint("ends_at > started_at", name="ck_workspace_trials_dates"),
        CheckConstraint("credits_granted >= 0", name="ck_workspace_trials_credits"),
    )
    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), primary_key=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True, nullable=False)
    credits_granted: Mapped[int] = mapped_column(Integer, nullable=False)


class PopupEvent(Base):
    """What people did with the subscription popup. `session` is a hash that names one login."""

    __tablename__ = "popup_events"
    __table_args__ = (
        CheckConstraint("kind IN ('impression', 'pro', 'trial', 'dismiss', 'converted')", name="ck_popup_events_kind"),
        Index("ix_popup_events_user", "user_id", "kind", "created_at"),
        Index("ix_popup_events_workspace", "workspace_id"),
        Index("ix_popup_events_created_at", "created_at"),
    )
    id: Mapped[uuid.UUID] = uuid_pk()
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    state: Mapped[str | None] = mapped_column(String(20))
    device: Mapped[str | None] = mapped_column(String(10))
    session: Mapped[str | None] = mapped_column(String(40))
    created_at: Mapped[datetime] = created_at_col()


class Preset(Base):
    __tablename__ = "presets"
    id: Mapped[uuid.UUID] = uuid_pk()
    slug: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    kind: Mapped[str] = mapped_column(String(30), nullable=False)  # studio | lifestyle | flatlay
    prompt_template: Mapped[str] = mapped_column(Text, nullable=False)
    params: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    model_route: Mapped[str] = mapped_column(String(30), default="final", nullable=False)
    credits_per_image: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = created_at_col()


class Apparel(Base):
    __tablename__ = "garments"
    __table_args__ = (
        Index("ix_garments_ws_created", "workspace_id", "created_at"),
        Index(
            "ix_garments_signature",
            "signature",
            postgresql_using="hnsw",
            postgresql_ops={"signature": "vector_cosine_ops"},
        ),
    )
    id: Mapped[uuid.UUID] = uuid_pk()
    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    category: Mapped[str] = mapped_column(String(50), default="top", nullable=False)
    # source_keys: front first, then back / detail shots
    source_keys: Mapped[list] = mapped_column(JSONB, default=list, nullable=False)
    clean_key: Mapped[str | None] = mapped_column(String(500))
    Apparel_json: Mapped[dict] = mapped_column("garment_json", JSONB, default=dict, nullable=False)
    # The brand confirms what we read; confirmed attributes become must-keep constraints
    confirmed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), default="uploaded", nullable=False
    )  # UPLOADED|SCANNING|CLASSIFYING|ANALYSING|QUALITY_CHECK|VERIFIED|REJECTED|NEEDS_REVIEW|FAILED
    input_quality: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    signature: Mapped[list[float] | None] = mapped_column(Vector(EMBEDDING_DIM))
    created_at: Mapped[datetime] = created_at_col()


class Shoot(Base):
    __tablename__ = "shoots"
    __table_args__ = (
        UniqueConstraint("workspace_id", "idempotency_key", name="uq_shoots_ws_idem"),
        Index("ix_shoots_ws_created", "workspace_id", "created_at"),
        Index("ix_shoots_status_heartbeat", "status", "heartbeat_at"),
        Index("ix_shoot_tool_history", "workspace_id", "tool", "created_at", "id"),  # created by migration 0007
    )
    id: Mapped[uuid.UUID] = uuid_pk()
    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False)
    Apparel_id: Mapped[uuid.UUID | None] = mapped_column("garment_id", ForeignKey("garments.id", ondelete="CASCADE"))
    tool: Mapped[str] = mapped_column(String(40), default="photoshoot", server_default="photoshoot")
    params: Mapped[dict] = mapped_column(JSONB, default=dict, server_default="{}")
    source_keys: Mapped[list] = mapped_column(JSONB, default=list, server_default="[]")
    brand_model_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("brand_models.id", ondelete="SET NULL"))
    preset_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("presets.id"), nullable=False)
    # Snapshot of the preset at creation, so later preset edits never change a running shoot
    preset_snapshot: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    num_images: Mapped[int] = mapped_column(Integer, nullable=False)
    # queued | processing | done | failed  (finalized_at set once unkept credits are released)
    status: Mapped[str] = mapped_column(String(20), default="queued", nullable=False)
    priority: Mapped[str] = mapped_column(String(20), default="realtime", nullable=False)
    # realistic = our pre-written photographic prompt; custom = the brand's own scene description
    prompt_mode: Mapped[str] = mapped_column(
        String(20), default="realistic", server_default="realistic", nullable=False
    )
    custom_prompt: Mapped[str | None] = mapped_column(Text)
    # outfit styling + model appearance chosen for the shoot (see app.ai.prompts look options)
    look: Mapped[dict] = mapped_column(JSONB, default=dict, server_default="{}", nullable=False)
    # per-shoot reference photos: [{"key", "role": model|outfit|pose, "clean_key"}] (clean_key set by the worker)
    references: Mapped[list] = mapped_column(JSONB, default=list, server_default="[]", nullable=False)
    # inspiration = similar look, new face; same_person = keep the person's identity (consent confirmed at creation)
    model_ref_mode: Mapped[str] = mapped_column(
        String(20), default="inspiration", server_default="inspiration", nullable=False
    )
    idempotency_key: Mapped[str] = mapped_column(String(200), nullable=False)
    credits_held: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    error: Mapped[str | None] = mapped_column(Text)
    attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finalized_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = created_at_col()
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class Output(Base):
    __tablename__ = "outputs"
    __table_args__ = (
        Index("ix_outputs_shoot", "shoot_id", "position"),
        Index(
            "ix_outputs_signature",
            "signature",
            postgresql_using="hnsw",
            postgresql_ops={"signature": "vector_cosine_ops"},
        ),
        Index("ix_outputs_image_sha256", "image_sha256"),
        Index("ix_outputs_image_phash", "image_phash"),
    )
    id: Mapped[uuid.UUID] = uuid_pk()
    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False)
    shoot_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("shoots.id", ondelete="CASCADE"), nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    # pending | generating | ready | needs_review | failed
    status: Mapped[str] = mapped_column(String(20), default="pending", nullable=False)
    image_key: Mapped[str | None] = mapped_column(String(500))
    qa_score: Mapped[float | None] = mapped_column(Numeric(5, 4))
    qa_details: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    signature: Mapped[list[float] | None] = mapped_column(Vector(EMBEDDING_DIM))
    # Provenance: exact model, prompt (version in generation_meta) and references used
    model: Mapped[str | None] = mapped_column(String(100))
    provider: Mapped[str | None] = mapped_column(String(50))
    prompt: Mapped[str | None] = mapped_column(Text)
    # Not a seed: a random number drawn per try, never sent to the image provider (OpenAI's images.edit has no seed),
    # so an image can NOT be reproduced from it. Column still named "seed" (dataset v1 views and exports read it).
    attempt_nonce: Mapped[int | None] = mapped_column("seed", BigInteger)
    generation_meta: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    cost_usd: Mapped[Decimal] = mapped_column(Numeric(10, 5), default=0, nullable=False)
    redo_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    redo_reasons: Mapped[list] = mapped_column(JSONB, default=list, nullable=False)
    kept_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Copy made by the metadata cleaner once the image is kept; downloads serve only this file. All identifying
    # metadata removed; carries only the IPTC DigitalSourceType AI label, orientation and colour profile.
    clean_key: Mapped[str | None] = mapped_column(String(500))
    cleaned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # none | cleaning | clean | failed
    clean_status: Mapped[str] = mapped_column(String(20), default="none", server_default="none", nullable=False)
    clean_error: Mapped[str | None] = mapped_column(Text)
    # What the browser may see (app.ai.protection). image_key (raw, full resolution) is never sent to the browser:
    # preview_key = small watermarked JPEG shown while unkept; display_key = clean <= 1600 px copy shown once kept
    preview_key: Mapped[str | None] = mapped_column(String(500))
    display_key: Mapped[str | None] = mapped_column(String(500))
    # Dataset dedup (app.ai.fingerprint): set with image_key; older rows by app.scripts.backfill_image_hashes
    image_sha256: Mapped[str | None] = mapped_column(String(64))  # hex SHA-256 of the raw stored bytes
    image_phash: Mapped[int | None] = mapped_column(BigInteger)  # 64-bit DCT pHash as a signed int64
    created_at: Mapped[datetime] = created_at_col()
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class OutputAttempt(Base):
    """Every stored image of an output slot, including those a redo replaced (outputs only keep the latest).
    Written by app.workers.pipeline in the same transaction as outputs.image_key; older outputs by
    app.scripts.backfill_output_attempts. Read by the v_generation_attempt_v1 dataset view."""

    __tablename__ = "output_attempts"
    __table_args__ = (
        UniqueConstraint("output_id", "attempt_no", name="uq_output_attempts_output_no"),
        Index("ix_output_attempts_output", "output_id"),
        CheckConstraint("outcome IN ('current', 'replaced_by_redo')", name="ck_output_attempts_outcome"),
    )
    id: Mapped[uuid.UUID] = uuid_pk()
    output_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("outputs.id", ondelete="CASCADE"), nullable=False)
    attempt_no: Mapped[int] = mapped_column(Integer, nullable=False)  # 1, 2, ... (gaps: old image no longer stored)
    image_key: Mapped[str | None] = mapped_column(String(500))
    image_sha256: Mapped[str | None] = mapped_column(String(64))
    image_phash: Mapped[int | None] = mapped_column(BigInteger)
    qa_score: Mapped[float | None] = mapped_column(Numeric(5, 4))  # at generation time (rescoring updates outputs)
    qa_details: Mapped[dict] = mapped_column(JSONB, default=dict, server_default="{}", nullable=False)
    prompt: Mapped[str | None] = mapped_column(Text)
    prompt_version: Mapped[str | None] = mapped_column(String(50))
    # Not a seed: a random number drawn per try, never sent to the image provider (OpenAI's images.edit has no seed),
    # so an image can NOT be reproduced from it. Column still named "seed" (dataset v1 views and exports read it).
    attempt_nonce: Mapped[int | None] = mapped_column("seed", BigInteger)
    model: Mapped[str | None] = mapped_column(String(100))
    provider: Mapped[str | None] = mapped_column(String(50))
    cost_usd: Mapped[Decimal | None] = mapped_column(Numeric(10, 5))  # this attempt alone; NULL when unknown
    timings: Mapped[dict] = mapped_column(JSONB, default=dict, server_default="{}", nullable=False)
    # current | replaced_by_redo
    outcome: Mapped[str] = mapped_column(String(20), default="current", server_default="current", nullable=False)
    redo_reason: Mapped[str | None] = mapped_column(String(30))  # RedoReason code that replaced this attempt
    created_at: Mapped[datetime] = created_at_col()


class CreditLedger(Base):
    """Insert-only. Balance = SUM(amount). Types: grant, purchase, hold, capture, release, refund, adjust."""

    __tablename__ = "credit_ledger"
    __table_args__ = (
        Index("ix_ledger_ws_created", "workspace_id", "created_at"),
        Index("ix_ledger_ref", "ref_type", "ref_id"),
    )
    id: Mapped[uuid.UUID] = uuid_pk()
    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False)
    amount: Mapped[int] = mapped_column(Integer, nullable=False)
    type: Mapped[str] = mapped_column(String(20), nullable=False)
    ref_type: Mapped[str | None] = mapped_column(String(30))
    ref_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    note: Mapped[str | None] = mapped_column(String(300))
    created_at: Mapped[datetime] = created_at_col()


class WorkspaceBalance(Base):
    """Materialised balance, updated in the same transaction as each ledger insert. The ledger stays the truth."""

    __tablename__ = "workspace_balances"
    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), primary_key=True)
    balance: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class ProviderCall(Base):
    __tablename__ = "provider_calls"
    __table_args__ = (
        Index("ix_provider_calls_created", "created_at"),
        Index("ix_provider_calls_shoot", "shoot_id"),  # per-shoot cost/latency in v_generation_record_v1
    )
    id: Mapped[uuid.UUID] = uuid_pk()
    workspace_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    shoot_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    task: Mapped[str] = mapped_column(String(50), nullable=False)
    provider: Mapped[str] = mapped_column(String(50), nullable=False)
    model: Mapped[str] = mapped_column(String(100), nullable=False)
    tokens_in: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    tokens_out: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    cost_usd: Mapped[Decimal] = mapped_column(Numeric(10, 5), default=0, nullable=False)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    success: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = created_at_col()


class GenerationFeedback(Base):
    __tablename__ = "generation_feedback"
    __table_args__ = (
        UniqueConstraint("output_id", "image_version", "source", name="uq_generation_feedback_version_source"),
        Index("ix_generation_feedback_workspace", "workspace_id", "updated_at"),
        Index("ix_generation_feedback_output", "output_id", "created_at"),
        CheckConstraint("source IN ('explicit', 'keep', 'redo')", name="ck_generation_feedback_source"),
    )
    id: Mapped[uuid.UUID] = uuid_pk()
    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False)
    output_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("outputs.id", ondelete="CASCADE"), nullable=False)
    garment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("garments.id", ondelete="CASCADE"), nullable=False)
    image_version: Mapped[str] = mapped_column(String(64), nullable=False)
    source: Mapped[str] = mapped_column(String(20), nullable=False)
    signals: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    features: Mapped[list] = mapped_column(JSONB, nullable=False)
    label: Mapped[bool | None] = mapped_column(Boolean)
    settings_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    created_at: Mapped[datetime] = created_at_col()
    # Written feedback (migration 0025). The comment is untrusted text: it is only ever read by the interpreter
    # (app.learning.interpret), and only the validated `corrections` reach an image request.
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    shoot_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("shoots.id", ondelete="CASCADE"))
    attempt_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("output_attempts.id", ondelete="SET NULL"))
    reference_model_id: Mapped[str | None] = mapped_column(String(100))  # the library photo used
    comment: Mapped[str | None] = mapped_column(Text)
    corrections: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True))
    corrections_status: Mapped[str] = mapped_column(String(20), default="none", server_default="none", nullable=False)
    generation_config: Mapped[dict] = mapped_column(JSONB, default=dict, server_default="{}", nullable=False)
    revision: Mapped[int] = mapped_column(Integer, default=1, server_default="1", nullable=False)
    undo: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True))  # deleted content, until it is purged
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class CorrectionOutcome(Base):
    """One regeneration that carried a customer's corrections: what was asked, measured and answered."""

    __tablename__ = "correction_outcomes"
    __table_args__ = (
        UniqueConstraint("after_attempt_id", name="uq_correction_outcomes_after"),
        Index("ix_correction_outcomes_workspace", "workspace_id", "created_at"),
        CheckConstraint("answer IN ('yes', 'partially', 'no')", name="ck_correction_outcomes_answer"),
    )
    id: Mapped[uuid.UUID] = uuid_pk()
    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False)
    output_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("outputs.id", ondelete="CASCADE"), nullable=False)
    feedback_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("generation_feedback.id", ondelete="CASCADE"), nullable=False
    )
    before_attempt_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("output_attempts.id", ondelete="SET NULL"))
    after_attempt_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("output_attempts.id", ondelete="CASCADE"), nullable=False
    )
    issues: Mapped[list] = mapped_column(JSONB, nullable=False)
    checks: Mapped[dict] = mapped_column(JSONB, nullable=False)  # {dimension: {verdict, method, before, after}}
    answer: Mapped[str | None] = mapped_column(String(20))
    answered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = created_at_col()


class GlobalWeakness(Base):
    """A problem reported independently by several workspaces. Counts only; never applied until an admin enables it."""

    __tablename__ = "global_weaknesses"
    __table_args__ = (UniqueConstraint("garment_category", "category", "problem", name="uq_global_weaknesses"),)
    id: Mapped[uuid.UUID] = uuid_pk()
    garment_category: Mapped[str] = mapped_column(String(50), nullable=False)
    category: Mapped[str] = mapped_column(String(30), nullable=False)
    problem: Mapped[str] = mapped_column(String(30), nullable=False)
    images: Mapped[int] = mapped_column(Integer, nullable=False)
    workspaces: Mapped[int] = mapped_column(Integer, nullable=False)
    rated_images: Mapped[int] = mapped_column(Integer, nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false", nullable=False)
    created_at: Mapped[datetime] = created_at_col()
    updated_at: Mapped[datetime] = created_at_col()


class TrainingConsent(Base):
    """The owner also allows uploaded garment photos and written feedback in training sets (view
    v_correction_pair_v1). Separate from workspaces.ml_consent, whose text promises uploads are never used."""

    __tablename__ = "training_consents"
    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), primary_key=True)
    granted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    policy_version: Mapped[str] = mapped_column(String(40), nullable=False)


class LearningRun(Base):
    __tablename__ = "learning_runs"
    __table_args__ = (Index("ix_learning_runs_workspace", "workspace_id", "created_at"),)
    id: Mapped[uuid.UUID] = uuid_pk()
    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False)
    settings_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    dataset_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    feature_version: Mapped[str] = mapped_column(String(40), nullable=False)
    coefficients: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    feedback_ids: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    metrics: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    reason: Mapped[str] = mapped_column(String(500), nullable=False)
    created_at: Mapped[datetime] = created_at_col()
    checked_at: Mapped[datetime] = created_at_col()


class AuditLog(Base):
    """Append-only: a database trigger refuses UPDATE, DELETE and TRUNCATE (migration 0039)."""

    __tablename__ = "audit_log"
    id: Mapped[uuid.UUID] = uuid_pk()
    workspace_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    actor_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    action: Mapped[str] = mapped_column(String(100), nullable=False)
    entity: Mapped[str] = mapped_column(String(100), nullable=False)
    entity_id: Mapped[str | None] = mapped_column(String(100))
    before: Mapped[dict | None] = mapped_column(JSONB)
    after: Mapped[dict | None] = mapped_column(JSONB)
    reason: Mapped[str | None] = mapped_column(String(500))
    request_id: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = created_at_col()


class ModelIdentity(Base):
    """A person customers can choose for Shoot Option 2 (app.identity). Managed by administrators only."""

    __tablename__ = "model_identities"
    __table_args__ = (
        CheckConstraint("collection IN ('male', 'female')", name="ck_model_identities_collection"),
        Index("ix_model_identities_picker", "collection", "sort_order", "created_at"),
    )
    id: Mapped[uuid.UUID] = uuid_pk()
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    collection: Mapped[str] = mapped_column(String(10), nullable=False)
    primary_asset_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("model_identity_assets.id", ondelete="SET NULL", use_alter=True)
    )
    # processing | ready | needs_review | failed. ready = a version was approved; replacing photos never changes that
    status: Mapped[str] = mapped_column(String(20), default="needs_review", nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    authorization_status: Mapped[str] = mapped_column(String(20), default="pending", nullable=False)
    authorization_note: Mapped[str | None] = mapped_column(String(500))
    authorized_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    asset_version: Mapped[int] = mapped_column(Integer, default=0, nullable=False)  # approved version, 0 = none
    draft_version: Mapped[int | None] = mapped_column(Integer)
    draft_status: Mapped[str | None] = mapped_column(String(20))  # processing | needs_review | failed
    draft_error: Mapped[str | None] = mapped_column(String(500))
    processing_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sort_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = created_at_col()
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class ModelIdentityAsset(Base):
    """One stored picture of a model identity version: the private upload, or something cut from it."""

    __tablename__ = "model_identity_assets"
    __table_args__ = (Index("ix_model_identity_assets_model", "model_id", "version"),)
    id: Mapped[uuid.UUID] = uuid_pk()
    model_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("model_identities.id", ondelete="CASCADE"), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    storage_key: Mapped[str] = mapped_column(String(500), nullable=False)
    asset_type: Mapped[str] = mapped_column(String(20), nullable=False)  # original | crop | thumbnail | head
    viewing_angle: Mapped[str] = mapped_column(String(30), nullable=False)
    source_asset_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("model_identity_assets.id", ondelete="CASCADE")
    )
    crop_box: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True))
    confidence: Mapped[float | None] = mapped_column(Numeric(4, 3))
    flags: Mapped[list] = mapped_column(JSONB, default=list, nullable=False)
    quality: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    is_primary: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_thumbnail: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    review_decision: Mapped[str] = mapped_column(String(20), default="proposed", nullable=False)
    validation_status: Mapped[str] = mapped_column(String(20), default="pending", nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    width: Mapped[int] = mapped_column(Integer, nullable=False)
    height: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = created_at_col()


# Module-only import keeps Base registration safe when optional intelligence modules import this first.
from app.intelligence import models as _intelligence_models  # noqa: E402,F401
from app.intelligence import fashion_models as _fashion_models  # noqa: E402,F401
from app.intelligence import learning_models as _intelligence_learning_models  # noqa: E402,F401


# Registered last: these tables reference users
from app.security import models as _security_models  # noqa: E402, F401
