"""Phase 1 lineage, outbox, leases, artifacts, uploads and per-output credit reservations.

Revision ID: 0014
Revises: 0013

Originally written as revision 0009 on ref/newidea while feat/ui used 0009-0013 for the dataset/model-library work.
Renumbered after both chains merged. A database that already ran it under the old id (same objects, old number)
is detected and skipped: see _already_applied().
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None


def _already_applied() -> bool:
    insp = sa.inspect(op.get_bind())
    return "job_outbox" in insp.get_table_names() and any(
        c["name"] == "performance" for c in insp.get_columns("shoots")
    )


def upgrade():
    if _already_applied():
        return
    op.add_column("shoots", sa.Column("trace_id", postgresql.UUID(as_uuid=True), nullable=True))
    op.execute("UPDATE shoots SET trace_id = gen_random_uuid() WHERE trace_id IS NULL")
    op.alter_column("shoots", "trace_id", nullable=False)
    # Shoot-level timings (first_preview_ms, shoot_total_ms). Kept out of shoots.params, which tools validate strictly.
    op.add_column("shoots", sa.Column("performance", postgresql.JSONB, server_default="{}", nullable=False))
    op.add_column("outputs", sa.Column("trace_id", postgresql.UUID(as_uuid=True), nullable=True))
    op.add_column("outputs", sa.Column("credit_state", sa.String(20), server_default="held", nullable=False))
    op.add_column("outputs", sa.Column("claim_owner", postgresql.UUID(as_uuid=True)))
    op.add_column("outputs", sa.Column("claimed_at", sa.DateTime(timezone=True)))
    op.add_column("outputs", sa.Column("heartbeat_at", sa.DateTime(timezone=True)))
    op.add_column("outputs", sa.Column("lease_expires_at", sa.DateTime(timezone=True)))
    op.execute("UPDATE outputs SET trace_id = gen_random_uuid() WHERE trace_id IS NULL")
    op.alter_column("outputs", "trace_id", nullable=False)
    # Existing failed outputs already had their reservation released; kept outputs were captured.
    op.execute("UPDATE outputs SET credit_state='captured' WHERE kept_at IS NOT NULL")
    op.execute("UPDATE outputs SET credit_state='released' WHERE status='failed' AND kept_at IS NULL")
    # Finalised shoots already returned every unkept reservation.
    op.execute(
        "UPDATE outputs o SET credit_state='released' FROM shoots s "
        "WHERE o.shoot_id = s.id AND s.finalized_at IS NOT NULL AND o.kept_at IS NULL"
    )

    op.create_table(
        "versioned_artifacts",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("workspace_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False),
        sa.Column("entity_type", sa.String(30), nullable=False),
        sa.Column("entity_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("kind", sa.String(60), nullable=False),
        sa.Column("input_hash", sa.String(64), nullable=False),
        sa.Column("algorithm_version", sa.String(60), nullable=False),
        sa.Column("preprocessing_version", sa.String(60), nullable=False),
        sa.Column("mask_version", sa.String(60), server_default="none", nullable=False),
        sa.Column("object_key", sa.String(500)),
        sa.Column("payload", postgresql.JSONB, server_default="{}", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("workspace_id", "entity_type", "entity_id", "kind", "input_hash", "algorithm_version", "preprocessing_version", "mask_version", name="uq_versioned_artifact"),
    )
    op.create_index("ix_artifacts_entity_kind", "versioned_artifacts", ["entity_type", "entity_id", "kind"])

    op.create_table(
        "generation_attempts",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("trace_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("workspace_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False),
        sa.Column("garment_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("garments.id", ondelete="SET NULL")),
        sa.Column("shoot_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("shoots.id", ondelete="CASCADE"), nullable=False),
        sa.Column("output_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("outputs.id", ondelete="CASCADE"), nullable=False),
        sa.Column("attempt_number", sa.Integer, nullable=False),
        sa.Column("worker_owner", postgresql.UUID(as_uuid=True)),
        sa.Column("queue", sa.String(50), nullable=False),
        sa.Column("worker_type", sa.String(50), nullable=False),
        sa.Column("provider", sa.String(50), nullable=False),
        sa.Column("provider_model", sa.String(100), nullable=False),
        sa.Column("provider_request_id", sa.String(200)),
        sa.Column("prompt_version", sa.String(60)),
        sa.Column("prompt", sa.Text),
        sa.Column("input_artifact_versions", postgresql.JSONB, server_default="{}", nullable=False),
        sa.Column("style_reference", postgresql.JSONB),
        sa.Column("provider_settings", postgresql.JSONB, server_default="{}", nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.Column("latency_ms", sa.Integer),
        sa.Column("cost_usd", sa.Numeric(10, 5), server_default="0", nullable=False),
        sa.Column("provider_status", sa.String(30), server_default="started", nullable=False),
        sa.Column("error", sa.Text),
        sa.Column("candidate_key", sa.String(500)),
        sa.Column("qa_result", postgresql.JSONB),
        sa.Column("selected", sa.Boolean, server_default=sa.false(), nullable=False),
        sa.Column("discarded", sa.Boolean, server_default=sa.false(), nullable=False),
        sa.Column("timings", postgresql.JSONB, server_default="{}", nullable=False),
        sa.UniqueConstraint("output_id", "attempt_number", name="uq_generation_attempt_number"),
    )
    op.create_index("ix_generation_attempts_trace", "generation_attempts", ["trace_id"])
    op.create_index("ix_generation_attempts_shoot_output", "generation_attempts", ["shoot_id", "output_id"])
    op.create_index("ix_generation_attempts_started", "generation_attempts", ["started_at"])

    op.create_table(
        "job_outbox",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("workspace_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("workspaces.id", ondelete="CASCADE")),
        sa.Column("job_type", sa.String(100), nullable=False),
        sa.Column("queue", sa.String(50), nullable=False),
        sa.Column("payload", postgresql.JSONB, server_default="{}", nullable=False),
        sa.Column("logical_key", sa.String(300), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("available_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True)),
        sa.Column("attempt_count", sa.Integer, server_default="0", nullable=False),
        sa.Column("last_error", sa.Text),
        sa.Column("locked_at", sa.DateTime(timezone=True)),
        sa.Column("lock_owner", postgresql.UUID(as_uuid=True)),
        sa.UniqueConstraint("logical_key", name="uq_job_outbox_logical_key"),
    )
    op.create_index("ix_job_outbox_ready", "job_outbox", ["published_at", "available_at"])

    op.create_table(
        "upload_intents",
        sa.Column("object_key", sa.String(500), primary_key=True),
        sa.Column("workspace_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False),
        sa.Column("content_type", sa.String(100), nullable=False),
        sa.Column("max_size", sa.Integer, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("verified_at", sa.DateTime(timezone=True)),
    )


def downgrade():
    op.drop_table("upload_intents")
    op.drop_index("ix_job_outbox_ready", table_name="job_outbox")
    op.drop_table("job_outbox")
    op.drop_index("ix_generation_attempts_started", table_name="generation_attempts")
    op.drop_index("ix_generation_attempts_shoot_output", table_name="generation_attempts")
    op.drop_index("ix_generation_attempts_trace", table_name="generation_attempts")
    op.drop_table("generation_attempts")
    op.drop_index("ix_artifacts_entity_kind", table_name="versioned_artifacts")
    op.drop_table("versioned_artifacts")
    for col in ("lease_expires_at", "heartbeat_at", "claimed_at", "claim_owner", "credit_state", "trace_id"):
        op.drop_column("outputs", col)
    op.drop_column("shoots", "performance")
    op.drop_column("shoots", "trace_id")
