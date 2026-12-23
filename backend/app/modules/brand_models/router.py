import uuid
from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import storage
from app.core.errors import AppError
from app.core.security import CurrentUser, current_user
from app.core.uploads import verify_upload
from app.db.models import BrandModel
from app.db.session import get_db

router = APIRouter(prefix="/v1", tags=["brand-models"])


class BrandModelIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    reference_keys: list[str] = Field(default_factory=list, max_length=6)
    attributes: dict = Field(default_factory=dict, description="e.g. {'age_range': '25-30', 'hair': 'short dark'}")
    real_person: bool = Field(default=False, description="Do the reference photos show a real person?")
    consent_confirmed: bool = False


class BrandModelOut(BaseModel):
    id: uuid.UUID
    name: str
    attributes: dict
    reference_urls: list[str]
    version: int
    created_at: datetime


def out(m: BrandModel) -> BrandModelOut:
    return BrandModelOut(
        id=m.id,
        name=m.name,
        attributes=m.attributes,
        version=m.version,
        created_at=m.created_at,
        reference_urls=[storage.presign_get(k) for k in m.reference_keys],
    )


@router.get("/brand-models", response_model=list[BrandModelOut])
async def list_models(user: CurrentUser = Depends(current_user), db: AsyncSession = Depends(get_db)):
    rows = (
        await db.scalars(
            select(BrandModel)
            .where(BrandModel.workspace_id == user.workspace_id)
            .order_by(BrandModel.created_at.desc())
        )
    ).all()
    return [out(m) for m in rows]


@router.post("/brand-models", response_model=BrandModelOut, status_code=201)
async def create_model(
    body: BrandModelIn, user: CurrentUser = Depends(current_user), db: AsyncSession = Depends(get_db)
):
    if body.real_person and body.reference_keys and not body.consent_confirmed:
        raise AppError("consent_required", "Confirm you have the person's written consent to use their likeness", 422)
    for key in body.reference_keys:
        try:
            await verify_upload(db, user.workspace_id, key)
        except AppError as exc:
            if exc.code in ("upload_missing", "forbidden_key", "invalid_upload_intent"):
                raise AppError(
                    "invalid_reference", "Reference image missing or not owned by this workspace", 400
                ) from exc
            raise
    m = BrandModel(
        workspace_id=user.workspace_id,
        name=body.name,
        reference_keys=body.reference_keys,
        attributes=body.attributes,
        consent_confirmed=body.consent_confirmed,
    )
    db.add(m)
    await db.commit()
    return out(m)
