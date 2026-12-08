import uuid

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import CurrentUser, current_user
from app.db.models import Preset
from app.db.session import get_db

router = APIRouter(prefix="/v1", tags=["presets"])


class PresetOut(BaseModel):
    id: uuid.UUID
    slug: str
    name: str
    kind: str
    credits_per_image: int
    params: dict


@router.get("/presets", response_model=list[PresetOut])
async def list_presets(_: CurrentUser = Depends(current_user), db: AsyncSession = Depends(get_db)):
    rows = (await db.scalars(select(Preset).where(Preset.active.is_(True)).order_by(Preset.name))).all()
    return [
        PresetOut(
            id=p.id,
            slug=p.slug,
            name=p.name,
            kind=p.kind,
            credits_per_image=p.credits_per_image,
            params={k: v for k, v in p.params.items() if k in ("description", "aspect")},
        )
        for p in rows
    ]
