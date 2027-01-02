"""Administration and account security: sessions, permissions, restrictions, 2FA, blacklist, security events.

Additive: every new users column has a default, no row is removed and no role changes (nobody becomes super_admin here;
see app.scripts.super_admin). Code older than this revision keeps working on the new schema, so migrate first and
deploy second. Row level security is on with no policy: on Supabase only the server's own connection reads these tables.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision = "0039"
down_revision = "0038"
branch_labels = None
depends_on = None

TABLES = (
    "user_sessions",
    "login_challenges",
    "login_events",
    "admin_permission_overrides",
    "admin_invitations",
    "account_restrictions",
    "email_blacklist",
    "user_two_factor",
    "two_factor_recovery_codes",
    "security_events",
    "security_settings",
    "security_notifications",
)
USER_COLUMNS = (
    "avatar_url",
    "email_verified_at",
    "updated_at",
    "account_status",
    "status_expires_at",
    "restricted_features",
    "last_login_at",
    "last_active_at",
    "permissions_revision",
)


def _id():
    return sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()"))


def _user(name="user_id", *, nullable=False, ondelete="CASCADE"):
    return sa.Column(name, UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete=ondelete), nullable=nullable)


def _ts(name, *, now=False, nullable=True):
    return sa.Column(
        name,
        sa.DateTime(timezone=True),
        server_default=sa.func.now() if now else None,
        nullable=False if now else nullable,
    )


def upgrade() -> None:
    duplicates = (
        op.get_bind()
        .execute(
            sa.text("SELECT count(*) FROM (SELECT 1 FROM users GROUP BY lower(trim(email)) HAVING count(*) > 1) d")
        )
        .scalar()
    )
    if duplicates:
        raise RuntimeError(
            f"{duplicates} email address(es) belong to more than one account. Review and merge them, then "
            "run this migration again; nothing was changed."
        )
    op.add_column("users", sa.Column("avatar_url", sa.String(1000)))
    op.add_column("users", _ts("email_verified_at"))
    op.add_column("users", _ts("updated_at"))
    op.add_column("users", sa.Column("account_status", sa.String(12), server_default="active", nullable=False))
    op.add_column("users", _ts("status_expires_at"))
    op.add_column("users", sa.Column("restricted_features", JSONB(), server_default="[]", nullable=False))
    op.add_column("users", _ts("last_login_at"))
    op.add_column("users", _ts("last_active_at"))
    op.add_column("users", sa.Column("permissions_revision", sa.Integer(), server_default="0", nullable=False))
    op.drop_constraint("ck_users_site_role", "users", type_="check")
    op.create_check_constraint("ck_users_site_role", "users", "site_role IN ('user', 'admin', 'super_admin')")
    op.create_check_constraint(
        "ck_users_account_status", "users", "account_status IN ('active', 'restricted', 'suspended', 'blocked')"
    )
    op.create_index("uq_users_email_normalized", "users", [sa.text("lower(email)")], unique=True)
    op.create_index("ix_users_created_at", "users", ["created_at"])
    op.create_index("ix_users_last_login_at", "users", ["last_login_at"])
    op.create_index("ix_users_last_active_at", "users", ["last_active_at"])
    op.create_index(
        "ix_users_not_active", "users", ["account_status"], postgresql_where=sa.text("account_status <> 'active'")
    )
    op.create_index("ix_users_staff", "users", ["site_role"], postgresql_where=sa.text("site_role <> 'user'"))

    op.create_table(
        "user_sessions",
        _id(),
        _user(),
        sa.Column("kind", sa.String(8), nullable=False),
        sa.Column("auth_method", sa.String(20), nullable=False),
        _ts("created_at", now=True),
        _ts("last_seen_at", now=True),
        _ts("expires_at", nullable=False),
        _ts("mfa_at"),
        _ts("recent_auth_at"),
        sa.Column("user_agent", sa.String(300)),
        sa.Column("ip", sa.String(45)),
        sa.Column("refresh_hash", sa.String(64)),
        sa.Column("previous_refresh_hash", sa.String(64)),
        _ts("rotated_at"),
        _ts("revoked_at"),
        _user("revoked_by", nullable=True, ondelete="SET NULL"),
        sa.Column("revoke_reason", sa.String(200)),
        sa.CheckConstraint("kind IN ('user', 'admin')", name="ck_user_sessions_kind"),
    )
    op.create_index("ix_user_sessions_user", "user_sessions", ["user_id", "created_at"])
    op.create_index(
        "ix_user_sessions_open", "user_sessions", ["last_seen_at"], postgresql_where=sa.text("revoked_at IS NULL")
    )
    op.create_index("ix_user_sessions_expires_at", "user_sessions", ["expires_at"])
    op.create_table(
        "login_challenges",
        _id(),
        _user(),
        sa.Column("secret_hash", sa.String(64), nullable=False),
        sa.Column("kind", sa.String(8), nullable=False),
        sa.Column("purpose", sa.String(8), nullable=False),
        sa.Column("auth_method", sa.String(20), nullable=False),
        sa.Column("attempts", sa.Integer(), server_default="0", nullable=False),
        _ts("created_at", now=True),
        _ts("expires_at", nullable=False),
        _ts("used_at"),
        sa.CheckConstraint("purpose IN ('verify', 'enroll')", name="ck_login_challenges_purpose"),
    )
    op.create_index("ix_login_challenges_expires_at", "login_challenges", ["expires_at"])
    op.create_index("ix_login_challenges_user", "login_challenges", ["user_id"])
    op.create_table(
        "login_events",
        _id(),
        _user(nullable=True),
        sa.Column("email_hash", sa.String(64)),  # keyed hash: an address without an account is never stored readable
        sa.Column("event", sa.String(30), nullable=False),
        sa.Column("success", sa.Boolean(), nullable=False),
        sa.Column("surface", sa.String(8), nullable=False),
        sa.Column("auth_method", sa.String(20)),
        sa.Column("mfa", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("reason", sa.String(60)),
        sa.Column("session_id", UUID(as_uuid=True)),
        sa.Column("user_agent", sa.String(300)),
        sa.Column("ip", sa.String(45)),
        sa.Column("request_id", sa.String(64)),
        _ts("created_at", now=True),
    )
    op.create_index("ix_login_events_user", "login_events", ["user_id", "created_at"])
    op.create_index("ix_login_events_email", "login_events", ["email_hash", "created_at"])
    op.create_index("ix_login_events_created_at", "login_events", ["created_at"])
    op.create_table(
        "admin_permission_overrides",
        sa.Column("user_id", UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("permission", sa.String(60), primary_key=True),
        sa.Column("allowed", sa.Boolean(), nullable=False),
        _user("changed_by", nullable=True, ondelete="SET NULL"),
        _ts("changed_at", now=True),
    )
    op.create_table(
        "admin_invitations",
        _id(),
        sa.Column("email", sa.String(320), nullable=False),
        sa.Column("name", sa.String(200)),
        sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
        _user("invited_by", nullable=True, ondelete="SET NULL"),
        _ts("created_at", now=True),
        _ts("expires_at", nullable=False),
        _ts("accepted_at"),
        _ts("revoked_at"),
    )
    op.create_index(
        "uq_admin_invitations_open",
        "admin_invitations",
        [sa.text("lower(email)")],
        unique=True,
        postgresql_where=sa.text("accepted_at IS NULL AND revoked_at IS NULL"),
    )
    op.create_table(
        "account_restrictions",
        _id(),
        _user(),
        sa.Column("action", sa.String(20), nullable=False),
        sa.Column("previous_status", sa.String(12), nullable=False),
        sa.Column("new_status", sa.String(12), nullable=False),
        sa.Column("features", JSONB(), server_default="[]", nullable=False),
        sa.Column("reason", sa.String(500), nullable=False),
        _user("admin_id", nullable=True, ondelete="SET NULL"),
        _ts("created_at", now=True),
        _ts("expires_at"),
        _ts("ended_at"),
        _user("ended_by", nullable=True, ondelete="SET NULL"),
        sa.Column("end_reason", sa.String(500)),
    )
    op.create_index("ix_account_restrictions_user", "account_restrictions", ["user_id", "created_at"])
    op.create_index(
        "uq_account_restrictions_open",
        "account_restrictions",
        ["user_id"],
        unique=True,
        postgresql_where=sa.text("ended_at IS NULL"),
    )
    op.create_table(
        "email_blacklist",
        _id(),
        sa.Column("email", sa.String(320), nullable=False),
        _user(nullable=True, ondelete="SET NULL"),
        sa.Column("reason", sa.String(500), nullable=False),
        _user("created_by", nullable=True, ondelete="SET NULL"),
        _ts("created_at", now=True),
        _ts("expires_at"),
        _ts("removed_at"),
        _user("removed_by", nullable=True, ondelete="SET NULL"),
        sa.Column("removal_reason", sa.String(500)),
        sa.CheckConstraint("email = lower(email)", name="ck_email_blacklist_normalized"),
    )
    op.create_index(
        "uq_email_blacklist_open",
        "email_blacklist",
        ["email"],
        unique=True,
        postgresql_where=sa.text("removed_at IS NULL"),
    )
    op.create_index("ix_email_blacklist_created_at", "email_blacklist", ["created_at"])
    op.create_table(
        "user_two_factor",
        sa.Column("user_id", UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("secret", sa.String(400)),
        sa.Column("pending_secret", sa.String(400)),  # encrypted, never plaintext
        sa.Column("last_step", sa.BigInteger(), server_default="0", nullable=False),
        _ts("enabled_at"),
        _ts("pending_at"),
    )
    op.create_table(
        "two_factor_recovery_codes",
        _id(),
        _user(),
        sa.Column("code_hash", sa.String(64), nullable=False),
        _ts("created_at", now=True),
        _ts("used_at"),
        sa.UniqueConstraint("user_id", "code_hash", name="uq_recovery_code"),
    )
    op.create_table(
        "security_events",
        _id(),
        _user(nullable=True, ondelete="SET NULL"),
        sa.Column("type", sa.String(40), nullable=False),
        sa.Column("severity", sa.String(8), nullable=False),
        sa.Column("reason", sa.String(500), nullable=False),
        sa.Column("details", JSONB(), server_default="{}", nullable=False),
        sa.Column("session_id", UUID(as_uuid=True)),
        sa.Column("request_id", sa.String(64)),
        sa.Column("dedup_key", sa.String(200), nullable=False, unique=True),
        sa.Column("occurrences", sa.Integer(), server_default="1", nullable=False),
        sa.Column("status", sa.String(16), server_default="open", nullable=False),
        _user("reviewed_by", nullable=True, ondelete="SET NULL"),
        _ts("reviewed_at"),
        sa.Column("resolution", sa.String(500)),
        _ts("created_at", now=True),
        _ts("last_seen_at", now=True),
        sa.CheckConstraint("severity IN ('low', 'medium', 'high', 'critical')", name="ck_security_events_severity"),
        sa.CheckConstraint(
            "status IN ('open', 'under_review', 'resolved', 'false_positive')", name="ck_security_events_status"
        ),
    )
    op.create_index("ix_security_events_queue", "security_events", ["status", "severity", "last_seen_at"])
    op.create_index("ix_security_events_user", "security_events", ["user_id", "created_at"])
    op.create_index("ix_security_events_created_at", "security_events", ["created_at"])
    settings = op.create_table(
        "security_settings",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=False),
        sa.Column("config", JSONB(), server_default="{}", nullable=False),
        sa.Column("revision", sa.Integer(), server_default="1", nullable=False),
        _ts("updated_at"),
        _user("updated_by", nullable=True, ondelete="SET NULL"),
        sa.CheckConstraint("id = 1", name="ck_security_settings_singleton"),
    )
    op.bulk_insert(settings, [{"id": 1}])
    op.create_table(
        "security_notifications",
        _id(),
        sa.Column("email", sa.String(320), nullable=False),
        sa.Column("subject", sa.String(200), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("dedup_key", sa.String(200), nullable=False, unique=True),
        sa.Column("status", sa.String(10), server_default="pending", nullable=False),
        sa.Column("attempts", sa.Integer(), server_default="0", nullable=False),
        _ts("created_at", now=True),
        _ts("sent_at"),
    )
    op.create_index(
        "ix_security_notifications_pending",
        "security_notifications",
        ["created_at"],
        postgresql_where=sa.text("status = 'pending'"),
    )

    op.add_column("audit_log", sa.Column("reason", sa.String(500)))
    op.add_column("audit_log", sa.Column("request_id", sa.String(64)))
    op.create_index("ix_audit_log_created_at", "audit_log", ["created_at"])
    op.create_index("ix_audit_log_actor", "audit_log", ["actor_id", "created_at"])
    op.create_index("ix_audit_log_entity", "audit_log", ["entity", "entity_id", "created_at"])
    # Append-only for every role, the table's owner included. Approved retention work has to say so in its transaction:
    #   SET LOCAL app.audit_retention = 'approved'
    op.execute("""
        CREATE FUNCTION audit_log_append_only() RETURNS trigger LANGUAGE plpgsql SET search_path = '' AS $$
        BEGIN
          IF current_setting('app.audit_retention', true) = 'approved' THEN
            IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
          END IF;
          RAISE EXCEPTION 'audit_log is append-only' USING ERRCODE = 'insufficient_privilege';
        END $$
    """)
    op.execute(
        "CREATE TRIGGER audit_log_no_change BEFORE UPDATE OR DELETE ON audit_log "
        "FOR EACH ROW EXECUTE FUNCTION audit_log_append_only()"
    )
    op.execute(
        "CREATE TRIGGER audit_log_no_truncate BEFORE TRUNCATE ON audit_log "
        "FOR EACH STATEMENT EXECUTE FUNCTION audit_log_append_only()"
    )
    existing = set(sa.inspect(op.get_bind()).get_table_names())
    for table in {*TABLES, "audit_log", "users", "user_identities"} & existing:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")


def downgrade() -> None:
    """Drops the security records (sessions, 2FA enrolments, restrictions). Accounts and audit rows stay. super_admin
    becomes admin, because older code only knows that role. RLS stays on: it was harmless before and is safer."""
    op.execute("DROP TRIGGER audit_log_no_truncate ON audit_log")
    op.execute("DROP TRIGGER audit_log_no_change ON audit_log")
    op.execute("DROP FUNCTION audit_log_append_only()")
    for index in ("ix_audit_log_entity", "ix_audit_log_actor", "ix_audit_log_created_at"):
        op.drop_index(index, table_name="audit_log")
    op.drop_column("audit_log", "request_id")
    op.drop_column("audit_log", "reason")
    for table in reversed(TABLES):
        op.drop_table(table)
    for index in (
        "ix_users_staff",
        "ix_users_not_active",
        "ix_users_last_active_at",
        "ix_users_last_login_at",
        "ix_users_created_at",
        "uq_users_email_normalized",
    ):
        op.drop_index(index, table_name="users")
    op.drop_constraint("ck_users_account_status", "users", type_="check")
    op.drop_constraint("ck_users_site_role", "users", type_="check")
    op.execute("UPDATE users SET site_role = 'admin' WHERE site_role = 'super_admin'")
    op.create_check_constraint("ck_users_site_role", "users", "site_role IN ('user', 'admin')")
    for column in reversed(USER_COLUMNS):
        op.drop_column("users", column)
