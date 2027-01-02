"""Account status, the email blacklist and the rules on who may act on whom. Used by the API, the worker and scripts."""

import uuid
from datetime import UTC, datetime

from sqlalchemy import func, or_, select, text, update

from app.core.errors import AppError, not_found
from app.db.models import User
from app.security import records, sessions
from app.security.context import normalize_email
from app.security.models import AccountRestriction, BlacklistedEmail, UserSession
from app.security.permissions import STAFF, SUPER_ADMIN

# What a restricted account may be kept from. Endpoints name these in core.security.allowed(...)
FEATURES = {
    "image_generation": "Image generation",
    "garment_uploads": "Garment uploads",
    "image_editing": "Image editing tools",
    "downloads": "Downloads",
    "credit_consumption": "Anything that spends credits",
}
ACTION_NAMES = {"active": "reactivate", "restricted": "restrict", "suspended": "suspend", "blocked": "block"}
# An expiry takes effect by itself at the next request; the worker tidies the columns and the history afterwards
STATUS_SQL = "CASE WHEN u.status_expires_at <= now() THEN 'active' ELSE u.account_status END"
BLACKLISTED_SQL = (
    "EXISTS (SELECT 1 FROM email_blacklist b WHERE b.email = lower(u.email) AND b.removed_at IS NULL "
    "AND (b.expires_at IS NULL OR b.expires_at > now()))"
)


def status_of(user: User) -> str:
    expired = user.status_expires_at and user.status_expires_at <= datetime.now(UTC)
    return "active" if expired else user.account_status


def _open_entry(email: str):
    return (BlacklistedEmail.email == normalize_email(email), BlacklistedEmail.removed_at.is_(None))


async def is_blacklisted(db, email: str) -> bool:
    return bool(
        await db.scalar(
            select(BlacklistedEmail.id).where(
                *_open_entry(email),
                or_(BlacklistedEmail.expires_at.is_(None), BlacklistedEmail.expires_at > func.now()),
            )
        )
    )


async def guard_last_super_admin(db, user: User) -> None:
    """Call before a change that takes a super admin out of action. The lock makes two such changes wait in line."""
    if user.site_role != SUPER_ADMIN:
        return
    await db.execute(text("SELECT pg_advisory_xact_lock(hashtext('last-super-admin'))"))
    others = await db.scalar(
        text(
            f"SELECT count(*) FROM users u WHERE u.site_role = 'super_admin' AND u.id <> :id AND {STATUS_SQL} = 'active' "
            f"AND NOT {BLACKLISTED_SQL}"
        ),
        {"id": user.id},
    )
    if not others:
        raise AppError("last_super_admin", "This is the only active super admin. Add another one first.", 409)


async def target(db, actor, user_id: uuid.UUID) -> User:
    """The account to change, locked. Staff accounts can only be changed by a super admin, and never by themselves."""
    user = await db.get(User, user_id, with_for_update=True, populate_existing=True)
    if user is None:
        raise not_found("User")
    if user.id == actor.user_id:
        raise AppError("own_account", "You cannot do this to your own account", 403)
    if user.site_role in STAFF and actor.role != SUPER_ADMIN:
        await records.security_event(
            db,
            "privilege_escalation",
            "high",
            "An administrator tried to change another " "administrator's account.",
            subject=f"{actor.user_id}:{user.id}",
            user_id=actor.user_id,
        )
        await db.commit()
        raise AppError("protected_account", "Only a super admin can change an administrator's account", 403)
    return user


async def _close_open(db, user_id, by, reason) -> None:
    await db.execute(
        update(AccountRestriction)
        .where(AccountRestriction.user_id == user_id, AccountRestriction.ended_at.is_(None))
        .values(ended_at=datetime.now(UTC), ended_by=by, end_reason=reason)
    )


async def set_status(
    db, actor, user: User, status: str, *, reason: str, features: list[str] = (), expires_at=None
) -> None:
    """The caller has locked `user` with target() and commits."""
    before = {
        "status": status_of(user),
        "features": user.restricted_features,
        "expires_at": str(user.status_expires_at or ""),
    }
    if status == "active" and before["status"] == "active" and user.account_status == "active":
        raise AppError("already_active", "This account is already active", 409)
    if expires_at and expires_at <= datetime.now(UTC):
        raise AppError("invalid_expiry", "The end time has to be in the future", 422)
    if status in ("suspended", "blocked"):
        await guard_last_super_admin(db, user)
    await _close_open(db, user.id, actor.user_id, reason)
    user.account_status, user.status_expires_at = status, expires_at
    user.restricted_features = sorted(features) if status == "restricted" else []
    if status != "active":
        db.add(
            AccountRestriction(
                user_id=user.id,
                action=ACTION_NAMES[status],
                previous_status=before["status"],
                new_status=status,
                features=user.restricted_features,
                reason=reason,
                admin_id=actor.user_id,
                expires_at=expires_at,
            )
        )
    if status in ("suspended", "blocked"):
        await sessions.revoke(db, UserSession.user_id == user.id, reason=f"account {status}", by=actor.user_id)
    records.audit(
        db,
        f"user_{ACTION_NAMES[status]}",
        "user",
        user.id,
        actor_id=actor.user_id,
        reason=reason,
        before=before,
        after={"status": status, "features": user.restricted_features, "expires_at": str(expires_at or "")},
    )
    told = {
        "suspended": "Your account has been suspended"
        + (f" until {expires_at:%d %b %Y %H:%M} UTC" if expires_at else ""),
        "blocked": "Your account has been blocked",
        "active": "Your account is active again",
        "restricted": "Some features of your account have been turned off",
    }[status]
    await records.notify(
        db,
        user.email,
        told,
        f"{told}. Your images, credits and subscription are kept.",
        key=f"status:{user.id}:{uuid.uuid4()}",
    )


async def blacklist(db, actor, email: str, *, reason: str, expires_at=None) -> BlacklistedEmail:
    email = normalize_email(email)
    if expires_at and expires_at <= datetime.now(UTC):
        raise AppError("invalid_expiry", "The end time has to be in the future", 422)
    user_id = await db.scalar(select(User.id).where(func.lower(User.email) == email))
    if user_id:
        await guard_last_super_admin(db, await target(db, actor, user_id))
    if await is_blacklisted(db, email):
        raise AppError("already_blacklisted", "This email is already on the blacklist", 409)
    await db.execute(
        update(BlacklistedEmail).where(*_open_entry(email)).values(removed_at=func.now(), removal_reason="expired")
    )
    entry = BlacklistedEmail(
        email=email, user_id=user_id, reason=reason, created_by=actor.user_id, expires_at=expires_at
    )
    db.add(entry)
    await db.flush()
    if user_id:
        await sessions.revoke(db, UserSession.user_id == user_id, reason="email blacklisted", by=actor.user_id)
    records.audit(
        db,
        "email_blacklisted",
        "email_blacklist",
        entry.id,
        actor_id=actor.user_id,
        reason=reason,
        after={"email": email, "user_id": str(user_id or ""), "expires_at": str(expires_at or "")},
    )
    return entry


# ---------------------------------------------------------------- worker (sync sessions)
def may_generate(db, workspace_id) -> bool:
    """Checked when a queued job starts. Jobs belong to a workspace, so it may run while at least one of its members
    could start it now. (Every workspace has exactly one member today, which makes this the person who asked.)"""
    return bool(
        db.execute(
            text(
                f"SELECT 1 FROM members m JOIN users u ON u.id = m.user_id WHERE m.workspace_id = :ws AND NOT {BLACKLISTED_SQL} "
                f"AND ({STATUS_SQL} = 'active' OR ({STATUS_SQL} = 'restricted' AND NOT u.restricted_features ?| "
                "array['image_generation', 'credit_consumption'])) LIMIT 1"
            ),
            {"ws": workspace_id},
        ).first()
    )


def end_expired(db) -> int:
    rows = (
        db.execute(
            text(
                "UPDATE users SET account_status = 'active', status_expires_at = NULL, restricted_features = '[]' "
                "WHERE account_status <> 'active' AND status_expires_at <= now() RETURNING id"
            )
        )
        .scalars()
        .all()
    )
    for user_id in rows:
        db.execute(
            update(AccountRestriction)
            .where(AccountRestriction.user_id == user_id, AccountRestriction.ended_at.is_(None))
            .values(ended_at=func.now(), end_reason="expired")
        )
        records.audit(db, "restriction_expired", "user", user_id, after={"status": "active"})
    return len(rows)
