"""Garment analysis lifecycle: dispatch count + heartbeat so stale analysis can be recovered or failed.

Revision ID: 0015
Revises: 0014

Originally revision 0010 on ref/newidea; renumbered after the feat/ui merge. Skipped when already applied under
the old id.
"""

import sqlalchemy as sa

from alembic import op

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None


def upgrade():
    if any(c["name"] == "analysis_attempts" for c in sa.inspect(op.get_bind()).get_columns("garments")):
        return
    # analysis_attempts: how many times analysis was dispatched (create/re-check = 1, each sweeper re-dispatch + 1).
    # analysis_heartbeat_at: last dispatch or worker start. NULL on rows from before this migration: the sweeper then
    # falls back to created_at, so a garment stuck before the upgrade is recovered too.
    op.add_column("garments", sa.Column("analysis_attempts", sa.Integer, server_default="0", nullable=False))
    op.add_column("garments", sa.Column("analysis_heartbeat_at", sa.DateTime(timezone=True)))
    op.create_index(
        "ix_garments_analysing", "garments", ["analysis_heartbeat_at"], postgresql_where=sa.text("status = 'analysing'")
    )


def downgrade():
    op.drop_index("ix_garments_analysing", table_name="garments")
    op.drop_column("garments", "analysis_heartbeat_at")
    op.drop_column("garments", "analysis_attempts")
