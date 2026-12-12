import asyncio

from fastapi import APIRouter, Depends
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import storage
from app.core.config import settings
from app.core.errors import AppError
from app.core.redis import rate_limit
from app.core.security import (
    CurrentUser,
    create_token,
    current_user,
    hash_password_async,
    require_role,
    verify_password_async,
)
from app.db.models import AuditLog, Member, User, Workspace
from app.db.session import get_db
from app.modules.credits import ledger

router = APIRouter(prefix="/v1/auth", tags=["auth"])
account_router = APIRouter(prefix="/v1", tags=["account"])


class SignupIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=200)
    name: str | None = None
    brand_name: str = Field(min_length=1, max_length=200)


class LoginIn(BaseModel):
    email: EmailStr
    password: str


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"


class MeOut(BaseModel):
    user_id: str
    email: str
    name: str | None
    workspace_id: str
    workspace_name: str
    role: str
    plan: str


@router.post("/signup", response_model=TokenOut, status_code=201)
async def signup(body: SignupIn, db: AsyncSession = Depends(get_db)):
    email = body.email.lower()
    await rate_limit(f"signup:{email}", 5)
    if await db.scalar(select(User.id).where(User.email == email)):
        raise AppError("email_taken", "An account with this email already exists", 409)
    user = User(email=email, password_hash=await hash_password_async(body.password), name=body.name)
    ws = Workspace(name=body.brand_name)
    db.add_all([user, ws])
    try:
        await db.flush()
        db.add(Member(workspace_id=ws.id, user_id=user.id, role="owner"))
        await db.flush()
        if settings.signup_free_credits > 0:
            await db.run_sync(lambda s: ledger.grant(s, ws.id, settings.signup_free_credits, note="signup bonus"))
        await db.commit()
    except IntegrityError as exc:  # the same email signed up in a parallel request between the check and the insert
        await db.rollback()
        raise AppError("email_taken", "An account with this email already exists", 409) from exc
    return TokenOut(access_token=create_token(user.id, ws.id))


@router.post("/login", response_model=TokenOut)
async def login(body: LoginIn, db: AsyncSession = Depends(get_db)):
    await rate_limit(f"login:{body.email.lower()}", 10)
    user = await db.scalar(select(User).where(User.email == body.email.lower()))
    if not await verify_password_async(body.password, user.password_hash if user else None) or not user:
        raise AppError("invalid_credentials", "Email or password is incorrect", 401)
    member = await db.scalar(select(Member).where(Member.user_id == user.id).order_by(Member.created_at))
    if not member:
        raise AppError("no_workspace", "User has no workspace", 403)
    return TokenOut(access_token=create_token(user.id, member.workspace_id))


@router.get("/me", response_model=MeOut)
async def me(user: CurrentUser = Depends(current_user), db: AsyncSession = Depends(get_db)):
    u = await db.get(User, user.user_id)
    ws = await db.get(Workspace, user.workspace_id)
    return MeOut(
        user_id=str(u.id),
        email=u.email,
        name=u.name,
        workspace_id=str(ws.id),
        workspace_name=ws.name,
        role=user.role,
        plan=ws.plan,
    )


@account_router.delete("/account", status_code=204)
async def delete_account(user: CurrentUser = Depends(require_role("owner")), db: AsyncSession = Depends(get_db)):
    """GDPR / DPDP: delete the workspace, all its rows (cascade) and all its images."""
    db.add(
        AuditLog(
            actor_id=user.user_id,
            workspace_id=user.workspace_id,
            action="delete",
            entity="workspace",
            entity_id=str(user.workspace_id),
        )
    )
    ws = await db.get(Workspace, user.workspace_id)
    await db.delete(ws)
    others = await db.scalar(select(Member.id).where(Member.user_id == user.user_id))
    if not others:
        await db.delete(await db.get(User, user.user_id))
    await db.commit()
    # files last: if the commit failed the account still works with all its images. If this fails, the rows are
    # already gone and the leftover files are unreachable; a retry of delete_prefix can remove them.
    await asyncio.to_thread(storage.delete_prefix, f"ws/{user.workspace_id}/")
