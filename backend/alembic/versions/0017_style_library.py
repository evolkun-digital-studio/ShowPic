"""Persistent style library overrides; committed JSON remains the seed."""
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
from alembic import op

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("style_library_entries",
        sa.Column("id", sa.String(100), primary_key=True),
        sa.Column("metadata_json", postgresql.JSONB(), nullable=False),
        sa.Column("photo_key", sa.String(500)),
        sa.Column("retired", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade():
    op.drop_table("style_library_entries")
