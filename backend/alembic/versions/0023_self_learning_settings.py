"""Persist the application-wide self-learning switch, disabled by default.

This migration does not install a training pipeline or alter customer data.
"""

import sqlalchemy as sa
from alembic import op

revision = "0023"
down_revision = "0022"
branch_labels = None
depends_on = None


def upgrade() -> None:
    table = op.create_table(
        "learning_settings",
        sa.Column("id", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("enabled", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("revision", sa.Integer(), server_default="1", nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint("id = 1", name="ck_learning_settings_singleton"),
        sa.CheckConstraint("revision >= 1", name="ck_learning_settings_revision"),
    )
    op.bulk_insert(table, [{"id": 1, "enabled": False, "revision": 1}])


def downgrade() -> None:
    op.drop_table("learning_settings")
