"""Auth: bcrypt passwords + short-lived JWTs. Swap issue/verify for Supabase JWKS verification in production."""

import asyncio
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import bcrypt
import jwt
from fastapi import Depends, Header, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.errors import AppError
from app.db.models import Member
from app.db.session import get_db

ALGORITHM = "HS256"


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()


def verify_password(password: str, hashed: str) -> bool:
    return bcrypt.checkpw(password.encode(), hashed.encode())


# Checked against when the email is unknown, so a login takes the same time whether or not the account exists
_DUMMY_HASH = hash_password("timing-equaliser-not-a-real-password")


async def hash_password_async(password: str) -> str:
    """bcrypt is deliberately slow (~0.2 s of CPU): run it off the event loop so other requests keep flowing."""
    return await asyncio.to_thread(hash_password, password)


async def verify_password_async(password: str, hashed: str | None) -> bool:
    ok = await asyncio.to_thread(verify_password, password, hashed or _DUMMY_HASH)
    return ok and hashed is not None


def create_token(user_id: uuid.UUID, workspace_id: uuid.UUID) -> str:
    now = datetime.now(UTC)
    payload = {
        "sub": str(user_id),
        "ws": str(workspace_id),
        "iat": now,
        "exp": now + timedelta(minutes=settings.jwt_expiry_minutes),
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=ALGORITHM)


def decode_token(token: str) -> dict:
    try:
        return jwt.decode(token, settings.jwt_secret, algorithms=[ALGORITHM])
    except jwt.PyJWTError as exc:
        raise AppError("unauthorized", "Invalid or expired token", 401) from exc


@dataclass
class CurrentUser:
    user_id: uuid.UUID
    workspace_id: uuid.UUID
    role: str


async def _resolve(token: str, db: AsyncSession) -> CurrentUser:
    claims = decode_token(token)
    user_id, ws_id = uuid.UUID(claims["sub"]), uuid.UUID(claims["ws"])
    role = await db.scalar(select(Member.role).where(Member.user_id == user_id, Member.workspace_id == ws_id))
    if role is None:
        raise AppError("forbidden", "Not a member of this workspace", 403)
    return CurrentUser(user_id, ws_id, role)


async def current_user(
    authorization: str | None = Header(default=None), db: AsyncSession = Depends(get_db)
) -> CurrentUser:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise AppError("unauthorized", "Missing bearer token", 401)
    return await _resolve(authorization.split(" ", 1)[1], db)


async def current_user_sse(token: str = Query(...), db: AsyncSession = Depends(get_db)) -> CurrentUser:
    """EventSource cannot send headers, so the SSE endpoint takes the token as a query parameter."""
    return await _resolve(token, db)


def require_role(*roles: str):
    async def checker(user: CurrentUser = Depends(current_user)) -> CurrentUser:
        if user.role not in roles:
            raise AppError("forbidden", "Insufficient role", 403)
        return user

    return checker
