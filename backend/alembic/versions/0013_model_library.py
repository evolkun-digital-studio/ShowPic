"""Model reference library, scenarios and their links (scenario shoot)."""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID

from alembic import op

# The existing 0008 revision belongs to output previews and is already deployed.
# Append the model library after the dataset migrations so existing databases run it too.
revision = "0013"
down_revision = "0012"


def upgrade():
    op.create_table(
        "model_references",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("file_path", sa.String(500), nullable=False, unique=True),
        sa.Column("file_hash", sa.String(64), nullable=False),
        sa.Column("storage_key", sa.String(500), nullable=False),
        sa.Column("gender", sa.String(10), nullable=False),
        sa.Column("setting", sa.String(30), nullable=False),
        sa.Column("time_of_day", sa.String(30), nullable=False),
        sa.Column("camera_angle", sa.String(30), nullable=False),
        sa.Column("framing", sa.String(30), nullable=False),
        sa.Column("pose", sa.Text, nullable=False),
        sa.Column("background", sa.Text, nullable=False),
        sa.Column("lighting", sa.Text, nullable=False),
        sa.Column("mood", sa.Text, nullable=False),
        sa.Column("quality_score", sa.Integer, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("quality_score BETWEEN 1 AND 10", name="ck_model_references_quality"),
    )
    op.create_index("ix_model_references_gender", "model_references", ["gender", "quality_score"])
    op.create_table(
        "scenarios",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("slug", sa.String(50), nullable=False, unique=True),
        sa.Column("title", sa.String(100), nullable=False),
        sa.Column("description", sa.Text, nullable=False),
        sa.Column("position", sa.Integer, nullable=False, server_default="0"),
        sa.Column(
            "cover_reference_id",
            UUID(as_uuid=True),
            sa.ForeignKey("model_references.id", ondelete="SET NULL"),
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_table(
        "scenario_references",
        sa.Column(
            "scenario_id", UUID(as_uuid=True), sa.ForeignKey("scenarios.id", ondelete="CASCADE"), primary_key=True
        ),
        sa.Column(
            "reference_id",
            UUID(as_uuid=True),
            sa.ForeignKey("model_references.id", ondelete="CASCADE"),
            primary_key=True,
        ),
    )
    op.create_index("ix_scenario_references_reference", "scenario_references", ["reference_id"])


def downgrade():
    op.drop_table("scenario_references")
    op.drop_table("scenarios")
    op.drop_index("ix_model_references_gender", table_name="model_references")
    op.drop_table("model_references")
