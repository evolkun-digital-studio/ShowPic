"""Free trials, the subscription popup's settings and its events.

Additive, and it starts no trial: accounts that already exist get no workspace_trials row, so they never expire.
Row level security is on with no policy, so on Supabase only the server's own connection can read these tables.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision = "0036"
down_revision = "0035"
branch_labels = None
depends_on = None

TABLES = ("subscription_settings", "workspace_trials", "popup_events")


def upgrade() -> None:
    # Supabase received these tables before this file was renumbered
    if sa.inspect(op.get_bind()).has_table("subscription_settings"):
        return
    settings = op.create_table(
        "subscription_settings",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=False),
        sa.Column("published", JSONB(none_as_null=True)),  # NULL = the defaults in app.modules.subscriptions.config
        sa.Column("draft", JSONB(none_as_null=True)),
        sa.Column("revision", sa.Integer(), server_default="1", nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True)),
        sa.Column("published_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("id = 1", name="ck_subscription_settings_singleton"),
    )
    op.bulk_insert(settings, [{"id": 1, "revision": 1}])
    op.create_table(
        "workspace_trials",
        sa.Column("workspace_id", UUID(as_uuid=True), sa.ForeignKey("workspaces.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("credits_granted", sa.Integer(), nullable=False),
        sa.CheckConstraint("ends_at > started_at", name="ck_workspace_trials_dates"),
        sa.CheckConstraint("credits_granted >= 0", name="ck_workspace_trials_credits"),
    )
    op.create_index("ix_workspace_trials_ends_at", "workspace_trials", ["ends_at"])
    op.create_table(
        "popup_events",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE")),
        sa.Column("workspace_id", UUID(as_uuid=True), sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("state", sa.String(20)),
        sa.Column("device", sa.String(10)),
        sa.Column("session", sa.String(40)),  # a hash naming one login, never the token
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("kind IN ('impression', 'pro', 'trial', 'dismiss', 'converted')", name="ck_popup_events_kind"),
    )
    op.create_index("ix_popup_events_user", "popup_events", ["user_id", "kind", "created_at"])
    op.create_index("ix_popup_events_workspace", "popup_events", ["workspace_id"])
    op.create_index("ix_popup_events_created_at", "popup_events", ["created_at"])
    for table in TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")


def downgrade() -> None:
    for table in reversed(TABLES):
        op.drop_table(table)
