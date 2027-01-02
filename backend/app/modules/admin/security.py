"""Security monitor: events and their review, sessions, the email blacklist, the audit log and the login policy."""

import uuid
from datetime import UTC, date, datetime, time, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, EmailStr, Field
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.core.errors import AppError, not_found
from app.core.security import CurrentAdmin, permit
from app.db.models import AuditLog, User
from app.db.session import get_db
from app.modules.admin.export import EXPORT_LIMIT, csv_response
from app.modules.auth.session_router import is_open, session_out
from app.security import accounts, policy, records, sessions
from app.security.models import BlacklistedEmail, SecurityEvent, SecuritySettings, UserSession

router = APIRouter(prefix="/v1/admin", tags=["admin-security"])
Page, Size = Query(default=1, ge=1), Query(default=25, ge=1, le=100)
Search = Query(default="", max_length=200)


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ReasonIn(Strict):
    reason: str = Field(min_length=3, max_length=500)


async def paged(db: AsyncSession, query, order, page: int, size: int, shape) -> dict:
    total = await db.scalar(select(func.count()).select_from(query.order_by(None).subquery()))
    rows = (await db.execute(query.order_by(*order).limit(size).offset((page - 1) * size))).all()
    return {"total": total, "items": [shape(*r) for r in rows]}


# ---------------------------------------------------------------- events
def _event(e: SecurityEvent, email: str | None, reviewer: str | None) -> dict:
    return {
        "id": e.id,
        "user_id": e.user_id,
        "email": email,
        "type": e.type,
        "severity": e.severity,
        "reason": e.reason,
        "details": e.details,
        "session_id": e.session_id,
        "request_id": e.request_id,
        "occurrences": e.occurrences,
        "status": e.status,
        "reviewed_by": reviewer,
        "reviewed_at": e.reviewed_at,
        "resolution": e.resolution,
        "created_at": e.created_at,
        "last_seen_at": e.last_seen_at,
    }


def _events():
    reviewer = aliased(User)
    return (
        select(SecurityEvent, User.email, reviewer.email)
        .outerjoin(User, User.id == SecurityEvent.user_id)
        .outerjoin(reviewer, reviewer.id == SecurityEvent.reviewed_by)
    )


@router.get("/security/events")
async def list_events(
    status: Literal["", "open", "under_review", "resolved", "false_positive"] = "",
    severity: Literal["", "low", "medium", "high", "critical"] = "",
    type: str = Query(default="", max_length=40),
    q: str = Search,
    page: int = Page,
    size: int = Size,
    _: CurrentAdmin = Depends(permit("security.view")),
    db: AsyncSession = Depends(get_db),
):
    query = _events()
    for column, value in (
        (SecurityEvent.status, status),
        (SecurityEvent.severity, severity),
        (SecurityEvent.type, type),
    ):
        if value:
            query = query.where(column == value)
    if q.strip():
        query = query.where(User.email.icontains(q.strip(), autoescape=True))
    return await paged(db, query, (SecurityEvent.last_seen_at.desc(), SecurityEvent.id), page, size, _event)


@router.get("/security/events/{event_id}")
async def get_event(
    event_id: uuid.UUID, _: CurrentAdmin = Depends(permit("security.view")), db: AsyncSession = Depends(get_db)
):
    row = (await db.execute(_events().where(SecurityEvent.id == event_id))).one_or_none()
    if row is None:
        raise not_found("Security event")
    return _event(*row)


class ReviewIn(Strict):
    status: Literal["open", "under_review", "resolved", "false_positive"]
    resolution: str = Field(default="", max_length=500)


@router.patch("/security/events/{event_id}")
async def review_event(
    event_id: uuid.UUID,
    body: ReviewIn,
    admin: CurrentAdmin = Depends(permit("security.review")),
    db: AsyncSession = Depends(get_db),
):
    event = await db.get(SecurityEvent, event_id, with_for_update=True)
    if event is None:
        raise not_found("Security event")
    if body.status in ("resolved", "false_positive") and not body.resolution:
        raise AppError("reason_required", "Write down what you found", 422)
    if event.user_id == admin.user_id and admin.role != "super_admin":
        raise AppError("own_account", "Somebody else has to review an event about your own account", 403)
    before = event.status
    event.status, event.reviewed_by, event.reviewed_at = body.status, admin.user_id, func.now()
    event.resolution = body.resolution or event.resolution
    records.audit(
        db,
        "security_event_reviewed",
        "security_event",
        event.id,
        actor_id=admin.user_id,
        reason=body.resolution or None,
        before={"status": before},
        after={"status": body.status},
    )
    await db.commit()
    return _event(
        *(
            await db.execute(_events().where(SecurityEvent.id == event_id).execution_options(populate_existing=True))
        ).one()
    )


# ---------------------------------------------------------------- sessions
@router.get("/sessions")
async def list_sessions(
    kind: Literal["", "user", "admin"] = "",
    q: str = Search,
    page: int = Page,
    size: int = Size,
    admin: CurrentAdmin = Depends(permit("sessions.view")),
    db: AsyncSession = Depends(get_db),
):
    query = select(UserSession, User.email).join(User, User.id == UserSession.user_id).where(*is_open())
    if kind:
        query = query.where(UserSession.kind == kind)
    if q.strip():
        query = query.where(User.email.icontains(q.strip(), autoescape=True))
    return await paged(
        db,
        query,
        (UserSession.last_seen_at.desc(), UserSession.id),
        page,
        size,
        lambda s, email: {**session_out(s, admin.session_id), "user_id": s.user_id, "email": email},
    )


@router.post("/sessions/{session_id}/revoke")
async def revoke_session(
    session_id: uuid.UUID,
    body: ReasonIn,
    admin: CurrentAdmin = Depends(permit("sessions.revoke")),
    db: AsyncSession = Depends(get_db),
):
    session = await db.get(UserSession, session_id)
    if session is None:
        raise not_found("Session")
    if session.user_id != admin.user_id:
        await accounts.target(db, admin, session.user_id)
    ended = await sessions.revoke(db, UserSession.id == session_id, reason=body.reason, by=admin.user_id)
    if ended:
        records.audit(
            db,
            "session_revoked",
            "user",
            session.user_id,
            actor_id=admin.user_id,
            reason=body.reason,
            after={"session_id": str(session_id)},
        )
        await db.commit()
    return {"ended": ended}


@router.post("/users/{user_id}/sessions/revoke")
async def revoke_user_sessions(
    user_id: uuid.UUID,
    body: ReasonIn,
    admin: CurrentAdmin = Depends(permit("sessions.revoke", fresh=True)),
    db: AsyncSession = Depends(get_db),
):
    await accounts.target(db, admin, user_id)
    ended = await sessions.revoke(db, UserSession.user_id == user_id, reason=body.reason, by=admin.user_id)
    records.audit(
        db, "sessions_revoked", "user", user_id, actor_id=admin.user_id, reason=body.reason, after={"ended": ended}
    )
    await db.commit()
    return {"ended": ended}


# ---------------------------------------------------------------- blacklist
def _entry(b: BlacklistedEmail, by: str | None, removed_by: str | None) -> dict:
    now = datetime.now(UTC)
    return {
        "id": b.id,
        "email": b.email,
        "user_id": b.user_id,
        "reason": b.reason,
        "created_by": by,
        "created_at": b.created_at,
        "expires_at": b.expires_at,
        "active": b.removed_at is None and (b.expires_at is None or b.expires_at > now),
        "removed_at": b.removed_at,
        "removed_by": removed_by,
        "removal_reason": b.removal_reason,
    }


@router.get("/blacklist")
async def list_blacklist(
    q: str = Search,
    history: bool = False,
    page: int = Page,
    size: int = Size,
    _: CurrentAdmin = Depends(permit("blacklist.view")),
    db: AsyncSession = Depends(get_db),
):
    """`history` adds entries that were removed or have expired."""
    remover = aliased(User)
    query = (
        select(BlacklistedEmail, User.email, remover.email)
        .outerjoin(User, User.id == BlacklistedEmail.created_by)
        .outerjoin(remover, remover.id == BlacklistedEmail.removed_by)
    )
    if not history:
        query = query.where(
            BlacklistedEmail.removed_at.is_(None),
            or_(BlacklistedEmail.expires_at.is_(None), BlacklistedEmail.expires_at > func.now()),
        )
    if q.strip():
        query = query.where(BlacklistedEmail.email.icontains(q.strip(), autoescape=True))
    return await paged(db, query, (BlacklistedEmail.created_at.desc(), BlacklistedEmail.id), page, size, _entry)


class BlacklistIn(ReasonIn):
    email: EmailStr
    expires_at: datetime | None = None


@router.post("/blacklist", status_code=201)
async def add_to_blacklist(
    body: BlacklistIn,
    admin: CurrentAdmin = Depends(permit("blacklist.manage", fresh=True)),
    db: AsyncSession = Depends(get_db),
):
    if body.expires_at and body.expires_at.tzinfo is None:
        raise AppError("invalid_expiry", "The end time needs a time zone", 422)
    entry = await accounts.blacklist(db, admin, body.email, reason=body.reason, expires_at=body.expires_at)
    await db.commit()
    return {"id": entry.id, "email": entry.email, "user_id": entry.user_id}


@router.post("/blacklist/{entry_id}/remove")
async def remove_from_blacklist(
    entry_id: uuid.UUID,
    body: ReasonIn,
    admin: CurrentAdmin = Depends(permit("blacklist.manage", fresh=True)),
    db: AsyncSession = Depends(get_db),
):
    """The record stays as history. A block or suspension of the same person is not touched."""
    entry = await db.get(BlacklistedEmail, entry_id, with_for_update=True)
    if entry is None or entry.removed_at:
        raise not_found("Blacklist entry")
    if entry.user_id:
        await accounts.target(db, admin, entry.user_id)
    entry.removed_at, entry.removed_by, entry.removal_reason = func.now(), admin.user_id, body.reason
    records.audit(
        db,
        "blacklist_removed",
        "email_blacklist",
        entry.id,
        actor_id=admin.user_id,
        reason=body.reason,
        before={"email": entry.email},
    )
    await db.commit()
    return {"ok": True}


# ---------------------------------------------------------------- audit log (read only; the database refuses changes)
def _audit_query(q: str, action: str, entity: str, entity_id: str, since: date | None, until: date | None):
    query = select(AuditLog, User.email).outerjoin(User, User.id == AuditLog.actor_id)
    if q.strip():
        query = query.where(User.email.icontains(q.strip(), autoescape=True))
    for column, value in ((AuditLog.action, action), (AuditLog.entity, entity), (AuditLog.entity_id, entity_id)):
        if value:
            query = query.where(column == value)
    if since:
        query = query.where(AuditLog.created_at >= datetime.combine(since, time(), UTC))
    if until:
        query = query.where(AuditLog.created_at < datetime.combine(until, time(), UTC) + timedelta(days=1))
    return query


def _audit(row: AuditLog, email: str | None) -> dict:
    return {
        "id": row.id,
        "actor_id": row.actor_id,
        "by": email,
        "action": row.action,
        "entity": row.entity,
        "entity_id": row.entity_id,
        "before": records.redact(row.before),
        "after": records.redact(row.after),
        "reason": row.reason,
        "request_id": row.request_id,
        "created_at": row.created_at,
    }


def audit_filters(
    q: str = Search,
    action: str = Query(default="", max_length=100),
    entity: str = Query(default="", max_length=100),
    entity_id: str = Query(default="", max_length=100),
    since: date | None = None,
    until: date | None = None,
):
    return _audit_query(q, action, entity, entity_id, since, until)


@router.get("/audit-logs")
async def list_audit(
    query=Depends(audit_filters),
    page: int = Page,
    size: int = Size,
    _: CurrentAdmin = Depends(permit("audit_logs.view")),
    db: AsyncSession = Depends(get_db),
):
    return await paged(db, query, (AuditLog.created_at.desc(), AuditLog.id), page, size, _audit)


@router.get("/audit-logs/actions")
async def audit_actions(_: CurrentAdmin = Depends(permit("audit_logs.view")), db: AsyncSession = Depends(get_db)):
    return (await db.scalars(select(AuditLog.action).distinct().order_by(AuditLog.action))).all()


@router.get("/audit-logs/export")
async def export_audit(
    query=Depends(audit_filters),
    admin: CurrentAdmin = Depends(permit("audit_logs.export", fresh=True)),
    db: AsyncSession = Depends(get_db),
):
    rows = [
        _audit(*r) for r in (await db.execute(query.order_by(AuditLog.created_at.desc()).limit(EXPORT_LIMIT))).all()
    ]
    records.audit(db, "audit_exported", "audit_log", None, actor_id=admin.user_id, after={"rows": len(rows)})
    await db.commit()
    keys = ["created_at", "by", "action", "entity", "entity_id", "reason", "before", "after", "request_id"]
    return csv_response("drapecam-audit-log", keys, ([r[k] for k in keys] for r in rows))


# ---------------------------------------------------------------- policy
@router.get("/security/settings")
async def get_settings(
    _: CurrentAdmin = Depends(permit("security_settings.manage")), db: AsyncSession = Depends(get_db)
):
    row = await db.get(SecuritySettings, 1)
    return {
        **policy.Policy.model_validate(row.config).model_dump(),
        "revision": row.revision,
        "updated_at": row.updated_at,
    }


class PolicyIn(policy.Policy):
    model_config = ConfigDict(extra="forbid")
    expected_revision: int = Field(ge=1)


@router.put("/security/settings")
async def put_settings(
    body: PolicyIn,
    admin: CurrentAdmin = Depends(permit("security_settings.manage", fresh=True)),
    db: AsyncSession = Depends(get_db),
):
    """Session lengths apply to new logins. Requiring 2FA for everyone ends customer sessions that never used it."""
    row = await db.get(SecuritySettings, 1, with_for_update=True)
    if row.revision != body.expected_revision:
        raise AppError("stale_revision", "Someone else changed these settings. Reload to see them.", 409)
    before, after = policy.Policy.model_validate(row.config), policy.Policy.model_validate(body.model_dump())
    row.config, row.revision, row.updated_by, row.updated_at = (
        after.model_dump(),
        row.revision + 1,
        admin.user_id,
        datetime.now(UTC),
    )
    if after.require_user_2fa and not before.require_user_2fa:
        await sessions.revoke(
            db, UserSession.kind == "user", UserSession.mfa_at.is_(None), reason="2FA became required", by=admin.user_id
        )
    records.audit(
        db,
        "security_settings_changed",
        "security_settings",
        "1",
        actor_id=admin.user_id,
        before=before.model_dump(),
        after=after.model_dump(),
    )
    await db.commit()
    return {**after.model_dump(), "revision": row.revision, "updated_at": row.updated_at}
