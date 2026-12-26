import uuid
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import storage
from app.core.config import settings
from app.core.errors import AppError, not_found
from app.core.security import CurrentUser, current_user
from app.db.models import Apparel
from app.db.session import get_db
from app.quality import structure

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
async def sign_uploads(body: SignIn, user: CurrentUser = Depends(current_user)):
    out = []
    for f in body.files:
        if f.content_type not in storage.ALLOWED_TYPES:
            raise AppError("unsupported_type", f"Unsupported file type {f.content_type}", 415)
        if f.size > settings.max_upload_bytes:
            raise AppError("file_too_large", "File exceeds the upload limit", 413, {"max": settings.max_upload_bytes})
        key = storage.upload_key(user.workspace_id, f.content_type)
        out.append(SignedUpload(key=key, url=storage.presign_put(key, f.content_type), content_type=f.content_type))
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
    # Construction the photo may not show (app.quality.structure); what the brand picks wins over what we read
    sleeve_length: Literal[structure.SLEEVE_LENGTHS] | None = None
    leg_length: Literal[structure.LEG_LENGTHS] | None = None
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
    prefix = f"ws/{user.workspace_id}/uploads/"
    for key in body.source_keys:
        if not key.startswith(prefix):
            raise AppError("forbidden_key", "Upload key does not belong to this workspace", 403)
        meta = storage.head(key)
        if meta is None:
            raise AppError("upload_missing", f"Upload {key} not found; upload the file first", 400)
        if meta["ContentLength"] > settings.max_upload_bytes:  # presigned PUT cannot enforce size, so check here
            raise AppError("file_too_large", "File exceeds the upload limit", 413)
    g = Apparel(
        workspace_id=user.workspace_id,
        name=body.name,
        category=body.category,
        source_keys=body.source_keys,
        status="analysing",
    )
    db.add(g)
    await db.commit()
    from app.workers.tasks import analyse_Apparel

    analyse_Apparel.delay(str(g.id))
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
    """Re-run the input checks on a rejected Apparel (e.g. after thresholds changed) without re-uploading."""
    g = await get_Apparel(db, user, Apparel_id)
    if g.status != "rejected":
        raise AppError("Apparel_not_rejected", "Only rejected Apparels can be checked again", 409)
    g.status = "analysing"
    await db.commit()
    from app.workers.tasks import analyse_Apparel

    analyse_Apparel.delay(str(g.id))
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
