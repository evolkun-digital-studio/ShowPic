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
from app.db.models import Member, User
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
        "kind": "user",
        "iat": now,
        "exp": now + timedelta(minutes=settings.jwt_expiry_minutes),
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=ALGORITHM)


def create_admin_token(user_id: uuid.UUID) -> str:
    now = datetime.now(UTC)
    return jwt.encode({"sub": str(user_id), "kind": "admin", "iat": now,
                       "exp": now + timedelta(minutes=settings.jwt_expiry_minutes)},
                      settings.jwt_secret, algorithm=ALGORITHM)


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


@dataclass
class CurrentAdmin:
    user_id: uuid.UUID
    email: str


async def _resolve(token: str, db: AsyncSession) -> CurrentUser:
    claims = decode_token(token)
    if claims.get("kind", "user") != "user":
        raise AppError("forbidden", "This session is for site administration", 403)
    user_id, ws_id = uuid.UUID(claims["sub"]), uuid.UUID(claims["ws"])
    role = await db.scalar(select(Member.role).where(Member.user_id == user_id, Member.workspace_id == ws_id))
    if role is None:
        raise AppError("forbidden", "Not a member of this workspace", 403)
    return CurrentUser(user_id, ws_id, role)


async def current_admin(authorization: str | None = Header(default=None),
                        db: AsyncSession = Depends(get_db)) -> CurrentAdmin:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise AppError("unauthorized", "Missing administrator session", 401)
    claims = decode_token(authorization.split(" ", 1)[1])
    if claims.get("kind") != "admin":
        raise AppError("forbidden", "Administrator session required", 403)
    try:
        user_id = uuid.UUID(claims["sub"])
    except (KeyError, ValueError, TypeError) as exc:
        raise AppError("unauthorized", "Invalid administrator session", 401) from exc
    user = await db.get(User, user_id)
    allowed_ids = {value.strip().lower() for value in settings.site_admin_user_ids.split(",") if value.strip()}
    if not user or (user.site_role != "admin" and str(user_id).lower() not in allowed_ids):
        raise AppError("forbidden", "Site administrator access required", 403)
    return CurrentAdmin(user.id, user.email)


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
