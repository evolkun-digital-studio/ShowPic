"""Auth: bcrypt passwords + short-lived JWTs. Swap issue/verify for Supabase JWKS verification in production."""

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


async def current_user_sse(
    authorization: str | None = Header(default=None),
    token: str | None = Query(default=None),
    db: AsyncSession = Depends(get_db),
) -> CurrentUser:
    """Prefer an Authorization header (fetch-based SSE); query tokens remain a compatibility fallback."""
    bearer = None
    if authorization and authorization.lower().startswith("bearer "):
        bearer = authorization.split(" ", 1)[1]
    if not (bearer or token):
        raise AppError("unauthorized", "Missing bearer token", 401)
    return await _resolve(bearer or token, db)


def require_role(*roles: str):
    async def checker(user: CurrentUser = Depends(current_user)) -> CurrentUser:
        if user.role not in roles:
            raise AppError("forbidden", "Insufficient role", 403)
        return user

    return checker
