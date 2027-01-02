"""Authentication page picture (Appearance in the admin panel) and external sign-in identities.

Additive: no existing table changes, and the login page shows its bundled picture until this has run.
Row level security is on with no policy, so on Supabase only the server's own connection can read these tables.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision = "0035"
down_revision = "0034"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Supabase received these tables before this file was renumbered
    if sa.inspect(op.get_bind()).has_table("auth_page_settings"):
        return
    page = op.create_table(
        "auth_page_settings",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=False),
        sa.Column("published", JSONB(none_as_null=True)),  # NULL = the bundled default picture
        sa.Column("draft", JSONB(none_as_null=True)),  # NULL = nothing waiting to be published
        sa.Column("revision", sa.Integer(), server_default="1", nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True)),
        sa.Column("published_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("id = 1", name="ck_auth_page_settings_singleton"),
    )
    op.bulk_insert(page, [{"id": 1, "revision": 1}])
    op.create_table(
        "user_identities",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("provider", sa.String(20), nullable=False),
        sa.Column("subject", sa.String(255), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("provider", "subject", name="uq_user_identities_subject"),
    )
    op.create_index("ix_user_identities_user_id", "user_identities", ["user_id"])
    for table in ("auth_page_settings", "user_identities"):
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")


def downgrade() -> None:
    op.drop_table("user_identities")
    op.drop_table("auth_page_settings")
