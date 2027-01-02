"""Who is asking and what they may do. Every protected endpoint depends on one of:

  current_user, require_role(...)   a customer session
  allowed("image_generation", ...)  the same, and the account is not restricted from these features
  permit("blogs.edit")              an administrator session that holds this permission
  permit("users.block", fresh=True) the same, confirmed with an authenticator code in the last ten minutes

Session, account status, blacklist, role and permissions are read in ONE query per request, on the request's own
connection, and are never cached: the connection pool may hold a single connection (docs/SUPABASE.md), and a revocation
has to count for the next request. 401 = who are you, 403 = you may not.
"""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import bcrypt
import jwt
from fastapi import Depends, Header, Query
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.core.config import settings
from app.core.errors import AppError
from app.db.session import get_db
from app.security import accounts, permissions, policy, records

ALGORITHM = "HS256"
ACTIVITY_INTERVAL = timedelta(minutes=5)  # how often a session's activity is written
ADMIN_ACTIVITY_INTERVAL = timedelta(minutes=1)
STEP_UP_WINDOW = timedelta(minutes=10)
# Checked when an address has no account, so that answer takes as long as a wrong password
_NO_ACCOUNT = bcrypt.hashpw(b"no such account", bcrypt.gensalt()).decode()


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()


def verify_password(password: str, hashed: str) -> bool:
    return bcrypt.checkpw(password.encode(), hashed.encode())


async def password_matches(password: str, hashed: str | None) -> bool:
    """In a thread: bcrypt takes ~200 ms and would hold up every other request."""
    return await run_in_threadpool(verify_password, password, hashed or _NO_ACCOUNT) and hashed is not None


def decode_token(token: str) -> dict:
    try:
        claims = jwt.decode(token, settings.jwt_secret, algorithms=[ALGORITHM], options={"require": ["exp", "sub", "sid", "kind"]})
        return {**claims, "sub": uuid.UUID(claims["sub"]), "sid": uuid.UUID(claims["sid"])}
    except (jwt.PyJWTError, ValueError, TypeError, AttributeError) as exc:
        raise AppError("unauthorized", "Invalid or expired token", 401) from exc


@dataclass
class CurrentUser:
    user_id: uuid.UUID
    workspace_id: uuid.UUID
    role: str
    session_id: uuid.UUID | None = None
    restricted: frozenset[str] = frozenset()


@dataclass
class CurrentAdmin:
    user_id: uuid.UUID
    email: str
    role: str = permissions.ADMIN
    name: str | None = None
    session_id: uuid.UUID | None = None
    permissions: frozenset[str] = frozenset()
    fresh_until: datetime | None = None

    def can(self, permission: str) -> bool:
        return permission in self.permissions


_SESSION = f"""
SELECT u.email, u.name, u.site_role, u.restricted_features, s.kind, s.last_seen_at, s.mfa_at, s.recent_auth_at,
       s.revoked_at IS NULL AND s.expires_at > now() AS open, {accounts.STATUS_SQL} AS status,
       {accounts.BLACKLISTED_SQL} AS blacklisted, %s
FROM user_sessions s JOIN users u ON u.id = s.user_id WHERE s.id = :sid AND s.user_id = :uid
"""
_USER = text(_SESSION % "(SELECT m.role FROM members m WHERE m.user_id = u.id AND m.workspace_id = :ws) AS member_role")
_ADMIN = text(_SESSION % """
       EXISTS (SELECT 1 FROM user_two_factor f WHERE f.user_id = u.id AND f.enabled_at IS NOT NULL) AS enrolled,
       (SELECT (c.config->>'admin_idle_minutes')::int FROM security_settings c WHERE c.id = 1) AS idle_minutes,
       (SELECT jsonb_object_agg(o.permission, o.allowed) FROM admin_permission_overrides o WHERE o.user_id = u.id) AS overrides""")


async def _session(db: AsyncSession, query, claims: dict, kind: str, **params):
    if claims["kind"] != kind:
        message = "Administrator session required" if kind == "admin" else "This session is for site administration"
        raise AppError("forbidden", message, 403)
    row = (await db.execute(query, {"sid": claims["sid"], "uid": claims["sub"], **params})).one_or_none()
    if row is None or not row.open or row.kind != kind:
        raise AppError("unauthorized", "Your session has ended. Log in again.", 401)
    if row.blacklisted or row.status in ("suspended", "blocked"):
        raise AppError("account_unavailable", "This account cannot be used right now. Contact the Drapecam team.", 401)
    return row


async def _touch(db: AsyncSession, row, claims: dict, interval: timedelta) -> None:
    if row.last_seen_at > datetime.now(UTC) - interval:
        return
    # SKIP LOCKED: parallel requests of one page must not queue up behind each other for a timestamp
    await db.execute(text("UPDATE user_sessions SET last_seen_at = now() WHERE id = (SELECT id FROM user_sessions WHERE id = :sid "
                          "FOR UPDATE SKIP LOCKED)"), {"sid": claims["sid"]})
    await db.execute(text("UPDATE users SET last_active_at = now() WHERE id = (SELECT id FROM users WHERE id = :uid "
                          "FOR UPDATE SKIP LOCKED)"), {"uid": claims["sub"]})
    await db.commit()


def _bearer(authorization: str | None, missing: str) -> str:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise AppError("unauthorized", missing, 401)
    return authorization.split(" ", 1)[1]


async def _resolve(token: str, db: AsyncSession) -> CurrentUser:
    claims = decode_token(token)
    try:
        workspace_id = uuid.UUID(claims["ws"]) if claims["kind"] == "user" else None
    except (KeyError, ValueError) as exc:
        raise AppError("unauthorized", "Invalid or expired token", 401) from exc
    row = await _session(db, _USER, claims, "user", ws=workspace_id)
    if row.member_role is None:
        raise AppError("forbidden", "Not a member of this workspace", 403)
    await _touch(db, row, claims, ACTIVITY_INTERVAL)
    restricted = frozenset(row.restricted_features) if row.status == "restricted" else frozenset()
    return CurrentUser(claims["sub"], workspace_id, row.member_role, claims["sid"], restricted)


async def current_user(
    authorization: str | None = Header(default=None), db: AsyncSession = Depends(get_db)
) -> CurrentUser:
    return await _resolve(_bearer(authorization, "Missing bearer token"), db)


async def current_user_sse(token: str = Query(...), db: AsyncSession = Depends(get_db)) -> CurrentUser:
    """EventSource cannot send headers, so the SSE endpoint takes the token as a query parameter."""
    return await _resolve(token, db)


def require_role(*roles: str):
    async def checker(user: CurrentUser = Depends(current_user)) -> CurrentUser:
        if user.role not in roles:
            raise AppError("forbidden", "Insufficient role", 403)
        return user

    return checker


def allowed(*features: str):
    """The account may use all of these (see app.security.accounts.FEATURES)."""
    assert set(features) <= set(accounts.FEATURES)

    async def checker(user: CurrentUser = Depends(current_user)) -> CurrentUser:
        if blocked := user.restricted & set(features):
            raise AppError("feature_restricted", "This feature is turned off for your account. Contact the Drapecam team.", 403,
                           {"features": sorted(blocked)})
        return user

    return checker


async def current_admin(authorization: str | None = Header(default=None), db: AsyncSession = Depends(get_db)) -> CurrentAdmin:
    """Any administrator. Endpoints should use permit(...) unless every administrator needs them."""
    claims = decode_token(_bearer(authorization, "Missing administrator session"))
    row = await _session(db, _ADMIN, claims, "admin")
    if row.site_role not in permissions.STAFF:
        raise AppError("forbidden", "Site administrator access required", 403)
    if settings.two_factor_enabled and (not row.enrolled or not row.mfa_at):  # also after a 2FA reset: the next login starts with enrolment
        raise AppError("unauthorized", "Two-factor authentication is required. Log in again.", 401)
    if row.last_seen_at <= datetime.now(UTC) - timedelta(minutes=row.idle_minutes or policy.Policy().admin_idle_minutes):
        raise AppError("unauthorized", "You were logged out after a period without activity.", 401)
    await _touch(db, row, claims, ADMIN_ACTIVITY_INTERVAL)
    return CurrentAdmin(claims["sub"], row.email, row.site_role, row.name, claims["sid"],
                        permissions.effective(row.site_role, row.overrides or {}),
                        row.recent_auth_at + STEP_UP_WINDOW if row.recent_auth_at else None)


async def deny(db: AsyncSession, admin: CurrentAdmin, permission: str) -> AppError:
    """Records the attempt (one audit row an hour per permission, repeats are counted) and returns the 403."""
    await db.rollback()
    seen = await records.security_event(
        db, "permission_denied", "medium", "An administrator requested something they have no permission for.",
        subject=f"{admin.user_id}:{permission}", user_id=admin.user_id, session_id=admin.session_id, details={"permission": permission})
    if seen == 1:
        records.audit(db, "permission_denied", "permission", permission, actor_id=admin.user_id)
    await db.commit()
    return AppError("permission_denied", "You do not have permission to do this", 403, {"permission": permission})


async def ensure(db: AsyncSession, admin: CurrentAdmin, permission: str) -> None:
    """For endpoints where the request body decides which permission is needed."""
    if not admin.can(permission):
        raise await deny(db, admin, permission)


def require_fresh(admin: CurrentAdmin) -> None:
    if not admin.fresh_until or admin.fresh_until <= datetime.now(UTC):
        raise AppError("step_up_required", "Confirm it is you with a code from your authenticator app" if settings.two_factor_enabled
                       else "Confirm it is you with your password", 403)


def permit(permission: str, *, fresh: bool = False):
    assert permission in permissions.ACTIONS, permission

    async def checker(admin: CurrentAdmin = Depends(current_admin), db: AsyncSession = Depends(get_db)) -> CurrentAdmin:
        if not admin.can(permission):
            raise await deny(db, admin, permission)
        if fresh:
            require_fresh(admin)
        return admin

    checker.permission = permission
    return checker
