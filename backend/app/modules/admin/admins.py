"""Administrators and their permissions. Super admins only, and every change needs a fresh authenticator code."""

import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, EmailStr, Field
from sqlalchemy import delete, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import mailer
from app.core.config import settings
from app.core.errors import AppError, not_found
from app.core.security import CurrentAdmin, permit
from app.db.models import AuditLog, User
from app.db.session import get_db
from app.modules.auth.session_router import is_open
from app.security import accounts, login, permissions, records, sessions
from app.security.context import keyed_hash, normalize_email
from app.security.models import AdminInvitation, PermissionOverride, TwoFactor, UserSession
from app.security.permissions import ADMIN, CONFIGURABLE, DEFAULTS, STAFF, SUPER_ADMIN, USER

router = APIRouter(prefix="/v1/admin/admins", tags=["admin-admins"])
view, change = permit("admins.manage"), permit("admins.manage", fresh=True)
INVITATION_TTL = timedelta(hours=48)


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ReasonIn(Strict):
    reason: str = Field(min_length=3, max_length=500)


@router.get("/registry")
async def registry(_: CurrentAdmin = Depends(view)):
    return permissions.registry()


def _counts(overrides: dict[str, bool]) -> dict:
    """Overrides that say what the default says already do not count as a difference."""
    live = {k: v for k, v in overrides.items() if k in CONFIGURABLE}
    return {
        "granted": sum(v and k not in DEFAULTS for k, v in live.items()),
        "revoked": sum(not v and k in DEFAULTS for k, v in live.items()),
    }


async def _overrides(db: AsyncSession, ids: list[uuid.UUID]) -> dict[uuid.UUID, dict[str, bool]]:
    found: dict = {i: {} for i in ids}
    for row in await db.scalars(select(PermissionOverride).where(PermissionOverride.user_id.in_(ids))):
        found[row.user_id][row.permission] = row.allowed
    return found


def _summary(user: User, enrolled: bool, active: int, overrides: dict[str, bool]) -> dict:
    return {
        "id": user.id,
        "name": user.name,
        "email": user.email,
        "role": user.site_role,
        "status": accounts.status_of(user),
        "last_login_at": user.last_login_at,
        "last_active_at": user.last_active_at,
        "two_factor": enrolled,
        "active_sessions": active,
        "created_at": user.created_at,
        "permissions": len(permissions.effective(user.site_role, overrides)),
        **_counts(overrides),
    }


_enrolled = select(TwoFactor.user_id).where(TwoFactor.user_id == User.id, TwoFactor.enabled_at.is_not(None)).exists()
_active = (
    select(func.count()).select_from(UserSession).where(UserSession.user_id == User.id, *is_open()).scalar_subquery()
)
SORTS = {"created_at": User.created_at, "name": User.name, "email": User.email, "last_login_at": User.last_login_at}


@router.get("")
async def list_admins(
    q: str = Query(default="", max_length=200),
    status: Literal["", "active", "restricted", "suspended", "blocked"] = "",
    role: Literal["", "admin", "super_admin"] = "",
    sort: Literal["created_at", "name", "email", "last_login_at"] = "created_at",
    descending: bool = True,
    page: int = Query(default=1, ge=1),
    size: int = Query(default=25, ge=1, le=100),
    _: CurrentAdmin = Depends(view),
    db: AsyncSession = Depends(get_db),
):
    where = [User.site_role.in_([role] if role else STAFF)]
    if q.strip():
        where.append(
            or_(User.email.icontains(q.strip(), autoescape=True), User.name.icontains(q.strip(), autoescape=True))
        )
    if status:
        where.append(User.account_status == status)
    column = SORTS[sort]
    total = await db.scalar(select(func.count()).select_from(User).where(*where))
    rows = (
        await db.execute(
            select(User, _enrolled, _active)
            .where(*where)
            .order_by((column.desc() if descending else column.asc()).nulls_last(), User.id)
            .limit(size)
            .offset((page - 1) * size)
        )
    ).all()
    overrides = await _overrides(db, [u.id for u, _, _ in rows])
    return {"total": total, "items": [_summary(u, e, a, overrides[u.id]) for u, e, a in rows]}


# ---------------------------------------------------------------- invitations
class InviteIn(Strict):
    email: EmailStr
    name: str | None = Field(default=None, max_length=200)


@router.get("/invitations")
async def invitations(_: CurrentAdmin = Depends(view), db: AsyncSession = Depends(get_db)):
    rows = await db.scalars(
        select(AdminInvitation)
        .where(AdminInvitation.accepted_at.is_(None), AdminInvitation.revoked_at.is_(None))
        .order_by(AdminInvitation.created_at.desc())
        .limit(100)
    )
    return [
        {
            "id": i.id,
            "email": i.email,
            "name": i.name,
            "created_at": i.created_at,
            "expires_at": i.expires_at,
            "expired": i.expires_at <= datetime.now(UTC),
        }
        for i in rows
    ]


@router.post("/invitations", status_code=201)
async def invite(body: InviteIn, admin: CurrentAdmin = Depends(change), db: AsyncSession = Depends(get_db)):
    """Replaces an open invitation to the same address. The link is emailed; without email configured it is returned once,
    to be passed on privately. It carries no password."""
    email = normalize_email(body.email)
    existing = await db.scalar(select(User.site_role).where(User.email == email))
    if existing in STAFF:
        raise AppError("already_admin", "This person already is an administrator", 409)
    if await accounts.is_blacklisted(db, email):
        raise AppError("blacklisted", "This email is on the blacklist", 409)
    await db.execute(
        AdminInvitation.__table__.update()
        .where(
            AdminInvitation.email == email, AdminInvitation.accepted_at.is_(None), AdminInvitation.revoked_at.is_(None)
        )
        .values(revoked_at=func.now())
    )
    token = secrets.token_urlsafe(32)
    row = AdminInvitation(
        id=uuid.uuid4(),
        email=email,
        name=body.name or None,
        token_hash=keyed_hash(token, "invitation"),
        invited_by=admin.user_id,
        expires_at=datetime.now(UTC) + INVITATION_TTL,
    )
    db.add(row)
    records.audit(db, "admin_invited", "admin_invitation", row.id, actor_id=admin.user_id, after={"email": email})
    link = f"{settings.web_base_url.rstrip('/')}/admin/invite#token={token}"  # a fragment never reaches a server log
    sent = mailer.configured()
    if sent:
        await records.notify(
            db,
            email,
            "You are invited to the admin panel",
            f"{admin.name or admin.email} invited you to help manage "
            f"Drapecam. The link works once and expires in 48 hours.\n\n{link}",
            key=f"invite:{row.id}",
        )
    try:
        await db.commit()
    except IntegrityError as exc:
        raise AppError("conflict", "Somebody else just invited this person", 409) from exc
    return {
        "id": row.id,
        "email": email,
        "expires_at": row.expires_at,
        "email_sent": sent,
        "link": None if sent else link,
    }


@router.delete("/invitations/{invitation_id}", status_code=204)
async def revoke_invitation(
    invitation_id: uuid.UUID, admin: CurrentAdmin = Depends(change), db: AsyncSession = Depends(get_db)
):
    row = await db.get(AdminInvitation, invitation_id, with_for_update=True)
    if row is None or row.accepted_at or row.revoked_at:
        raise not_found("Invitation")
    row.revoked_at = func.now()
    records.audit(
        db, "admin_invitation_revoked", "admin_invitation", row.id, actor_id=admin.user_id, after={"email": row.email}
    )
    await db.commit()


# ---------------------------------------------------------------- one administrator
async def _staff(db: AsyncSession, admin_id: uuid.UUID) -> User:
    user = await db.get(User, admin_id)
    if user is None or user.site_role not in STAFF:
        raise not_found("Administrator")
    return user


async def _detail(db: AsyncSession, user: User) -> dict:
    overrides = (await _overrides(db, [user.id]))[user.id]
    enrolled = await login.two_factor(db, user.id)
    active = await db.scalar(
        select(func.count()).select_from(UserSession).where(UserSession.user_id == user.id, *is_open())
    )
    return {
        **_summary(user, bool(enrolled and enrolled.enabled_at), active, overrides),
        "revision": user.permissions_revision,
        "overrides": {k: v for k, v in overrides.items() if k in CONFIGURABLE},
        "effective": sorted(permissions.effective(user.site_role, overrides)),
    }


@router.get("/{admin_id}")
async def get_admin(admin_id: uuid.UUID, _: CurrentAdmin = Depends(view), db: AsyncSession = Depends(get_db)):
    return await _detail(db, await _staff(db, admin_id))


@router.get("/{admin_id}/history")
async def permission_history(admin_id: uuid.UUID, _: CurrentAdmin = Depends(view), db: AsyncSession = Depends(get_db)):
    rows = (
        await db.execute(
            select(AuditLog, User.email)
            .outerjoin(User, User.id == AuditLog.actor_id)
            .where(
                AuditLog.entity == "user",
                AuditLog.entity_id == str(admin_id),
                AuditLog.action.in_(["permissions_changed", "permissions_restored", "role_changed", "admin_created"]),
            )
            .order_by(AuditLog.created_at.desc())
            .limit(100)
        )
    ).all()
    return [
        {
            "id": r.id,
            "action": r.action,
            "by": email,
            "reason": r.reason,
            "before": r.before,
            "after": r.after,
            "created_at": r.created_at,
        }
        for r, email in rows
    ]


class PermissionsIn(Strict):
    """The full list of permissions this administrator should have; what differs from the defaults is stored."""

    allowed: list[str] = Field(max_length=500)
    expected_revision: int = Field(ge=0)
    reason: str = Field(default="", max_length=500)


async def _ordinary_admin(db: AsyncSession, actor: CurrentAdmin, admin_id: uuid.UUID) -> User:
    user = await accounts.target(db, actor, admin_id)
    if user.site_role == SUPER_ADMIN:
        raise AppError("super_admin", "A super admin always has every permission", 409)
    if user.site_role != ADMIN:
        raise not_found("Administrator")
    return user


async def _apply(
    db: AsyncSession, actor: CurrentAdmin, user: User, wanted: dict[str, bool], action: str, reason: str
) -> None:
    before = (await _overrides(db, [user.id]))[user.id]
    had, has = permissions.effective(ADMIN, before), permissions.effective(ADMIN, wanted)
    granted, revoked = sorted(has - had), sorted(had - has)
    if not reason and any(permissions.ACTIONS[k].sensitive for k in (*granted, *revoked)):
        raise AppError("reason_required", "Give a reason: this changes a sensitive permission", 422)
    await db.execute(delete(PermissionOverride).where(PermissionOverride.user_id == user.id))
    db.add_all(
        [
            PermissionOverride(user_id=user.id, permission=k, allowed=v, changed_by=actor.user_id)
            for k, v in wanted.items()
        ]
    )
    user.permissions_revision += 1
    records.audit(
        db,
        action,
        "user",
        user.id,
        actor_id=actor.user_id,
        reason=reason or None,
        after={"granted": granted, "revoked": revoked, "revision": user.permissions_revision},
    )
    if granted or revoked:
        await records.notify(
            db,
            user.email,
            "Your admin permissions were changed",
            f"{len(granted)} added, {len(revoked)} removed.",
            key=f"permissions:{user.id}:{user.permissions_revision}",
        )
    await db.commit()


@router.put("/{admin_id}/permissions")
async def set_permissions(
    admin_id: uuid.UUID, body: PermissionsIn, actor: CurrentAdmin = Depends(change), db: AsyncSession = Depends(get_db)
):
    if unknown := set(body.allowed) - CONFIGURABLE:
        raise AppError(
            "invalid_permission",
            "These permissions cannot be given to an administrator",
            422,
            {"permissions": sorted(unknown)},
        )
    user = await _ordinary_admin(db, actor, admin_id)
    if user.permissions_revision != body.expected_revision:
        raise AppError("stale_revision", "Someone else changed these permissions. Reload to see them.", 409)
    allowed = set(body.allowed)
    # Explicit in both directions only where it differs: a revocation stays a revocation when defaults grow later
    wanted = {k: k in allowed for k in CONFIGURABLE if (k in allowed) != (k in DEFAULTS)}
    await _apply(db, actor, user, wanted, "permissions_changed", body.reason)
    return await _detail(db, user)


@router.post("/{admin_id}/permissions/restore")
async def restore_defaults(
    admin_id: uuid.UUID, body: ReasonIn, actor: CurrentAdmin = Depends(change), db: AsyncSession = Depends(get_db)
):
    user = await _ordinary_admin(db, actor, admin_id)
    await _apply(db, actor, user, {}, "permissions_restored", body.reason)
    return await _detail(db, user)


class RoleIn(ReasonIn):
    role: Literal["user", "admin", "super_admin"]


@router.put("/{admin_id}/role")
async def set_role(
    admin_id: uuid.UUID, body: RoleIn, actor: CurrentAdmin = Depends(change), db: AsyncSession = Depends(get_db)
):
    """Customers become administrators by invitation, never here."""
    await _staff(db, admin_id)
    user = await accounts.target(db, actor, admin_id)
    if user.site_role not in STAFF:
        raise not_found("Administrator")
    before = user.site_role
    if before == body.role:
        raise AppError("unchanged", "This account already has that role", 409)
    await accounts.guard_last_super_admin(db, user)
    user.site_role = body.role
    if body.role == USER:
        await db.execute(delete(PermissionOverride).where(PermissionOverride.user_id == user.id))
    await sessions.revoke(
        db, UserSession.user_id == user.id, UserSession.kind == "admin", reason="role changed", by=actor.user_id
    )
    records.audit(
        db,
        "role_changed",
        "user",
        user.id,
        actor_id=actor.user_id,
        reason=body.reason,
        before={"role": before},
        after={"role": body.role},
    )
    await records.notify(
        db,
        user.email,
        "Your admin role was changed",
        f"Your role is now: {body.role.replace('_', ' ')}.",
        key=f"role:{user.id}:{uuid.uuid4()}",
    )
    await db.commit()
    return {"id": user.id, "role": user.site_role}


@router.post("/{admin_id}/disable")
async def disable(
    admin_id: uuid.UUID, body: ReasonIn, actor: CurrentAdmin = Depends(change), db: AsyncSession = Depends(get_db)
):
    await _staff(db, admin_id)
    user = await accounts.target(db, actor, admin_id)
    await accounts.set_status(db, actor, user, "blocked", reason=body.reason)
    await db.commit()
    return await _detail(db, user)


@router.post("/{admin_id}/enable")
async def enable(
    admin_id: uuid.UUID, body: ReasonIn, actor: CurrentAdmin = Depends(change), db: AsyncSession = Depends(get_db)
):
    await _staff(db, admin_id)
    user = await accounts.target(db, actor, admin_id)
    await accounts.set_status(db, actor, user, "active", reason=body.reason)
    await db.commit()
    return await _detail(db, user)


@router.post("/{admin_id}/reset-2fa")
async def reset_two_factor(
    admin_id: uuid.UUID, body: ReasonIn, actor: CurrentAdmin = Depends(change), db: AsyncSession = Depends(get_db)
):
    """For someone who lost both the device and the recovery codes, after checking by another channel that it is them.
    Works for customers too. A super admin without a colleague uses app.scripts.super_admin on the server."""
    user = await accounts.target(db, actor, admin_id)
    await login.remove_two_factor(db, user, by=actor.user_id, reason=body.reason)
    await db.commit()
    return {"ok": True}
