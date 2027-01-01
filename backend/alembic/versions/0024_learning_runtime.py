"""Install consent-scoped feedback, preference models and worker health (no image data)."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision = "0024"
down_revision = "0023"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("learning_settings", sa.Column("worker_heartbeat_at", sa.DateTime(timezone=True)))
    op.add_column("learning_settings", sa.Column("worker_revision", sa.Integer()))
    op.create_table(
        "generation_feedback",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("workspace_id", UUID(as_uuid=True), sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False),
        sa.Column("output_id", UUID(as_uuid=True), sa.ForeignKey("outputs.id", ondelete="CASCADE"), nullable=False),
        sa.Column("garment_id", UUID(as_uuid=True), sa.ForeignKey("garments.id", ondelete="CASCADE"), nullable=False),
        sa.Column("image_version", sa.String(64), nullable=False),
        sa.Column("source", sa.String(20), nullable=False),
        sa.Column("signals", JSONB(), nullable=False),
        sa.Column("features", JSONB(), nullable=False),
        sa.Column("label", sa.Boolean()),
        sa.Column("settings_revision", sa.Integer(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("output_id", "image_version", "source", name="uq_generation_feedback_version_source"),
        sa.CheckConstraint("source IN ('explicit', 'keep', 'redo')", name="ck_generation_feedback_source"),
    )
    op.create_index("ix_generation_feedback_workspace", "generation_feedback", ["workspace_id", "updated_at"])
    op.create_table(
        "learning_runs",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("workspace_id", UUID(as_uuid=True), sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False),
        sa.Column("settings_revision", sa.Integer(), nullable=False),
        sa.Column("dataset_hash", sa.String(64), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("feature_version", sa.String(40), nullable=False),
        sa.Column("coefficients", JSONB(), nullable=False),
        sa.Column("feedback_ids", JSONB(), nullable=False),
        sa.Column("metrics", JSONB(), nullable=False),
        sa.Column("reason", sa.String(500), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("checked_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_learning_runs_workspace", "learning_runs", ["workspace_id", "created_at"])


def downgrade() -> None:
    op.drop_table("learning_runs")
    op.drop_table("generation_feedback")
    op.drop_column("learning_settings", "worker_revision")
    op.drop_column("learning_settings", "worker_heartbeat_at")
