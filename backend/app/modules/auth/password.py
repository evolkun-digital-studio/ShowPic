"""Forgotten passwords: an emailed, signed link that works once.

The link carries a fingerprint of the current password hash, so using it (or changing the password any other way)
makes every earlier link invalid without storing anything.
"""

import hashlib
import uuid
from datetime import UTC, datetime, timedelta

import jwt
from fastapi import APIRouter, BackgroundTasks, Depends
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.core import mailer
from app.core.config import settings
from app.core.errors import AppError
from app.core.redis import rate_limit
from app.core.security import ALGORITHM, hash_password
from app.db.models import User
from app.db.session import get_db
from app.security import accounts, records, sessions
from app.security.context import normalize_email
from app.security.models import UserSession

router = APIRouter(prefix="/v1/auth/password", tags=["auth"])

KIND = "password_reset"
EXPIRY_MINUTES = 30


class ForgotIn(BaseModel):
    email: EmailStr


class ResetIn(BaseModel):
    token: str = Field(min_length=1, max_length=2000)
    password: str = Field(min_length=8, max_length=200)


def _fingerprint(user: User) -> str:
    return hashlib.sha256(user.password_hash.encode()).hexdigest()[:32]


def make_token(user: User) -> str:
    exp = datetime.now(UTC) + timedelta(minutes=EXPIRY_MINUTES)
    return jwt.encode({"sub": str(user.id), "kind": KIND, "fp": _fingerprint(user), "exp": exp},
                      settings.jwt_secret, algorithm=ALGORITHM)


@router.post("/forgot", status_code=202)
async def forgot(body: ForgotIn, background: BackgroundTasks, db: AsyncSession = Depends(get_db)):
    """The answer is the same whether or not the account exists; the email goes out after the response."""
    if not mailer.configured():
        raise AppError("password_reset_unavailable", "Password reset by email is not available yet", 503)
    email = normalize_email(body.email)
    await rate_limit(f"password-forgot:{email}", 3, 15 * 60)
    user = await db.scalar(select(User).where(User.email == email))
    if user and accounts.status_of(user) not in ("suspended", "blocked") and not await accounts.is_blacklisted(db, email):
        # In the fragment: browsers never send it to a server, so the link's secret stays out of access logs
        link = f"{settings.web_base_url.rstrip('/')}/reset-password#token={make_token(user)}"
        background.add_task(
            mailer.send, user.email, "Reset your Drapecam password",
            f"Use this link to choose a new password. It works once and expires in {EXPIRY_MINUTES} minutes.\n\n"
            f"{link}\n\nIf you did not ask for this, ignore this email. Your password has not changed.\n",
        )
    return {"ok": True}


@router.post("/reset")
async def reset(body: ResetIn, db: AsyncSession = Depends(get_db)):
    invalid = AppError("invalid_reset_token", "This reset link is invalid or has expired. Request a new one.", 400)
    try:
        claims = jwt.decode(body.token, settings.jwt_secret, algorithms=[ALGORITHM],
                            options={"require": ["exp", "sub"]})
        user_id = uuid.UUID(claims["sub"])
    except (jwt.PyJWTError, ValueError) as exc:
        raise invalid from exc
    if claims.get("kind") != KIND:
        raise invalid
    user = await db.get(User, user_id, with_for_update=True)  # two uses of one link cannot both pass the check below
    if user is None or claims.get("fp") != _fingerprint(user):
        raise invalid
    user.password_hash = await run_in_threadpool(hash_password, body.password)
    user.email_verified_at = user.email_verified_at or datetime.now(UTC)  # the link was read in this mailbox
    await sessions.revoke(db, UserSession.user_id == user.id, reason="password changed", by=user.id)
    records.audit(db, "password_reset", "user", user.id, actor_id=user.id)
    await records.notify(db, user.email, "Your password was changed", "You were logged out on every device.",
                         key=f"password:{_fingerprint(user)}")
    await db.commit()
    return {"ok": True}
