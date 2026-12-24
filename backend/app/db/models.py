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


def uuid_pk() -> Mapped[uuid.UUID]:
    return mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)


def created_at_col() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class User(Base):
    __tablename__ = "users"
    id: Mapped[uuid.UUID] = uuid_pk()
    email: Mapped[str] = mapped_column(String(320), unique=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(200), nullable=False)
    name: Mapped[str | None] = mapped_column(String(200))
    locale: Mapped[str] = mapped_column(String(10), default="en", nullable=False)
    country: Mapped[str | None] = mapped_column(String(2))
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
    )  # uploaded|analysing|ready|rejected (input_quality.issues says why; "analysis_failed" = could not finish)
    input_quality: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    signature: Mapped[list[float] | None] = mapped_column(Vector(EMBEDDING_DIM))
    # Analysis lifecycle (app.workers.garment_analysis): dispatch count and last dispatch/worker-start time
    analysis_attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    analysis_heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = created_at_col()


class VersionedArtifact(Base):
    """Reusable deterministic work. Payloads may live in JSON or object storage; vectors are not fixed-width here."""

    __tablename__ = "versioned_artifacts"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "entity_type",
            "entity_id",
            "kind",
            "input_hash",
            "algorithm_version",
            "preprocessing_version",
            "mask_version",
            name="uq_versioned_artifact",
        ),
        Index("ix_artifacts_entity_kind", "entity_type", "entity_id", "kind"),
    )
    id: Mapped[uuid.UUID] = uuid_pk()
    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(30), nullable=False)
    entity_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    kind: Mapped[str] = mapped_column(String(60), nullable=False)
    input_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    algorithm_version: Mapped[str] = mapped_column(String(60), nullable=False)
    preprocessing_version: Mapped[str] = mapped_column(String(60), nullable=False)
    mask_version: Mapped[str] = mapped_column(String(60), default="none", nullable=False)
    object_key: Mapped[str | None] = mapped_column(String(500))
    payload: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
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
    trace_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), default=uuid.uuid4, nullable=False)
    # first_preview_ms / shoot_total_ms; never inside params (tool engines validate params strictly)
    performance: Mapped[dict] = mapped_column(JSONB, default=dict, server_default="{}", nullable=False)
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
    trace_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), default=uuid.uuid4, nullable=False)
    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False)
    shoot_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("shoots.id", ondelete="CASCADE"), nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    # pending | generating | ready | needs_review | failed
    status: Mapped[str] = mapped_column(String(20), default="pending", nullable=False)
    image_key: Mapped[str | None] = mapped_column(String(500))
    qa_score: Mapped[float | None] = mapped_column(Numeric(5, 4))
    qa_details: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    signature: Mapped[list[float] | None] = mapped_column(Vector(EMBEDDING_DIM))
    # Lineage snapshot. attempt_nonce (column "seed") is a per-try random number, not a provider seed.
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
    # One reservation belongs to one output. A failed output is re-reserved atomically before a redo.
    credit_state: Mapped[str] = mapped_column(String(20), default="held", nullable=False)  # held|released|captured
    claim_owner: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    claimed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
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


class GenerationAttempt(Base):
    """Durable lineage for one actual provider/local-engine attempt."""

    __tablename__ = "generation_attempts"
    __table_args__ = (
        UniqueConstraint("output_id", "attempt_number", name="uq_generation_attempt_number"),
        Index("ix_generation_attempts_trace", "trace_id"),
        Index("ix_generation_attempts_shoot_output", "shoot_id", "output_id"),
        Index("ix_generation_attempts_started", "started_at"),
    )
    id: Mapped[uuid.UUID] = uuid_pk()
    trace_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False)
    garment_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("garments.id", ondelete="SET NULL"))
    shoot_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("shoots.id", ondelete="CASCADE"), nullable=False)
    output_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("outputs.id", ondelete="CASCADE"), nullable=False)
    attempt_number: Mapped[int] = mapped_column(Integer, nullable=False)
    worker_owner: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    queue: Mapped[str] = mapped_column(String(50), nullable=False)
    worker_type: Mapped[str] = mapped_column(String(50), nullable=False)
    provider: Mapped[str] = mapped_column(String(50), nullable=False)
    provider_model: Mapped[str] = mapped_column(String(100), nullable=False)
    provider_request_id: Mapped[str | None] = mapped_column(String(200))
    prompt_version: Mapped[str | None] = mapped_column(String(60))
    prompt: Mapped[str | None] = mapped_column(Text)
    input_artifact_versions: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    style_reference: Mapped[dict | None] = mapped_column(JSONB)
    provider_settings: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    started_at: Mapped[datetime] = created_at_col()
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    cost_usd: Mapped[Decimal] = mapped_column(Numeric(10, 5), default=0, nullable=False)
    provider_status: Mapped[str] = mapped_column(String(30), default="started", nullable=False)
    error: Mapped[str | None] = mapped_column(Text)
    candidate_key: Mapped[str | None] = mapped_column(String(500))
    qa_result: Mapped[dict | None] = mapped_column(JSONB)
    selected: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    discarded: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    timings: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)


class JobOutbox(Base):
    """Committed jobs waiting to be published to Celery."""

    __tablename__ = "job_outbox"
    __table_args__ = (
        UniqueConstraint("logical_key", name="uq_job_outbox_logical_key"),
        Index("ix_job_outbox_ready", "published_at", "available_at"),
    )
    id: Mapped[uuid.UUID] = uuid_pk()
    workspace_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"))
    job_type: Mapped[str] = mapped_column(String(100), nullable=False)
    queue: Mapped[str] = mapped_column(String(50), nullable=False)
    payload: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    logical_key: Mapped[str] = mapped_column(String(300), nullable=False)
    created_at: Mapped[datetime] = created_at_col()
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    attempt_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    last_error: Mapped[str | None] = mapped_column(Text)
    locked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    lock_owner: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))


class UploadIntent(Base):
    """Authorization and expected metadata for a direct or proxied browser upload."""

    __tablename__ = "upload_intents"
    object_key: Mapped[str] = mapped_column(String(500), primary_key=True)
    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False)
    content_type: Mapped[str] = mapped_column(String(100), nullable=False)
    max_size: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = created_at_col()
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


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


class AuditLog(Base):
    __tablename__ = "audit_log"
    id: Mapped[uuid.UUID] = uuid_pk()
    workspace_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    actor_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    action: Mapped[str] = mapped_column(String(100), nullable=False)
    entity: Mapped[str] = mapped_column(String(100), nullable=False)
    entity_id: Mapped[str | None] = mapped_column(String(100))
    before: Mapped[dict | None] = mapped_column(JSONB)
    after: Mapped[dict | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = created_at_col()


# ---- Model reference library (tagged by scripts/index_model_library.py) ----


class ModelReference(Base):
    """One photo from our own model library, tagged by a vision model. Drives the scenario shoot."""

    __tablename__ = "model_references"
    __table_args__ = (Index("ix_model_references_gender", "gender", "quality_score"),)
    id: Mapped[uuid.UUID] = uuid_pk()
    file_path: Mapped[str] = mapped_column(String(500), unique=True, nullable=False)  # relative to the library dir
    file_hash: Mapped[str] = mapped_column(String(64), nullable=False)  # sha256: unchanged files are not re-tagged
    storage_key: Mapped[str] = mapped_column(String(500), nullable=False)  # re-encoded PNG in S3
    gender: Mapped[str] = mapped_column(String(10), nullable=False)
    setting: Mapped[str] = mapped_column(String(30), nullable=False)
    time_of_day: Mapped[str] = mapped_column(String(30), nullable=False)
    camera_angle: Mapped[str] = mapped_column(String(30), nullable=False)
    framing: Mapped[str] = mapped_column(String(30), nullable=False)
    pose: Mapped[str] = mapped_column(Text, nullable=False)
    background: Mapped[str] = mapped_column(Text, nullable=False)
    lighting: Mapped[str] = mapped_column(Text, nullable=False)
    mood: Mapped[str] = mapped_column(Text, nullable=False)
    quality_score: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = created_at_col()
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class Scenario(Base):
    __tablename__ = "scenarios"
    id: Mapped[uuid.UUID] = uuid_pk()
    slug: Mapped[str] = mapped_column(String(50), unique=True, nullable=False)
    title: Mapped[str] = mapped_column(String(100), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    position: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    # Highest quality_score reference overall; the API picks a per-gender cover the same way
    cover_reference_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("model_references.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = created_at_col()


class ScenarioReference(Base):
    __tablename__ = "scenario_references"
    scenario_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("scenarios.id", ondelete="CASCADE"), primary_key=True
    )
    reference_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("model_references.id", ondelete="CASCADE"), primary_key=True
    )
