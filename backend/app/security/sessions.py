"""Revocable sessions. An access token is a short-lived name for a row in user_sessions, and core.security reads that row
on every request, so a revocation, a block or a role change applies to the very next one.

Customers also hold a refresh token (HttpOnly cookie) that changes at every use. Presenting one that was already
replaced means two parties hold it: the whole session ends. Administrators get no refresh token: their session ends
after `admin_idle_minutes` without activity and after `admin_session_hours` in any case.
"""

import secrets
import uuid
from datetime import UTC, datetime, timedelta

import jwt
from sqlalchemy import select, update

from app.core.config import settings
from app.core.errors import AppError
from app.db.models import Member, User
from app.security import policy, records
from app.security.context import client, keyed_hash
from app.security.models import UserSession

ALGORITHM = "HS256"
# Two tabs can refresh with the same cookie at the same moment; the slower one is not a thief
ROTATION_GRACE = timedelta(seconds=30)


def access_token(session: UserSession, workspace_id: uuid.UUID | None = None) -> str:
    now = datetime.now(UTC)
    lifetime = now + timedelta(minutes=settings.access_token_minutes)
    claims = {
        "sub": str(session.user_id),
        "sid": str(session.id),
        "kind": session.kind,
        "iat": now,
        "exp": session.expires_at if session.kind == "admin" else min(lifetime, session.expires_at),
    }
    if workspace_id:
        claims["ws"] = str(workspace_id)
    return jwt.encode(claims, settings.jwt_secret, algorithm=ALGORITHM)


async def workspace_of(db, user_id: uuid.UUID) -> uuid.UUID:
    ws = await db.scalar(
        select(Member.workspace_id).where(Member.user_id == user_id).order_by(Member.created_at).limit(1)
    )
    if ws is None:
        raise AppError("no_workspace", "User has no workspace", 403)
    return ws


async def start(db, user: User, *, kind: str, method: str, mfa: bool) -> tuple[UserSession, str | None]:
    """(session, refresh token). The id is always new, so nothing known before the login names the session."""
    rules, now, c = await policy.read(db), datetime.now(UTC), client()
    refresh = secrets.token_urlsafe(32) if kind == "user" else None
    lifetime = timedelta(days=rules.user_session_days) if kind == "user" else timedelta(hours=rules.admin_session_hours)
    session = UserSession(
        id=uuid.uuid4(),
        user_id=user.id,
        kind=kind,
        auth_method=method,
        expires_at=now + lifetime,
        created_at=now,
        last_seen_at=now,
        mfa_at=now if mfa else None,
        recent_auth_at=now,
        user_agent=c.user_agent,
        ip=c.ip,
        refresh_hash=keyed_hash(refresh, "refresh") if refresh else None,
        rotated_at=now if refresh else None,
    )
    db.add(session)
    user.last_login_at = user.last_active_at = now
    records.login_event(
        db, "login", success=True, surface=kind, user_id=user.id, method=method, mfa=mfa, session_id=session.id
    )
    if kind == "admin":
        records.audit(db, "admin_login", "user", user.id, actor_id=user.id, after={"method": method, "mfa": mfa})
    return session, f"{session.id}.{refresh}" if refresh else None


async def revoke(db, *where, reason: str, by: uuid.UUID | None = None) -> int:
    result = await db.execute(
        update(UserSession)
        .where(UserSession.revoked_at.is_(None), *where)
        .values(revoked_at=datetime.now(UTC), revoked_by=by, revoke_reason=reason[:200])
    )
    return result.rowcount


async def rotate(db, token: str | None) -> tuple[UserSession, str | None]:
    """(session, new refresh token or None inside the grace period). Commits nothing except a detected reuse."""
    expired = AppError("session_expired", "Your session has ended. Log in again.", 401)
    try:
        sid, secret = (token or "").split(".", 1)
        session = await db.get(UserSession, uuid.UUID(sid), with_for_update=True)
    except ValueError as exc:
        raise expired from exc
    now = datetime.now(UTC)
    if session is None or session.kind != "user" or session.revoked_at or session.expires_at <= now:
        raise expired
    presented = keyed_hash(secret, "refresh")
    if secrets.compare_digest(presented, session.refresh_hash or ""):
        fresh = secrets.token_urlsafe(32)
        session.previous_refresh_hash, session.refresh_hash = session.refresh_hash, keyed_hash(fresh, "refresh")
        session.rotated_at = session.last_seen_at = now
        return session, f"{session.id}.{fresh}"
    if session.previous_refresh_hash == presented and now - session.rotated_at <= ROTATION_GRACE:
        return session, None
    session.revoked_at, session.revoke_reason = now, "refresh token reused"
    await records.security_event(
        db,
        "refresh_token_reuse",
        "high",
        "A refresh token that had already been replaced was used " "again. The session was ended.",
        subject=str(session.id),
        user_id=session.user_id,
        session_id=session.id,
    )
    await db.commit()
    raise expired
