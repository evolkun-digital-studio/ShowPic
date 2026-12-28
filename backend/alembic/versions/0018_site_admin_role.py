"""Store site administrator authorization on the user, separate from workspace roles."""

import sqlalchemy as sa
from alembic import op

revision = "0018"
down_revision = "0017"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("site_role", sa.String(length=20), nullable=False, server_default="user"))
    op.create_check_constraint("ck_users_site_role", "users", "site_role IN ('user', 'admin')")


def downgrade() -> None:
    op.drop_constraint("ck_users_site_role", "users", type_="check")
    op.drop_column("users", "site_role")
