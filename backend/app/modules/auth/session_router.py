"""Second login step, refresh, logout, and what people manage about their own account: sessions, 2FA, Google link."""

import uuid

from fastapi import APIRouter, Cookie, Depends, Header
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.errors import AppError, not_found
from app.core.security import CurrentUser, current_user, password_matches
from app.db.models import User
from app.db.session import get_db
from app.security import login, policy, records, sessions
from app.security.models import RecoveryCode, UserSession
from app.security.permissions import STAFF

router = APIRouter(prefix="/v1/auth", tags=["auth"])
account = APIRouter(prefix="/v1/account", tags=["account"])
REFRESH_COOKIE = "dc_refresh"


class LoginOut(BaseModel):
    """Either access_token, or two_factor with the challenge that POST /v1/auth/2fa/* answers."""

    access_token: str | None = None
    token_type: str = "bearer"
    two_factor: str | None = None  # verify | enroll
    challenge: str | None = None
    recovery_codes: list[str] | None = None


def set_refresh(response, token: str, max_age: int) -> None:
    """Strict and only sent to the auth endpoints: no other site, and no other endpoint, ever causes it to be used."""
    response.set_cookie(
        REFRESH_COOKIE,
        token,
        max_age=max_age,
        path=f"{settings.cookie_path}/v1/auth",
        httponly=True,
        samesite="strict",
        secure=settings.web_base_url.startswith("https://"),
    )


async def respond(db: AsyncSession, result: dict, status: int = 200, **extra) -> JSONResponse:
    body = LoginOut(**{k: v for k, v in result.items() if k in LoginOut.model_fields}, **extra)
    response = JSONResponse(
        body.model_dump(exclude_none=True), status_code=status, headers={"Cache-Control": "no-store"}
    )
    if result.get("refresh"):
        set_refresh(response, result["refresh"], (await policy.read(db)).user_session_days * 86400)
    return response


class CodeIn(BaseModel):
    code: str = Field(min_length=6, max_length=40)


class ChallengeIn(BaseModel):
    challenge: str = Field(min_length=10, max_length=200)


class ChallengeCodeIn(ChallengeIn, CodeIn):
    pass


@router.post("/2fa/verify", response_model=LoginOut)
async def verify(body: ChallengeCodeIn, db: AsyncSession = Depends(get_db)):
    return await respond(db, await login.verify_challenge(db, body.challenge, body.code, kind="user"))


@router.post("/2fa/enroll")
async def enroll(body: ChallengeIn, db: AsyncSession = Depends(get_db)):
    """Setting 2FA up during login, where the policy requires it. The challenge gives access to nothing else."""
    _, user = await login.open_challenge(db, body.challenge, kind="user", purpose="enroll")
    return JSONResponse(await login.begin_enrolment(db, user), headers={"Cache-Control": "no-store"})


@router.post("/2fa/enroll/confirm", response_model=LoginOut)
async def enroll_confirm(body: ChallengeCodeIn, db: AsyncSession = Depends(get_db)):
    result, codes = await confirm_during_login(db, body, "user")
    return await respond(db, result, recovery_codes=codes)


async def confirm_during_login(db: AsyncSession, body: ChallengeCodeIn, kind: str) -> tuple[dict, list[str]]:
    challenge, user = await login.open_challenge(db, body.challenge, kind=kind, purpose="enroll")
    try:
        codes = await login.confirm_enrolment(db, user, body.code)
    except AppError as exc:
        if exc.code == "invalid_code":
            challenge.attempts += 1
            await db.commit()
        raise
    challenge.used_at = func.now()
    return await login.finish(db, user, kind=kind, method=challenge.auth_method, mfa=True), codes


@router.post("/refresh", response_model=LoginOut)
async def refresh(
    token: str | None = Cookie(default=None, alias=REFRESH_COOKIE),
    x_requested_with: str | None = Header(default=None),
    db: AsyncSession = Depends(get_db),
):
    if x_requested_with != "drapecam":  # a header another site cannot send without CORS permission (CSRF)
        raise AppError("forbidden", "Missing request header", 403)
    session, fresh = await sessions.rotate(db, token)
    user = await db.get(User, session.user_id)
    try:
        await login.ensure_usable(db, user, surface="user", method="refresh")
    except AppError as exc:
        raise AppError("session_expired", "Your session has ended. Log in again.", 401) from exc
    workspace = await sessions.workspace_of(db, user.id)
    await db.commit()
    return await respond(db, {"access_token": sessions.access_token(session, workspace), "refresh": fresh})


@router.post("/logout", status_code=204)
async def logout(
    token: str | None = Cookie(default=None, alias=REFRESH_COOKIE),
    user: CurrentUser = Depends(current_user),
    db: AsyncSession = Depends(get_db),
):
    await sessions.revoke(db, UserSession.id == user.session_id, reason="logout", by=user.user_id)
    await db.commit()
    response = JSONResponse(None, status_code=204)
    response.delete_cookie(REFRESH_COOKIE, path=f"{settings.cookie_path}/v1/auth")
    return response


# ---------------------------------------------------------------- my sessions
def session_out(s: UserSession, current: uuid.UUID | None = None) -> dict:
    return {
        "id": s.id,
        "kind": s.kind,
        "auth_method": s.auth_method,
        "created_at": s.created_at,
        "last_seen_at": s.last_seen_at,
        "expires_at": s.expires_at,
        "two_factor": s.mfa_at is not None,
        "user_agent": s.user_agent,
        "ip": s.ip,
        "revoked_at": s.revoked_at,
        "revoke_reason": s.revoke_reason,
        "current": s.id == current,
    }


def is_open():
    return UserSession.revoked_at.is_(None), UserSession.expires_at > func.now()


@account.get("/sessions")
async def my_sessions(user: CurrentUser = Depends(current_user), db: AsyncSession = Depends(get_db)):
    rows = await db.scalars(
        select(UserSession)
        .where(UserSession.user_id == user.user_id, *is_open())
        .order_by(UserSession.last_seen_at.desc())
        .limit(100)
    )
    return [session_out(s, user.session_id) for s in rows]


@account.delete("/sessions/{session_id}", status_code=204)
async def end_session(
    session_id: uuid.UUID, user: CurrentUser = Depends(current_user), db: AsyncSession = Depends(get_db)
):
    if not await sessions.revoke(
        db,
        UserSession.id == session_id,
        UserSession.user_id == user.user_id,
        reason="ended by the owner",
        by=user.user_id,
    ):
        raise not_found("Session")
    await db.commit()


@account.post("/sessions/revoke-others")
async def end_other_sessions(user: CurrentUser = Depends(current_user), db: AsyncSession = Depends(get_db)):
    ended = await sessions.revoke(
        db,
        UserSession.user_id == user.user_id,
        UserSession.id != user.session_id,
        reason="ended by the owner",
        by=user.user_id,
    )
    await db.commit()
    return {"ended": ended}


# ---------------------------------------------------------------- my two-factor authentication
class ConfirmIn(BaseModel):
    """Proof that it is still you: the code when 2FA is on, otherwise the password."""

    password: str | None = Field(default=None, max_length=200)
    code: str | None = Field(default=None, max_length=40)


async def confirmed(db: AsyncSession, user: CurrentUser, body: ConfirmIn) -> User:
    row = await db.get(User, user.user_id)
    ok = bool(body.password) and await password_matches(body.password, row.password_hash)
    await login.step_up(db, row, user.session_id, code=body.code, password_ok=ok, surface="user")
    return row


@account.get("/2fa")
async def two_factor_status(user: CurrentUser = Depends(current_user), db: AsyncSession = Depends(get_db)):
    found, me = await login.two_factor(db, user.user_id), await db.get(User, user.user_id)
    left = await db.scalar(
        select(func.count())
        .select_from(RecoveryCode)
        .where(RecoveryCode.user_id == user.user_id, RecoveryCode.used_at.is_(None))
    )
    return {
        "available": settings.two_factor_enabled,
        "enabled": bool(found and found.enabled_at),
        "enabled_at": found.enabled_at if found else None,
        "recovery_codes_left": left,
        "required": me.site_role in STAFF or (await policy.read(db)).require_user_2fa,
    }


@account.post("/2fa/enroll")
async def my_enroll(body: ConfirmIn, user: CurrentUser = Depends(current_user), db: AsyncSession = Depends(get_db)):
    """First setup, or a new device. The old device keeps working until the new one is confirmed."""
    return JSONResponse(
        await login.begin_enrolment(db, await confirmed(db, user, body)), headers={"Cache-Control": "no-store"}
    )


@account.post("/2fa/confirm")
async def my_confirm(body: CodeIn, user: CurrentUser = Depends(current_user), db: AsyncSession = Depends(get_db)):
    codes = await login.confirm_enrolment(db, await db.get(User, user.user_id), body.code)
    await sessions.revoke(
        db,
        UserSession.user_id == user.user_id,
        UserSession.id != user.session_id,
        reason="2FA changed",
        by=user.user_id,
    )
    await db.commit()
    return JSONResponse({"recovery_codes": codes}, headers={"Cache-Control": "no-store"})


@account.post("/2fa/recovery-codes")
async def my_recovery_codes(
    body: ConfirmIn, user: CurrentUser = Depends(current_user), db: AsyncSession = Depends(get_db)
):
    me = await confirmed(db, user, body)
    found = await login.two_factor(db, me.id)
    if not found or not found.enabled_at:
        raise AppError("two_factor_off", "Two-factor authentication is not on", 409)
    codes = await login.replace_recovery_codes(db, me)
    records.audit(db, "recovery_codes_replaced", "user", me.id, actor_id=me.id)
    await records.notify(
        db,
        me.email,
        "New recovery codes were created",
        "Your earlier recovery codes no longer work.",
        key=f"codes:{me.id}:{uuid.uuid4()}",
    )
    await db.commit()
    return JSONResponse({"recovery_codes": codes}, headers={"Cache-Control": "no-store"})


@account.post("/2fa/disable")
async def my_disable(body: ConfirmIn, user: CurrentUser = Depends(current_user), db: AsyncSession = Depends(get_db)):
    me = await confirmed(db, user, body)
    if me.site_role in STAFF or (await policy.read(db)).require_user_2fa:
        raise AppError("two_factor_required", "Two-factor authentication is required for your account", 403)
    await login.remove_two_factor(db, me, by=me.id)
    await sessions.revoke(
        db, UserSession.user_id == me.id, UserSession.id != user.session_id, reason="2FA changed", by=me.id
    )
    await db.commit()
    return {"ok": True}
