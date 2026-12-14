"""Support garment-free editing jobs."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = "0007"
down_revision = "0006"


def upgrade():
    op.add_column("shoots", sa.Column("tool", sa.String(40), server_default="photoshoot", nullable=False))
    op.add_column("shoots", sa.Column("params", JSONB, server_default="{}", nullable=False))
    op.add_column("shoots", sa.Column("source_keys", JSONB, server_default="[]", nullable=False))
    op.alter_column("shoots", "garment_id", nullable=True)
    op.create_index("ix_shoot_tool_history", "shoots", ["workspace_id", "tool", "created_at", "id"])


def downgrade():
    # Refuse a lossy downgrade while photo-only jobs exist.
    op.alter_column("shoots", "garment_id", nullable=False)
    op.drop_index("ix_shoot_tool_history", table_name="shoots")
    for column in ("source_keys", "params", "tool"):
        op.drop_column("shoots", column)
