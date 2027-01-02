import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column
from pgvector.sqlalchemy import Vector

from app.db.models import Base


class IntelligenceControl(Base):
    __tablename__ = 'intelligence_controls'
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    revision: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    flags: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    weights: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class GenerationLearningEvent(Base):
    __tablename__ = 'generation_learning_events'
    __table_args__ = (UniqueConstraint('workspace_id', 'event_key', name='uq_intelligence_event_key'),)
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey('workspaces.id', ondelete='CASCADE'), index=True)
    output_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey('outputs.id', ondelete='CASCADE'))
    shoot_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey('shoots.id', ondelete='CASCADE'))
    event_key: Mapped[str] = mapped_column(String(240), nullable=False)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    payload: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    training_eligible: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    status: Mapped[str] = mapped_column(String(24), default='pending', nullable=False, index=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    last_error: Mapped[str | None] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class GenerationFeatureSnapshot(Base):
    __tablename__ = 'generation_feature_snapshots'
    event_id: Mapped[uuid.UUID] = mapped_column(ForeignKey('generation_learning_events.id', ondelete='CASCADE'), primary_key=True)
    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey('workspaces.id', ondelete='CASCADE'), index=True)
    schema_version: Mapped[str] = mapped_column(String(40), default='operational-v1')
    features: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)


class GenerationQualityScore(Base):
    __tablename__ = 'generation_quality_scores'
    event_id: Mapped[uuid.UUID] = mapped_column(ForeignKey('generation_learning_events.id', ondelete='CASCADE'), primary_key=True)
    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey('workspaces.id', ondelete='CASCADE'), index=True)
    measurements: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)


class GenerationFailureEvent(Base):
    __tablename__ = 'generation_failure_events'
    event_id: Mapped[uuid.UUID] = mapped_column(ForeignKey('generation_learning_events.id', ondelete='CASCADE'), primary_key=True)
    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey('workspaces.id', ondelete='CASCADE'), index=True)
    failure_code: Mapped[str] = mapped_column(String(100), nullable=False)


class GarmentEmbedding(Base):
    __tablename__ = 'garment_embeddings'
    __table_args__ = (UniqueConstraint('garment_id', 'space', 'content_hash', name='uq_garment_embedding_asset_space'),)
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey('workspaces.id', ondelete='CASCADE'), index=True)
    garment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey('garments.id', ondelete='CASCADE'), index=True)
    space: Mapped[str] = mapped_column(String(240), nullable=False)
    dimension: Mapped[int] = mapped_column(Integer, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    vector: Mapped[list] = mapped_column(Vector(), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
