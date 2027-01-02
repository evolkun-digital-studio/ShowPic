import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.models import Base


class IntelligenceModelVersion(Base):
    __tablename__ = 'intelligence_model_versions'
    __table_args__ = (UniqueConstraint('workspace_id', 'sequence', name='uq_intelligence_model_sequence'),)
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey('workspaces.id', ondelete='CASCADE'), index=True)
    previous_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey('intelligence_model_versions.id', ondelete='SET NULL'))
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    model_type: Mapped[str] = mapped_column(String(60), default='output_acceptance_sgd', nullable=False)
    state: Mapped[str] = mapped_column(String(24), default='SHADOW', nullable=False)
    feature_version: Mapped[str] = mapped_column(String(60), nullable=False)
    settings_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    consent_epoch: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    dataset_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    example_count: Mapped[int] = mapped_column(Integer, nullable=False)
    artifact_key: Mapped[str] = mapped_column(String(500), nullable=False)
    artifact_checksum: Mapped[str] = mapped_column(String(64), nullable=False)
    metrics: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class LearningCheckpoint(Base):
    __tablename__ = 'intelligence_learning_checkpoints'
    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey('workspaces.id', ondelete='CASCADE'), primary_key=True)
    model_version_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey('intelligence_model_versions.id', ondelete='SET NULL'))
    paused: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class CustomerStylePreference(Base):
    __tablename__ = 'customer_style_preferences'
    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey('workspaces.id', ondelete='CASCADE'), primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    revision: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    reset_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    preferences: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)


class FeedbackRating(Base):
    __tablename__ = 'intelligence_feedback_ratings'
    __table_args__ = (UniqueConstraint('output_id', 'image_version', name='uq_intelligence_rating_version'),)
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey('workspaces.id', ondelete='CASCADE'), index=True)
    shoot_id: Mapped[uuid.UUID] = mapped_column(ForeignKey('shoots.id', ondelete='CASCADE'))
    output_id: Mapped[uuid.UUID] = mapped_column(ForeignKey('outputs.id', ondelete='CASCADE'))
    image_version: Mapped[str] = mapped_column(String(64), nullable=False)
    stars: Mapped[int | None] = mapped_column(Integer)
    preferred: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    revision: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
