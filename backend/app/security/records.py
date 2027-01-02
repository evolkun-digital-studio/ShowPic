"""Audit rows, security events, login history and security mail. Everything is added to the caller's transaction, so a
record exists exactly when the change it describes does. Never pass secrets, codes, tokens or passwords in here."""

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert

from app.db.models import AuditLog, User
from app.security.context import client, keyed_hash, normalize_email
from app.security.models import LoginEvent, SecurityEvent, SecurityNotification

HIDDEN = ("password", "secret", "token", "code", "hash", "authorization", "cookie")


def redact(value):
    """Last line of defence for before/after states and exports."""
    if isinstance(value, dict):
        return {k: "[redacted]" if any(h in str(k).lower() for h in HIDDEN) else redact(v) for k, v in value.items()}
    return [redact(v) for v in value] if isinstance(value, list) else value


def audit(db, action: str, entity: str, entity_id, *, actor_id=None, before=None, after=None, reason=None) -> None:
    db.add(
        AuditLog(
            actor_id=actor_id,
            action=action,
            entity=entity,
            entity_id=str(entity_id) if entity_id else None,
            before=redact(before),
            after=redact(after),
            reason=reason,
            request_id=client().request_id,
        )
    )


def login_event(
    db,
    event: str,
    *,
    success: bool,
    surface: str,
    user_id=None,
    email: str | None = None,
    method=None,
    mfa=False,
    reason=None,
    session_id=None,
) -> None:
    c = client()
    db.add(
        LoginEvent(
            user_id=user_id,
            email_hash=keyed_hash(normalize_email(email), "email") if email else None,
            event=event,
            success=success,
            surface=surface,
            auth_method=method,
            mfa=mfa,
            reason=reason,
            session_id=session_id,
            user_agent=c.user_agent,
            ip=c.ip,
            request_id=c.request_id,
        )
    )


def event_statement(
    type_: str,
    severity: str,
    reason: str,
    *,
    subject: str,
    user_id=None,
    session_id=None,
    details=None,
    window: timedelta = timedelta(hours=1),
    request_id=None,
):
    """One row per type, subject and window; repeats only raise its counter. Works on sync and async sessions."""
    now = datetime.now(UTC)
    bucket = int(now.timestamp() // window.total_seconds())
    row = insert(SecurityEvent).values(
        id=uuid.uuid4(),
        user_id=user_id,
        type=type_,
        severity=severity,
        reason=reason[:500],
        details=redact(details or {}),
        session_id=session_id,
        request_id=request_id or client().request_id,
        dedup_key=f"{type_}:{subject}:{bucket}"[:200],
    )
    return row.on_conflict_do_update(
        index_elements=["dedup_key"], set_={"occurrences": SecurityEvent.occurrences + 1, "last_seen_at": now}
    ).returning(SecurityEvent.occurrences)


async def security_event(db, type_: str, severity: str, reason: str, *, subject: str, **kw) -> int:
    """How often this happened in the window, this time included."""
    seen = await db.scalar(event_statement(type_, severity, reason, subject=subject, **kw))
    if severity == "critical" and seen == 1:
        for email in (
            await db.scalars(select(User.email).where(User.site_role == "super_admin", User.account_status == "active"))
        ).all():
            await notify(
                db,
                email,
                "Critical security event",
                f"{reason}\n\nReview it in the admin panel under Security.",
                key=f"critical:{type_}:{subject}:{email}:{datetime.now(UTC):%Y%m%d%H}",
            )
    return seen


async def notify(db, email: str, subject: str, body: str, *, key: str) -> None:
    """Queued with the change and sent by the worker, so a mail failure can never undo a security action."""
    await db.execute(
        insert(SecurityNotification)
        .values(
            id=uuid.uuid4(),
            email=email,
            subject=f"Drapecam: {subject}"[:200],
            body=f"{body}\n\nIf this was not expected, contact the Drapecam team.\n",
            dedup_key=key[:200],
        )
        .on_conflict_do_nothing(index_elements=["dedup_key"])
    )


async def failures(db, *, email: str, event: str, minutes: int) -> int:
    return (
        await db.scalar(
            select(func.count())
            .select_from(LoginEvent)
            .where(
                LoginEvent.email_hash == keyed_hash(normalize_email(email), "email"),
                LoginEvent.event == event,
                LoginEvent.success.is_(False),
                LoginEvent.created_at >= datetime.now(UTC) - timedelta(minutes=minutes),
            )
        )
        or 0
    )
