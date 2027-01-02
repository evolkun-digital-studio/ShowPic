from datetime import UTC, datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.core import storage
from app.core.config import settings
from app.core.errors import AppError
from app.core.redis import rate_limit
from app.core.security import CurrentUser, current_user, hash_password, password_matches, require_role
from app.db.models import AuditLog, Member, TrainingConsent, User, Workspace
from app.db.session import get_db
from app.modules.auth.session_router import LoginOut, respond
from app.modules.subscriptions import service as subscriptions
from app.security import accounts, records
from app.security import login as login_flow
from app.security.context import client, normalize_email
from app.security.permissions import STAFF

router = APIRouter(prefix="/v1/auth", tags=["auth"])
account_router = APIRouter(prefix="/v1", tags=["account"])


class SignupIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=200)
    name: str | None = None
    brand_name: str = Field(min_length=1, max_length=200)


class LoginIn(BaseModel):
    email: EmailStr
    password: str = Field(max_length=200)


class MeOut(BaseModel):
    user_id: str
    email: str
    name: str | None
    workspace_id: str
    workspace_name: str
    role: str
    member_count: int
    plan: str


async def create_account(db: AsyncSession, email: str, password_hash: str, name: str | None, brand_name: str):
    """A user with their own workspace and free trial. The caller commits."""
    user = User(email=normalize_email(email), password_hash=password_hash, name=name)
    ws = Workspace(name=brand_name)
    db.add_all([user, ws])
    await db.flush()
    db.add(Member(workspace_id=ws.id, user_id=user.id, role="owner"))
    await db.flush()
    await subscriptions.start_trial(db, ws, email)
    return user, ws


async def limit_address(action: str, limit: int, window: int = 3600) -> None:
    """Per address, and only when TRUSTED_PROXY_HOPS says the address is real."""
    c = client()
    if c.ip_trusted:
        await rate_limit(f"{action}-ip:{c.ip}", limit, window)


@router.post("/signup", response_model=LoginOut, status_code=201)
async def signup(body: SignupIn, db: AsyncSession = Depends(get_db)):
    email = normalize_email(body.email)
    await rate_limit(f"signup:{email}", 5)
    await limit_address("signup", 20)
    if await accounts.is_blacklisted(db, email):
        records.login_event(db, "signup", success=False, surface="user", email=email, method="password", reason="blacklisted")
        await db.commit()
        raise AppError("signup_unavailable", "An account cannot be created with this email", 403)
    taken = AppError("email_taken", "An account with this email already exists", 409)
    if await db.scalar(select(User.id).where(User.email == email)):
        raise taken
    password_hash = await run_in_threadpool(hash_password, body.password)
    try:
        user, _ = await create_account(db, email, password_hash, body.name, body.brand_name)
        records.login_event(db, "signup", success=True, surface="user", user_id=user.id, method="password")
        result = await login_flow.proceed(db, user, kind="user", method="password")
    except IntegrityError as exc:  # two requests at once: the unique index let one of them through
        await db.rollback()
        raise taken from exc
    return await respond(db, result, 201)


async def identify(db: AsyncSession, email: str, password: str, surface: str) -> User:
    """The account these credentials belong to. Same answer and same time whether or not the account exists."""
    email = normalize_email(email)
    await rate_limit(f"{'admin-' if surface == 'admin' else ''}login:{email}", 10)
    await rate_limit(f"login-hour:{surface}:{email}", 40, 3600)
    await limit_address("login", 100)
    user = await db.scalar(select(User).where(User.email == email))
    if not await password_matches(password, user.password_hash if user else None):
        await login_flow.failed_password(db, email, user, surface)
        raise AppError("invalid_credentials", "Email or password is incorrect", 401)
    return user


@router.post("/login", response_model=LoginOut)
async def login(body: LoginIn, db: AsyncSession = Depends(get_db)):
    user = await identify(db, body.email, body.password, "user")
    return await respond(db, await login_flow.proceed(db, user, kind="user", method="password"))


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
    me = await db.get(User, user.user_id)
    if me.site_role in STAFF:
        raise AppError("staff_account", "An administrator account cannot be deleted here. Ask a super admin first.", 403)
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
    """Workspace consent for dataset exports and preference learning. Withdrawal erases local learning data."""
    ws = await db.get(Workspace, user.workspace_id, with_for_update=True)
    before = {"ml_consent": ws.ml_consent, "consent_policy_version": ws.consent_policy_version}
    if body.ml_consent != ws.ml_consent:
        if not body.ml_consent:
            from app.learning.runtime import purge_workspace

            await db.run_sync(lambda session: purge_workspace(session, ws.id))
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


# ---------------------------------------------------------------- training consent (uploaded photos, written feedback)
class TrainingConsentIn(BaseModel):
    training_consent: bool


async def _training_out(db: AsyncSession, ws: Workspace) -> dict:
    """Valid only under the current ML consent: withdrawing that one ends this one too, and agreeing to it again
    does not bring this one back (the dataset view applies the same rule)."""
    row = await db.get(TrainingConsent, ws.id)
    on = bool(row and ws.ml_consent and ws.ml_consent_at and row.granted_at >= ws.ml_consent_at)
    return {"training_consent": on, "granted_at": row.granted_at if on else None, "requires_ml_consent": not ws.ml_consent}


@account_router.get("/workspace/training-consent")
async def get_training_consent(user: CurrentUser = Depends(current_user), db: AsyncSession = Depends(get_db)):
    return await _training_out(db, await db.get(Workspace, user.workspace_id))


@account_router.patch("/workspace/training-consent")
async def set_training_consent(
    body: TrainingConsentIn, user: CurrentUser = Depends(require_role("owner")), db: AsyncSession = Depends(get_db)
):
    ws = await db.get(Workspace, user.workspace_id, with_for_update=True)
    before = await _training_out(db, ws)
    if body.training_consent and not ws.ml_consent:
        raise AppError("ml_consent_required", "Allow model improvement first", 409)
    if body.training_consent != before["training_consent"]:
        row = await db.get(TrainingConsent, ws.id)
        if body.training_consent:
            row = row or TrainingConsent(workspace_id=ws.id)
            row.granted_at, row.policy_version = datetime.now(UTC), settings.training_consent_policy_version
            db.add(row)
        else:
            await db.delete(row)
        db.add(
            AuditLog(
                actor_id=user.user_id,
                workspace_id=user.workspace_id,
                action="training_consent_on" if body.training_consent else "training_consent_off",
                entity="workspace",
                entity_id=str(user.workspace_id),
                before={"training_consent": before["training_consent"]},
                after={"training_consent": body.training_consent,
                       "policy_version": settings.training_consent_policy_version},
            )
        )
        await db.commit()
    return await _training_out(db, ws)
