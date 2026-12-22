import uuid
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import storage
from app.core.config import settings
from app.core.errors import AppError, not_found
from app.core.redis import rate_limit
from app.core.security import CurrentUser, current_user
from app.core.uploads import verify_upload
from app.db.models import Apparel, UploadIntent
from app.db.session import get_db

router = APIRouter(prefix="/v1", tags=["Apparels"])

CATEGORIES = {"top", "shirt", "tshirt", "dress", "jacket", "coat", "trousers", "jeans", "skirt", "gown", "lehenga", "saree", "knitwear", "other"}


# ---------- uploads ----------
class SignFile(BaseModel):
    content_type: str
    size: int = Field(gt=0)


class SignIn(BaseModel):
    files: list[SignFile] = Field(min_length=1, max_length=20)


class SignedUpload(BaseModel):
    key: str
    url: str
    content_type: str


@router.post("/uploads/sign", response_model=list[SignedUpload])
async def sign_uploads(
    body: SignIn, user: CurrentUser = Depends(current_user), db: AsyncSession = Depends(get_db)
):
    await rate_limit(f"uploads_sign:{user.workspace_id}", settings.file_put_rate_limit_per_minute)
    out = []
    for f in body.files:
        if f.content_type not in storage.ALLOWED_TYPES:
            raise AppError("unsupported_type", f"Unsupported file type {f.content_type}", 415)
        if f.size > settings.max_upload_bytes:
            raise AppError("file_too_large", "File exceeds the upload limit", 413, {"max": settings.max_upload_bytes})
        key = storage.upload_key(user.workspace_id, f.content_type)
        db.add(
            UploadIntent(
                object_key=key,
                workspace_id=user.workspace_id,
                content_type=f.content_type,
                max_size=f.size,
                expires_at=datetime.now(UTC) + timedelta(seconds=settings.presign_expiry_seconds),
            )
        )
        out.append(SignedUpload(key=key, url=storage.presign_put(key, f.content_type), content_type=f.content_type))
    await db.commit()
    return out


# ---------- Apparels ----------
class ApparelIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    category: str = "top"
    source_keys: list[str] = Field(min_length=1, max_length=5, description="Front shot first, then back/detail shots")


class ApparelConfirmIn(BaseModel):
    """The brand corrects and confirms what we read. Confirmed fields become must-keep constraints."""

    colour_names: list[str] = Field(default_factory=list, max_length=5)
    material: str | None = None
    pattern: str | None = None  # solid | stripes | check | print | logo | other
    must_keep: list[str] = Field(default_factory=list, max_length=12, description="e.g. '3 gold buttons'")
    notes: str | None = Field(default=None, max_length=500)


class ApparelOut(BaseModel):
    id: uuid.UUID
    name: str
    category: str
    status: str
    confirmed: bool
    Apparel_json: dict
    input_quality: dict
    image_url: str | None
    clean_url: str | None
    created_at: datetime


def Apparel_out(g: Apparel) -> ApparelOut:
    return ApparelOut(
        id=g.id,
        name=g.name,
        category=g.category,
        status=g.status,
        confirmed=g.confirmed,
        Apparel_json=g.Apparel_json,
        input_quality=g.input_quality,
        image_url=storage.presign_get(g.source_keys[0] if g.source_keys else None),
        clean_url=storage.presign_get(g.clean_key),
        created_at=g.created_at,
    )


async def get_Apparel(db: AsyncSession, user: CurrentUser, Apparel_id: uuid.UUID) -> Apparel:
    g = await db.get(Apparel, Apparel_id)
    if not g or g.workspace_id != user.workspace_id:
        raise not_found("Apparel")
    return g


@router.post("/Apparels", response_model=ApparelOut, status_code=201)
async def create_Apparel(
    body: ApparelIn, user: CurrentUser = Depends(current_user), db: AsyncSession = Depends(get_db)
):
    if body.category not in CATEGORIES:
        raise AppError("invalid_category", f"Category must be one of {sorted(CATEGORIES)}")
    for key in body.source_keys:  # ownership, intent, type and size (presigned PUT cannot cap size)
        await verify_upload(db, user.workspace_id, key)
    g = Apparel(
        workspace_id=user.workspace_id,
        name=body.name,
        category=body.category,
        source_keys=body.source_keys,
        status="analysing",
        analysis_attempts=1,
        analysis_heartbeat_at=datetime.now(UTC),
    )
    db.add(g)
    from app.workers import outbox

    await db.flush()
    logical_key = f"garments.analyse:{g.id}:1"
    await db.run_sync(
        lambda s: outbox.add(
            s,
            workspace_id=user.workspace_id,
            job_type="garments.analyse",
            payload={"garment_id": str(g.id)},
            queue="analysis-vision-qa",
            logical_key=logical_key,
        )
    )
    await db.commit()
    await outbox.nudge_async(logical_key)
    return Apparel_out(g)


@router.get("/Apparels", response_model=list[ApparelOut])
async def list_Apparels(
    user: CurrentUser = Depends(current_user),
    db: AsyncSession = Depends(get_db),
    before: datetime | None = Query(default=None, description="Cursor: created_at of the last item"),
    limit: int = Query(default=30, le=100),
):
    q = select(Apparel).where(Apparel.workspace_id == user.workspace_id)
    if before:
        q = q.where(Apparel.created_at < before)
    rows = (await db.scalars(q.order_by(Apparel.created_at.desc()).limit(limit))).all()
    return [Apparel_out(g) for g in rows]


@router.get("/Apparels/{Apparel_id}", response_model=ApparelOut)
async def read_Apparel(
    Apparel_id: uuid.UUID, user: CurrentUser = Depends(current_user), db: AsyncSession = Depends(get_db)
):
    return Apparel_out(await get_Apparel(db, user, Apparel_id))


@router.post("/Apparels/{Apparel_id}/reanalyse", response_model=ApparelOut)
async def reanalyse_Apparel(
    Apparel_id: uuid.UUID, user: CurrentUser = Depends(current_user), db: AsyncSession = Depends(get_db)
):
    """Re-run the input checks on a rejected Apparel (e.g. after thresholds changed, or after analysis could not
    finish: issues=["analysis_failed"]) without re-uploading."""
    g = await get_Apparel(db, user, Apparel_id)
    if g.status != "rejected":
        raise AppError("Apparel_not_rejected", "Only rejected Apparels can be checked again", 409)
    from app.workers import garment_analysis, outbox

    await db.run_sync(lambda s: garment_analysis.reset_for_dispatch(s, g))
    logical_key = outbox.recovery_key(f"garments.analyse:{g.id}")
    await db.run_sync(
        lambda s: outbox.add(
            s,
            workspace_id=user.workspace_id,
            job_type="garments.analyse",
            payload={"garment_id": str(g.id)},
            queue="analysis-vision-qa",
            logical_key=logical_key,
        )
    )
    await db.commit()
    await outbox.nudge_async(logical_key)
    return Apparel_out(g)


@router.post("/Apparels/{Apparel_id}/confirm", response_model=ApparelOut)
async def confirm_Apparel(
    Apparel_id: uuid.UUID,
    body: ApparelConfirmIn,
    user: CurrentUser = Depends(current_user),
    db: AsyncSession = Depends(get_db),
):
    g = await get_Apparel(db, user, Apparel_id)
    if g.status != "ready":
        raise AppError("Apparel_not_ready", "Wait for analysis to finish before confirming", 409)
    data = dict(g.Apparel_json)
    data["confirmed"] = body.model_dump(exclude_none=True)
    g.Apparel_json = data
    g.confirmed = True
    await db.commit()
    return Apparel_out(g)
