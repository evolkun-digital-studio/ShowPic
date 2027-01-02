"""Administrator login. Sessions opened here are not valid for customer routes, and always need an authenticator code."""

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.core.config import settings
from app.core.errors import AppError
from app.core.redis import rate_limit
from app.core.security import CurrentAdmin, current_admin, hash_password, password_matches
from app.db.models import User
from app.db.session import get_db
from app.modules.auth.router import identify
from app.modules.auth.session_router import (
    ChallengeCodeIn,
    ChallengeIn,
    CodeIn,
    ConfirmIn,
    confirm_during_login,
    is_open,
    session_out,
)
from app.security import accounts, records, sessions
from app.security import login as login_flow
from app.security.context import keyed_hash
from app.security.models import AdminInvitation, UserSession
from app.security.permissions import ADMIN, STAFF, SUPER_ADMIN

router = APIRouter(prefix="/v1/admin/auth", tags=["admin-auth"])
NO_STORE = {"Cache-Control": "no-store"}


class AdminLoginIn(BaseModel):
    email: EmailStr
    password: str = Field(max_length=200)


def _answer(result: dict, **extra) -> JSONResponse:
    body = {k: v for k, v in result.items() if k in ("access_token", "two_factor", "challenge")}
    if "expires_at" in result:
        body |= {"token_type": "bearer", "expires_at": result["expires_at"].isoformat()}
    return JSONResponse(body | extra, headers=NO_STORE)


@router.post("/login")
async def login(body: AdminLoginIn, db: AsyncSession = Depends(get_db)):
    """A challenge to verify the code, or to set 2FA up the first time. A session only if TWO_FACTOR_ENABLED is false."""
    user = await identify(db, body.email, body.password, "admin")
    if user.site_role not in STAFF:
        records.login_event(
            db,
            "login",
            success=False,
            surface="admin",
            user_id=user.id,
            method="password",
            reason="not_an_administrator",
        )
        await records.security_event(
            db,
            "admin_login_denied",
            "medium",
            "A customer account tried to sign in to the admin panel.",
            subject=str(user.id),
            user_id=user.id,
        )
        await db.commit()
        raise AppError("invalid_credentials", "Email or password is incorrect", 401)
    return _answer(await login_flow.proceed(db, user, kind="admin", method="password"))


@router.post("/2fa/verify")
async def verify(body: ChallengeCodeIn, db: AsyncSession = Depends(get_db)):
    return _answer(await login_flow.verify_challenge(db, body.challenge, body.code, kind="admin"))


@router.post("/2fa/enroll")
async def enroll(body: ChallengeIn, db: AsyncSession = Depends(get_db)):
    _, user = await login_flow.open_challenge(db, body.challenge, kind="admin", purpose="enroll")
    return JSONResponse(await login_flow.begin_enrolment(db, user), headers=NO_STORE)


@router.post("/2fa/enroll/confirm")
async def enroll_confirm(body: ChallengeCodeIn, db: AsyncSession = Depends(get_db)):
    result, codes = await confirm_during_login(db, body, "admin")
    return _answer(result, recovery_codes=codes)


@router.get("/me")
async def me(admin: CurrentAdmin = Depends(current_admin)):
    return {
        "user_id": str(admin.user_id),
        "email": admin.email,
        "name": admin.name,
        "role": admin.role,
        "permissions": sorted(admin.permissions),
        "two_factor": settings.two_factor_enabled,
    }


@router.post("/step-up")
async def step_up(body: ConfirmIn, admin: CurrentAdmin = Depends(current_admin), db: AsyncSession = Depends(get_db)):
    """Opens the ten minutes in which permit(..., fresh=True) actions are possible."""
    user = await db.get(User, admin.user_id)
    ok = False
    if not settings.two_factor_enabled and body.password:  # the password never replaces a code while 2FA is on
        await rate_limit(f"step-up:{user.id}", 10, 15 * 60)
        ok = await password_matches(body.password, user.password_hash)
    await login_flow.step_up(db, user, admin.session_id, code=body.code, password_ok=ok, surface="admin")
    return {"ok": True}


@router.post("/logout", status_code=204)
async def logout(admin: CurrentAdmin = Depends(current_admin), db: AsyncSession = Depends(get_db)):
    await sessions.revoke(db, UserSession.id == admin.session_id, reason="logout", by=admin.user_id)
    await db.commit()


# ---------------------------------------------------------------- an administrator's own security
@router.get("/sessions")
async def my_sessions(admin: CurrentAdmin = Depends(current_admin), db: AsyncSession = Depends(get_db)):
    rows = await db.scalars(
        select(UserSession)
        .where(UserSession.user_id == admin.user_id, *is_open())
        .order_by(UserSession.last_seen_at.desc())
        .limit(100)
    )
    return [session_out(s, admin.session_id) for s in rows]


@router.post("/sessions/revoke-others")
async def end_my_other_sessions(admin: CurrentAdmin = Depends(current_admin), db: AsyncSession = Depends(get_db)):
    ended = await sessions.revoke(
        db,
        UserSession.user_id == admin.user_id,
        UserSession.id != admin.session_id,
        reason="ended by the owner",
        by=admin.user_id,
    )
    await db.commit()
    return {"ended": ended}


async def _confirmed(db: AsyncSession, admin: CurrentAdmin, code: str) -> User:
    user = await db.get(User, admin.user_id)
    await login_flow.step_up(db, user, admin.session_id, code=code, password_ok=False, surface="admin")
    return user


@router.post("/recovery-codes")
async def my_recovery_codes(
    body: CodeIn, admin: CurrentAdmin = Depends(current_admin), db: AsyncSession = Depends(get_db)
):
    user = await _confirmed(db, admin, body.code)
    codes = await login_flow.replace_recovery_codes(db, user)
    records.audit(db, "recovery_codes_replaced", "user", user.id, actor_id=user.id)
    await db.commit()
    return JSONResponse({"recovery_codes": codes}, headers=NO_STORE)


@router.post("/device")
async def new_device(body: CodeIn, admin: CurrentAdmin = Depends(current_admin), db: AsyncSession = Depends(get_db)):
    """Moving to another phone. The old one keeps working until the new one has produced a code."""
    return JSONResponse(
        await login_flow.begin_enrolment(db, await _confirmed(db, admin, body.code)), headers=NO_STORE
    )


@router.post("/device/confirm")
async def confirm_device(
    body: CodeIn, admin: CurrentAdmin = Depends(current_admin), db: AsyncSession = Depends(get_db)
):
    codes = await login_flow.confirm_enrolment(db, await db.get(User, admin.user_id), body.code)
    await sessions.revoke(
        db,
        UserSession.user_id == admin.user_id,
        UserSession.id != admin.session_id,
        reason="2FA changed",
        by=admin.user_id,
    )
    await db.commit()
    return JSONResponse({"recovery_codes": codes}, headers=NO_STORE)


class AcceptIn(BaseModel):
    token: str = Field(min_length=20, max_length=200)
    password: str = Field(min_length=1, max_length=72)  # a new one needs 12 characters, an existing one is as it is
    name: str | None = Field(default=None, max_length=200)


@router.post("/invitations/accept")
async def accept_invitation(body: AcceptIn, db: AsyncSession = Depends(get_db)):
    """A new account gets the chosen password. An existing one has to confirm its own: a link that was forwarded must not
    hand over somebody's account. Signing in afterwards starts with setting up 2FA."""
    token_hash = keyed_hash(body.token, "invitation")
    await rate_limit(f"invitation:{token_hash[:16]}", 10, 15 * 60)
    invite = await db.scalar(
        select(AdminInvitation)
        .where(
            AdminInvitation.token_hash == token_hash,
            AdminInvitation.accepted_at.is_(None),
            AdminInvitation.revoked_at.is_(None),
            AdminInvitation.expires_at > func.now(),
        )
        .with_for_update()
    )
    if invite is None:
        raise AppError("invalid_invitation", "This invitation is not valid any more. Ask for a new one.", 400)
    inviter = await db.get(User, invite.invited_by) if invite.invited_by else None
    if inviter is None or inviter.site_role != SUPER_ADMIN or accounts.status_of(inviter) != "active":
        raise AppError("invalid_invitation", "This invitation is not valid any more. Ask for a new one.", 400)
    if await accounts.is_blacklisted(db, invite.email):
        raise login_flow.unavailable()
    user = await db.scalar(select(User).where(User.email == invite.email).with_for_update())
    if user is None:
        if len(body.password) < 12:
            raise AppError("weak_password", "Use at least 12 characters", 422)
        user = User(
            email=invite.email,
            name=(body.name or invite.name or "").strip() or None,
            password_hash=await run_in_threadpool(hash_password, body.password),
        )
        db.add(user)
        await db.flush()
    elif not await password_matches(body.password, user.password_hash):
        raise AppError(
            "invalid_credentials", "You already have an account with this email. Enter its current password.", 401
        )
    else:
        await login_flow.ensure_usable(db, user, surface="admin", method="invitation")
    before = user.site_role
    if before not in STAFF:
        user.site_role = ADMIN
    invite.accepted_at = func.now()
    records.audit(
        db,
        "admin_created",
        "user",
        user.id,
        actor_id=invite.invited_by,
        before={"role": before},
        after={"role": user.site_role},
    )
    await db.commit()
    return {"email": user.email}
