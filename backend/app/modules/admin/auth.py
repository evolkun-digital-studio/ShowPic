"""Site administrator login. Tokens issued here are not valid for customer routes."""

from fastapi import APIRouter, Depends
from pydantic import BaseModel, EmailStr
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.errors import AppError
from app.core.redis import rate_limit
from app.core.security import CurrentAdmin, create_admin_token, current_admin, verify_password
from app.db.models import User
from app.db.session import get_db

router = APIRouter(prefix="/v1/admin/auth", tags=["admin-auth"])


class AdminLoginIn(BaseModel):
    email: EmailStr
    password: str


@router.post("/login")
async def login(body: AdminLoginIn, db: AsyncSession = Depends(get_db)):
    email = body.email.lower()
    await rate_limit(f"admin-login:{email}", 10)
    user = await db.scalar(select(User).where(User.email == email))
    allowed_ids = {value.strip().lower() for value in settings.site_admin_user_ids.split(",") if value.strip()}
    if not user or not verify_password(body.password, user.password_hash) or (
        user.site_role != "admin" and str(user.id).lower() not in allowed_ids
    ):
        raise AppError("invalid_credentials", "Email or password is incorrect", 401)
    return {"access_token": create_admin_token(user.id), "token_type": "bearer",
            "expires_in": settings.jwt_expiry_minutes * 60}


@router.get("/me")
async def me(admin: CurrentAdmin = Depends(current_admin)):
    return {"user_id": str(admin.user_id), "email": admin.email, "role": "admin"}
