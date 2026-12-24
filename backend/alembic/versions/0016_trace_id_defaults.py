"""Allow older application branches to insert rows without supplying trace IDs.

Revision ID: 0016
Revises: 0015
"""

import sqlalchemy as sa
from alembic import op

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for table in ("shoots", "outputs"):
        op.alter_column(table, "trace_id", server_default=sa.text("gen_random_uuid()"))


def downgrade() -> None:
    for table in ("shoots", "outputs"):
        op.alter_column(table, "trace_id", server_default=None)
