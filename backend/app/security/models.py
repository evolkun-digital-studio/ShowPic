"""Tables of migration 0039. The migration holds the indexes and constraints; these classes are what the code uses."""

import uuid
from datetime import datetime

from sqlalchemy import BigInteger, Boolean, DateTime, ForeignKey, Integer, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.models import Base, created_at_col, uuid_pk


def _time(**kw):
    return mapped_column(DateTime(timezone=True), **kw)


def _user(ondelete="CASCADE", **kw):
    return mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete=ondelete), **kw)


class UserSession(Base):
    """One sign-in on one device. Access tokens only name it, so revoking this row ends access at the next request."""

    __tablename__ = "user_sessions"
    id: Mapped[uuid.UUID] = uuid_pk()
    user_id: Mapped[uuid.UUID] = _user(nullable=False)
    kind: Mapped[str] = mapped_column(String(8), nullable=False)  # user | admin
    auth_method: Mapped[str] = mapped_column(String(20), nullable=False)
    created_at: Mapped[datetime] = created_at_col()
    last_seen_at: Mapped[datetime] = created_at_col()
    expires_at: Mapped[datetime] = _time(nullable=False)
    mfa_at: Mapped[datetime | None] = _time()
    recent_auth_at: Mapped[datetime | None] = _time()
    user_agent: Mapped[str | None] = mapped_column(String(300))
    ip: Mapped[str | None] = mapped_column(String(45))
    refresh_hash: Mapped[str | None] = mapped_column(String(64))
    previous_refresh_hash: Mapped[str | None] = mapped_column(String(64))
    rotated_at: Mapped[datetime | None] = _time()
    revoked_at: Mapped[datetime | None] = _time()
    revoked_by: Mapped[uuid.UUID | None] = _user("SET NULL")
    revoke_reason: Mapped[str | None] = mapped_column(String(200))


class LoginChallenge(Base):
    """The password (or Google) was right; the authenticator code is still missing. Grants nothing by itself."""

    __tablename__ = "login_challenges"
    id: Mapped[uuid.UUID] = uuid_pk()
    user_id: Mapped[uuid.UUID] = _user(nullable=False)
    secret_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    kind: Mapped[str] = mapped_column(String(8), nullable=False)
    purpose: Mapped[str] = mapped_column(String(8), nullable=False)  # verify | enroll
    auth_method: Mapped[str] = mapped_column(String(20), nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_at: Mapped[datetime] = created_at_col()
    expires_at: Mapped[datetime] = _time(nullable=False)
    used_at: Mapped[datetime | None] = _time()


class LoginEvent(Base):
    __tablename__ = "login_events"
    id: Mapped[uuid.UUID] = uuid_pk()
    user_id: Mapped[uuid.UUID | None] = _user()
    email_hash: Mapped[str | None] = mapped_column(String(64))
    event: Mapped[str] = mapped_column(String(30), nullable=False)
    success: Mapped[bool] = mapped_column(Boolean, nullable=False)
    surface: Mapped[str] = mapped_column(String(8), nullable=False)
    auth_method: Mapped[str | None] = mapped_column(String(20))
    mfa: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    reason: Mapped[str | None] = mapped_column(String(60))
    session_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    user_agent: Mapped[str | None] = mapped_column(String(300))
    ip: Mapped[str | None] = mapped_column(String(45))
    request_id: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = created_at_col()


class PermissionOverride(Base):
    """Only differences from the role's defaults are stored, so a new module never touches anyone's revocations."""

    __tablename__ = "admin_permission_overrides"
    user_id: Mapped[uuid.UUID] = _user(primary_key=True)
    permission: Mapped[str] = mapped_column(String(60), primary_key=True)
    allowed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    changed_by: Mapped[uuid.UUID | None] = _user("SET NULL")
    changed_at: Mapped[datetime] = created_at_col()


class AdminInvitation(Base):
    __tablename__ = "admin_invitations"
    id: Mapped[uuid.UUID] = uuid_pk()
    email: Mapped[str] = mapped_column(String(320), nullable=False)
    name: Mapped[str | None] = mapped_column(String(200))
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    invited_by: Mapped[uuid.UUID | None] = _user("SET NULL")
    created_at: Mapped[datetime] = created_at_col()
    expires_at: Mapped[datetime] = _time(nullable=False)
    accepted_at: Mapped[datetime | None] = _time()
    revoked_at: Mapped[datetime | None] = _time()


class AccountRestriction(Base):
    """History of restrict, suspend, block and reactivate. At most one row per account is open."""

    __tablename__ = "account_restrictions"
    id: Mapped[uuid.UUID] = uuid_pk()
    user_id: Mapped[uuid.UUID] = _user(nullable=False)
    action: Mapped[str] = mapped_column(String(20), nullable=False)
    previous_status: Mapped[str] = mapped_column(String(12), nullable=False)
    new_status: Mapped[str] = mapped_column(String(12), nullable=False)
    features: Mapped[list] = mapped_column(JSONB, default=list, nullable=False)
    reason: Mapped[str] = mapped_column(String(500), nullable=False)
    admin_id: Mapped[uuid.UUID | None] = _user("SET NULL")
    created_at: Mapped[datetime] = created_at_col()
    expires_at: Mapped[datetime | None] = _time()
    ended_at: Mapped[datetime | None] = _time()
    ended_by: Mapped[uuid.UUID | None] = _user("SET NULL")
    end_reason: Mapped[str | None] = mapped_column(String(500))


class BlacklistedEmail(Base):
    __tablename__ = "email_blacklist"
    id: Mapped[uuid.UUID] = uuid_pk()
    email: Mapped[str] = mapped_column(String(320), nullable=False)
    user_id: Mapped[uuid.UUID | None] = _user("SET NULL")
    reason: Mapped[str] = mapped_column(String(500), nullable=False)
    created_by: Mapped[uuid.UUID | None] = _user("SET NULL")
    created_at: Mapped[datetime] = created_at_col()
    expires_at: Mapped[datetime | None] = _time()
    removed_at: Mapped[datetime | None] = _time()
    removed_by: Mapped[uuid.UUID | None] = _user("SET NULL")
    removal_reason: Mapped[str | None] = mapped_column(String(500))


class TwoFactor(Base):
    """`secret` and `pending_secret` are encrypted (app.security.totp). No row, or no enabled_at = not enabled."""

    __tablename__ = "user_two_factor"
    user_id: Mapped[uuid.UUID] = _user(primary_key=True)
    secret: Mapped[str | None] = mapped_column(String(400))
    pending_secret: Mapped[str | None] = mapped_column(String(400))
    last_step: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    enabled_at: Mapped[datetime | None] = _time()
    pending_at: Mapped[datetime | None] = _time()


class RecoveryCode(Base):
    __tablename__ = "two_factor_recovery_codes"
    id: Mapped[uuid.UUID] = uuid_pk()
    user_id: Mapped[uuid.UUID] = _user(nullable=False)
    code_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = created_at_col()
    used_at: Mapped[datetime | None] = _time()


class SecurityEvent(Base):
    __tablename__ = "security_events"
    id: Mapped[uuid.UUID] = uuid_pk()
    user_id: Mapped[uuid.UUID | None] = _user("SET NULL")
    type: Mapped[str] = mapped_column(String(40), nullable=False)
    severity: Mapped[str] = mapped_column(String(8), nullable=False)
    reason: Mapped[str] = mapped_column(String(500), nullable=False)
    details: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    session_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    request_id: Mapped[str | None] = mapped_column(String(64))
    dedup_key: Mapped[str] = mapped_column(String(200), nullable=False, unique=True)
    occurrences: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    status: Mapped[str] = mapped_column(String(16), default="open", nullable=False)
    reviewed_by: Mapped[uuid.UUID | None] = _user("SET NULL")
    reviewed_at: Mapped[datetime | None] = _time()
    resolution: Mapped[str | None] = mapped_column(String(500))
    created_at: Mapped[datetime] = created_at_col()
    last_seen_at: Mapped[datetime] = created_at_col()


class SecuritySettings(Base):
    __tablename__ = "security_settings"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    config: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    revision: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    updated_at: Mapped[datetime | None] = _time(onupdate=func.now())
    updated_by: Mapped[uuid.UUID | None] = _user("SET NULL")


class SecurityNotification(Base):
    """Outgoing security mail, written with the change it reports and sent by the worker afterwards."""

    __tablename__ = "security_notifications"
    id: Mapped[uuid.UUID] = uuid_pk()
    email: Mapped[str] = mapped_column(String(320), nullable=False)
    subject: Mapped[str] = mapped_column(String(200), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    dedup_key: Mapped[str] = mapped_column(String(200), nullable=False, unique=True)
    status: Mapped[str] = mapped_column(String(10), default="pending", nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_at: Mapped[datetime] = created_at_col()
    sent_at: Mapped[datetime | None] = _time()
