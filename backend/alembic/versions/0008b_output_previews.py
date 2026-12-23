"""protected previews: watermarked preview + clean display copy per output

Revision ID: 0008b
Revises: 0008
Create Date: 2026-12-18 12:00:00.000000
"""

import sqlalchemy as sa

from alembic import op

revision = "0008b"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Nullable, no backfill here: run the maintenance.build_previews task once after deploying
    op.add_column("outputs", sa.Column("preview_key", sa.String(length=500), nullable=True))
    op.add_column("outputs", sa.Column("display_key", sa.String(length=500), nullable=True))


def downgrade() -> None:
    op.drop_column("outputs", "display_key")
    op.drop_column("outputs", "preview_key")
