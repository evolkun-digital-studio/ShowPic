"""User management. Numbers come from the tables that own them: credits from the ledger, generations from outputs,
plans from workspaces. A person's workspace is the one their login opens (the oldest membership).

"Active" means: used the product with a session in the last 24 hours (daily) or 30 days (monthly), from
users.last_active_at, which is written at most every five minutes. It does not mean "online now".
"""

import uuid
from datetime import UTC, date, datetime, time, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError, not_found
from app.core.security import CurrentAdmin, current_admin, deny, permit, require_fresh
from app.db.session import get_db
from app.modules.admin.export import EXPORT_LIMIT, csv_response
from app.modules.credits import ledger
from app.security import accounts, records
from app.security.accounts import BLACKLISTED_SQL, STATUS_SQL

router = APIRouter(prefix="/v1/admin/users", tags=["admin-users"])

_METRICS = text(f"""
SELECT count(*) AS total,
  count(*) FILTER (WHERE created_at >= date_trunc('day', now() AT TIME ZONE 'UTC') AT TIME ZONE 'UTC') AS registered_today,
  count(*) FILTER (WHERE created_at >= now() - interval '7 days') AS registered_7_days,
  count(*) FILTER (WHERE created_at >= now() - interval '30 days') AS registered_30_days,
  count(*) FILTER (WHERE last_active_at >= now() - interval '24 hours') AS active_daily,
  count(*) FILTER (WHERE last_active_at >= now() - interval '30 days') AS active_monthly,
  count(*) FILTER (WHERE last_login_at >= now() - interval '24 hours') AS logged_in_24_hours,
  count(*) FILTER (WHERE email_verified_at IS NOT NULL) AS verified,
  count(*) FILTER (WHERE email_verified_at IS NULL) AS unverified,
  count(*) FILTER (WHERE {STATUS_SQL} = 'active') AS status_active,
  count(*) FILTER (WHERE {STATUS_SQL} = 'restricted') AS status_restricted,
  count(*) FILTER (WHERE {STATUS_SQL} = 'suspended') AS status_suspended,
  count(*) FILTER (WHERE {STATUS_SQL} = 'blocked') AS status_blocked,
  (SELECT count(*) FROM user_two_factor WHERE enabled_at IS NOT NULL) AS two_factor,
  (SELECT count(*) FROM user_sessions WHERE revoked_at IS NULL AND expires_at > now()) AS open_sessions,
  (SELECT count(*) FROM email_blacklist WHERE removed_at IS NULL AND (expires_at IS NULL OR expires_at > now())) AS blacklisted,
  (SELECT count(*) FROM security_events WHERE status IN ('open', 'under_review')) AS open_security_events,
  (SELECT count(DISTINCT m.user_id) FROM members m JOIN workspaces w ON w.id = m.workspace_id WHERE w.plan NOT IN ('free', 'system')) AS paid,
  (SELECT count(DISTINCT m.user_id) FROM members m JOIN workspaces w ON w.id = m.workspace_id
     JOIN workspace_trials t ON t.workspace_id = w.id WHERE w.plan = 'free' AND t.ends_at > now()) AS trial
FROM users u
""")

_PLAN = "CASE WHEN w.plan <> 'free' THEN w.plan WHEN t.ends_at > now() THEN 'trial' WHEN t.ends_at IS NOT NULL THEN 'trial_ended' ELSE 'free' END"
_FROM = """
FROM users u
LEFT JOIN LATERAL (SELECT workspace_id FROM members WHERE user_id = u.id ORDER BY created_at LIMIT 1) m ON true
LEFT JOIN workspaces w ON w.id = m.workspace_id
LEFT JOIN workspace_trials t ON t.workspace_id = w.id
LEFT JOIN workspace_balances b ON b.workspace_id = w.id
LEFT JOIN user_two_factor f ON f.user_id = u.id AND f.enabled_at IS NOT NULL
"""
_COLUMNS = f"""
SELECT u.id, u.avatar_url, u.name, u.email, u.site_role AS role, {STATUS_SQL} AS status, u.status_expires_at, u.created_at,
  u.last_login_at, u.last_active_at, u.email_verified_at IS NOT NULL AS email_verified,
  CASE WHEN EXISTS (SELECT 1 FROM user_identities i WHERE i.user_id = u.id) THEN 'google' ELSE 'password' END AS provider,
  {_PLAN} AS plan, coalesce(b.balance, 0) AS credits, f.user_id IS NOT NULL AS two_factor, {BLACKLISTED_SQL} AS blacklisted,
  (SELECT count(*) FROM security_events e WHERE e.user_id = u.id AND e.status IN ('open', 'under_review')) AS flags
"""
SORTS = {
    "created_at": "u.created_at",
    "last_login_at": "u.last_login_at",
    "last_active_at": "u.last_active_at",
    "email": "u.email",
    "name": "lower(u.name)",
    "credits": "coalesce(b.balance, 0)",
}


class Filters:
    """Only fixed SQL is put together here; everything a person types is a bound parameter."""

    def __init__(
        self,
        q: str = Query(default="", max_length=200),
        status: Literal["", "active", "restricted", "suspended", "blocked"] = "",
        role: Literal["", "user", "admin", "super_admin"] = "",
        plan: Literal["", "free", "trial", "trial_ended", "pro"] = "",
        provider: Literal["", "password", "google"] = "",
        two_factor: bool | None = None,
        registered_from: date | None = None,
        registered_to: date | None = None,
        sort: Literal["created_at", "last_login_at", "last_active_at", "email", "name", "credits"] = "created_at",
        descending: bool = True,
    ):
        where, p = ["true"], {}
        if q := q.strip():
            try:
                p["uid"] = uuid.UUID(q)
                where.append("u.id = :uid")
            except ValueError:
                p["q"] = "%" + q.lower().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
                where.append("(lower(u.email) LIKE :q OR lower(u.name) LIKE :q)")
        for value, sql, key in ((status, STATUS_SQL, "status"), (role, "u.site_role", "role"), (plan, _PLAN, "plan")):
            if value:
                where.append(f"{sql} = :{key}")
                p[key] = value
        if provider:
            where.append(
                ("" if provider == "google" else "NOT ")
                + "EXISTS (SELECT 1 FROM user_identities i WHERE i.user_id = u.id)"
            )
        if two_factor is not None:
            where.append(f"f.user_id IS {'NOT ' if two_factor else ''}NULL")
        if registered_from:
            where.append("u.created_at >= :since")
            p["since"] = datetime.combine(registered_from, time(), UTC)
        if registered_to:
            where.append("u.created_at < :until")
            p["until"] = datetime.combine(registered_to, time(), UTC) + timedelta(days=1)
        self.where, self.params = " AND ".join(where), p
        self.order = f"{SORTS[sort]} {'DESC' if descending else 'ASC'} NULLS LAST, u.id"


def _without(row: dict, admin: CurrentAdmin) -> dict:
    """Columns that belong to another module follow that module's permission."""
    for key, permission in (("credits", "credits.view"), ("plan", "subscriptions.view"), ("flags", "security.view")):
        if not admin.can(permission):
            row[key] = None
    return row


@router.get("/metrics")
async def metrics(_: CurrentAdmin = Depends(permit("users.view")), db: AsyncSession = Depends(get_db)):
    return dict((await db.execute(_METRICS)).one()._mapping)


@router.get("")
async def list_users(
    filters: Filters = Depends(),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=25, ge=1, le=100),
    admin: CurrentAdmin = Depends(permit("users.view")),
    db: AsyncSession = Depends(get_db),
):
    total = await db.scalar(text(f"SELECT count(*) {_FROM} WHERE {filters.where}"), filters.params)
    rows = await db.execute(
        text(f"{_COLUMNS} {_FROM} WHERE {filters.where} ORDER BY {filters.order} LIMIT :limit OFFSET :offset"),
        {**filters.params, "limit": size, "offset": (page - 1) * size},
    )
    return {"total": total, "items": [_without(dict(r._mapping), admin) for r in rows]}


@router.get("/export")
async def export_users(
    filters: Filters = Depends(),
    admin: CurrentAdmin = Depends(permit("users.export", fresh=True)),
    db: AsyncSession = Depends(get_db),
):
    rows = [
        _without(dict(r._mapping), admin)
        for r in await db.execute(
            text(f"{_COLUMNS} {_FROM} WHERE {filters.where} ORDER BY {filters.order} LIMIT {EXPORT_LIMIT}"),
            filters.params,
        )
    ]
    records.audit(db, "users_exported", "user", None, actor_id=admin.user_id, after={"rows": len(rows)})
    await db.commit()
    keys = [
        "id",
        "name",
        "email",
        "role",
        "status",
        "created_at",
        "last_login_at",
        "email_verified",
        "provider",
        "plan",
        "credits",
        "two_factor",
        "blacklisted",
    ]
    return csv_response("drapecam-users", keys, ([r[k] for k in keys] for r in rows))


# ---------------------------------------------------------------- one person
@router.get("/{user_id}")
async def get_user(
    user_id: uuid.UUID, admin: CurrentAdmin = Depends(permit("users.view")), db: AsyncSession = Depends(get_db)
):
    row = (
        await db.execute(
            text(
                f"{_COLUMNS}, u.restricted_features, u.email_verified_at, u.updated_at, w.id AS workspace_id, "
                f"w.name AS workspace_name, t.started_at AS trial_started_at, t.ends_at AS trial_ends_at {_FROM} WHERE u.id = :id"
            ),
            {"id": user_id},
        )
    ).one_or_none()
    if row is None:
        raise not_found("User")
    out = _without(dict(row._mapping), admin)
    if not admin.can("subscriptions.view"):
        out["trial_started_at"] = out["trial_ends_at"] = None
    if admin.can("generations.view"):
        out["generations"] = dict(
            (
                await db.execute(
                    text(
                        "SELECT count(*) FILTER (WHERE status IN ('ready', 'needs_review')) AS succeeded, count(*) FILTER (WHERE status = 'failed') AS failed, "
                        "count(*) FILTER (WHERE kept_at IS NOT NULL) AS kept FROM outputs WHERE workspace_id = :ws"
                    ),
                    {"ws": row.workspace_id},
                )
            )
            .one()
            ._mapping
        )
    if admin.can("credits.view"):
        # A kept image is one capture; holds and releases only move credits back and forth
        out["credits_used"] = await db.scalar(
            text(
                "SELECT coalesce(-sum(amount), 0) FROM credit_ledger WHERE workspace_id = :ws " "AND type = 'capture'"
            ),
            {"ws": row.workspace_id},
        )
    if admin.can("security.view"):
        out["failed_logins_30_days"] = await db.scalar(
            text(
                "SELECT count(*) FROM login_events WHERE user_id = :id AND NOT success "
                "AND created_at >= now() - interval '30 days'"
            ),
            {"id": user_id},
        )
    out["sections"] = [k for k, (permission, _) in SECTIONS.items() if admin.can(permission)]
    # What the buttons may offer. The endpoints decide again.
    manageable = user_id != admin.user_id and (row.role == "user" or admin.role == "super_admin")
    out["actions"] = [
        k for k in ("restrict", "suspend", "block", "reactivate") if manageable and admin.can(f"users.{k}")
    ]
    out["can_blacklist"] = manageable and admin.can("blacklist.manage")
    out["can_adjust_credits"] = manageable and admin.can("credits.adjust") and row.workspace_id is not None
    out["can_revoke_sessions"] = manageable and admin.can("sessions.revoke")
    return out


_WS = "(SELECT workspace_id FROM members WHERE user_id = :id ORDER BY created_at LIMIT 1)"
SECTIONS: dict[str, tuple[str, str]] = {
    "logins": (
        "users.view",
        "SELECT id, event, success, surface, auth_method, mfa, reason, user_agent, ip, created_at FROM login_events "
        "WHERE user_id = :id",
    ),
    "sessions": (
        "sessions.view",
        "SELECT id, kind, auth_method, created_at, last_seen_at, expires_at, mfa_at IS NOT NULL AS two_factor, "
        "user_agent, ip, revoked_at, revoke_reason FROM user_sessions WHERE user_id = :id",
    ),
    "credits": (
        "credits.view",
        f"SELECT id, amount, type, note, created_at FROM credit_ledger WHERE workspace_id = {_WS}",
    ),
    "generations": (
        "generations.view",
        "SELECT s.id, s.tool, s.status, s.num_images, s.error, s.created_at, (SELECT count(*) FROM outputs o "
        "WHERE o.shoot_id = s.id AND o.kept_at IS NOT NULL) AS kept "
        f"FROM shoots s WHERE s.workspace_id = {_WS}",
    ),
    "feedback": (
        "feedback.view",
        f"SELECT id, source, label, signals, comment, created_at FROM generation_feedback WHERE workspace_id = {_WS}",
    ),
    "security": (
        "security.view",
        "SELECT id, type, severity, reason, occurrences, status, created_at, last_seen_at FROM security_events "
        "WHERE user_id = :id",
    ),
    "restrictions": (
        "users.view",
        "SELECT r.id, r.action, r.previous_status, r.new_status, r.features, r.reason, a.email AS by, r.created_at, "
        "r.expires_at, r.ended_at, r.end_reason, e.email AS ended_by FROM account_restrictions r LEFT JOIN users a "
        "ON a.id = r.admin_id LEFT JOIN users e ON e.id = r.ended_by WHERE r.user_id = :id",
    ),
    "audit": (
        "audit_logs.view",
        "SELECT l.id, l.action, a.email AS by, l.reason, l.before, l.after, l.created_at FROM audit_log l LEFT JOIN "
        "users a ON a.id = l.actor_id WHERE l.entity = 'user' AND l.entity_id = CAST(CAST(:id AS uuid) AS text)",
    ),
}


@router.get("/{user_id}/{section}")
async def user_section(
    user_id: uuid.UUID,
    section: Literal["logins", "sessions", "credits", "generations", "feedback", "security", "restrictions", "audit"],
    page: int = Query(default=1, ge=1),
    size: int = Query(default=25, ge=1, le=100),
    admin: CurrentAdmin = Depends(permit("users.view")),
    db: AsyncSession = Depends(get_db),
):
    permission, sql = SECTIONS[section]
    if not admin.can(permission):
        raise await deny(db, admin, permission)
    total = await db.scalar(text(f"SELECT count(*) FROM ({sql}) x"), {"id": user_id})
    rows = await db.execute(
        text(f"SELECT * FROM ({sql}) x ORDER BY created_at DESC, id LIMIT :limit OFFSET :offset"),
        {"id": user_id, "limit": size, "offset": (page - 1) * size},
    )
    return {"total": total, "items": [records.redact(dict(r._mapping)) for r in rows]}


# ---------------------------------------------------------------- status
class StatusIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    status: Literal["active", "restricted", "suspended", "blocked"]
    reason: str = Field(min_length=3, max_length=500)
    features: list[
        Literal["image_generation", "garment_uploads", "image_editing", "downloads", "credit_consumption"]
    ] = []
    expires_at: datetime | None = None


@router.put("/{user_id}/status")
async def set_status(
    user_id: uuid.UUID, body: StatusIn, admin: CurrentAdmin = Depends(current_admin), db: AsyncSession = Depends(get_db)
):
    """One permission per action (users.restrict, .suspend, .block, .reactivate). Blocking needs a fresh code."""
    permission = f"users.{accounts.ACTION_NAMES[body.status]}"
    if not admin.can(permission):
        raise await deny(db, admin, permission)
    if body.status == "blocked":
        require_fresh(admin)
        if body.expires_at:
            raise AppError("invalid_expiry", "A block has no end. Suspend the account for a limited time.", 422)
    if body.expires_at and body.expires_at.tzinfo is None:
        raise AppError("invalid_expiry", "The end time needs a time zone", 422)
    if (body.status == "restricted") != bool(body.features):
        raise AppError("features_required", "Choose the features to turn off, and only when restricting", 422)
    user = await accounts.target(db, admin, user_id)
    was = accounts.status_of(user)
    if body.status != "active" and was == "blocked" and not admin.can("users.reactivate"):
        raise await deny(db, admin, "users.reactivate")  # a suspension or restriction would quietly lift the block
    await accounts.set_status(
        db,
        admin,
        user,
        body.status,
        reason=body.reason,
        features=body.features,
        expires_at=body.expires_at if body.status != "active" else None,
    )
    await db.commit()
    return {
        "id": user.id,
        "status": user.account_status,
        "features": user.restricted_features,
        "expires_at": user.status_expires_at,
    }


class CreditsIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    amount: int = Field(ge=-10_000, le=10_000)
    reason: str = Field(min_length=3, max_length=200)


@router.post("/{user_id}/credits")
async def adjust_credits(
    user_id: uuid.UUID,
    body: CreditsIn,
    admin: CurrentAdmin = Depends(permit("credits.adjust", fresh=True)),
    db: AsyncSession = Depends(get_db),
):
    if body.amount == 0:
        raise AppError("invalid_amount", "Enter an amount other than zero", 422)
    user = await accounts.target(db, admin, user_id)
    workspace = await db.scalar(text(f"SELECT {_WS}"), {"id": user.id})
    if workspace is None:
        raise AppError("no_workspace", "This account has no workspace", 409)
    before, after = await db.run_sync(lambda s: ledger.adjust(s, workspace, body.amount, note=body.reason))
    records.audit(
        db,
        "credits_adjusted",
        "user",
        user.id,
        actor_id=admin.user_id,
        reason=body.reason,
        before={"balance": before},
        after={"balance": after, "amount": body.amount},
    )
    await db.commit()
    return {"balance": after}
