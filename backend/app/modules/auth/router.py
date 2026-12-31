from datetime import UTC, datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import storage
from app.core.config import settings
from app.core.errors import AppError
from app.core.redis import rate_limit
from app.core.security import CurrentUser, create_token, current_user, hash_password, require_role, verify_password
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
    member_count: int
    plan: str


@router.post("/signup", response_model=TokenOut, status_code=201)
async def signup(body: SignupIn, db: AsyncSession = Depends(get_db)):
    await rate_limit(f"signup:{body.email}", 5)
    email = body.email.lower()
    if await db.scalar(select(User.id).where(User.email == email)):
        raise AppError("email_taken", "An account with this email already exists", 409)
    user = User(email=email, password_hash=hash_password(body.password), name=body.name)
    ws = Workspace(name=body.brand_name)
    db.add_all([user, ws])
    await db.flush()
    db.add(Member(workspace_id=ws.id, user_id=user.id, role="owner"))
    await db.flush()
    if settings.signup_free_credits > 0:
        await db.run_sync(lambda s: ledger.grant(s, ws.id, settings.signup_free_credits, note="signup bonus"))
    await db.commit()
    return TokenOut(access_token=create_token(user.id, ws.id))


@router.post("/login", response_model=TokenOut)
async def login(body: LoginIn, db: AsyncSession = Depends(get_db)):
    await rate_limit(f"login:{body.email.lower()}", 10)
    user = await db.scalar(select(User).where(User.email == body.email.lower()))
    if not user or not verify_password(body.password, user.password_hash):
        raise AppError("invalid_credentials", "Email or password is incorrect", 401)
    member = await db.scalar(select(Member).where(Member.user_id == user.id).order_by(Member.created_at))
    if not member:
        raise AppError("no_workspace", "User has no workspace", 403)
    return TokenOut(access_token=create_token(user.id, member.workspace_id))


@router.get("/me", response_model=MeOut)
async def me(user: CurrentUser = Depends(current_user), db: AsyncSession = Depends(get_db)):
    u = await db.get(User, user.user_id)
    ws = await db.get(Workspace, user.workspace_id)
    members = await db.scalar(select(func.count()).select_from(Member).where(Member.workspace_id == ws.id))
    return MeOut(
        user_id=str(u.id),
        email=u.email,
        name=u.name,
        workspace_id=str(ws.id),
        workspace_name=ws.name,
        role=user.role,
        member_count=members,
        plan=ws.plan,
    )


@account_router.delete("/account", status_code=204)
async def delete_account(user: CurrentUser = Depends(require_role("owner")), db: AsyncSession = Depends(get_db)):
    """GDPR / DPDP: delete the workspace, all its rows (cascade) and all its images."""
    storage.delete_prefix(f"ws/{user.workspace_id}/")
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


# ---------------------------------------------------------------- ML consent
class MlConsentIn(BaseModel):
    ml_consent: bool


class MlConsentOut(BaseModel):
    ml_consent: bool
    ml_consent_at: datetime | None
    consent_policy_version: str | None
    current_policy_version: str


def _consent_out(ws: Workspace) -> MlConsentOut:
    return MlConsentOut(
        ml_consent=ws.ml_consent,
        ml_consent_at=ws.ml_consent_at,
        consent_policy_version=ws.consent_policy_version,
        current_policy_version=settings.ml_consent_policy_version,
    )


@account_router.get("/workspace/ml-consent", response_model=MlConsentOut)
async def get_ml_consent(user: CurrentUser = Depends(current_user), db: AsyncSession = Depends(get_db)):
    return _consent_out(await db.get(Workspace, user.workspace_id))


@account_router.patch("/workspace/ml-consent", response_model=MlConsentOut)
async def set_ml_consent(
    body: MlConsentIn, user: CurrentUser = Depends(require_role("owner")), db: AsyncSession = Depends(get_db)
):
    """Opt in to (or out of) using this workspace's generated images to improve ShowPic's models. Only the dataset
    views read it; turning it off removes the workspace from every export made afterwards. Every change is audited."""
    ws = await db.get(Workspace, user.workspace_id, with_for_update=True)
    before = {"ml_consent": ws.ml_consent, "consent_policy_version": ws.consent_policy_version}
    if body.ml_consent != ws.ml_consent:
        ws.ml_consent = body.ml_consent
        ws.ml_consent_at = datetime.now(UTC) if body.ml_consent else None
        ws.consent_policy_version = settings.ml_consent_policy_version if body.ml_consent else None
        db.add(
            AuditLog(
                actor_id=user.user_id,
                workspace_id=user.workspace_id,
                action="ml_consent_on" if body.ml_consent else "ml_consent_off",
                entity="workspace",
                entity_id=str(user.workspace_id),
                before=before,
                after={"ml_consent": ws.ml_consent, "consent_policy_version": ws.consent_policy_version},
            )
        )
        await db.commit()
        await db.refresh(ws)
    return _consent_out(ws)
