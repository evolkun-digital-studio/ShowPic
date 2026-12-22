"""Scenario shoot API: what the tagged model library offers, and starting a shoot from it.

Everything the UI shows (genders, scenarios, refine chips) comes from here, so it always matches the library."""

import uuid
from typing import Literal

from fastapi import APIRouter, Depends, Header, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import storage
from app.core.errors import AppError, not_found
from app.core.security import CurrentUser, current_user
from app.db.models import ModelReference, Scenario
from app.db.session import get_db
from app.modules.shoots.router import JobIn, ShootOut, start_job

from .library import RANDOM, SCENARIO_BY_SLUG, human
from .service import references_query

router = APIRouter(prefix="/v1", tags=["scenarios"])
GenderQ = Literal["male", "female"]


async def _refs(db: AsyncSession, gender: str, slug: str) -> list[ModelReference]:
    return list((await db.scalars(references_query(gender, slug))).all())


def _cover(refs: list[ModelReference]) -> str | None:
    return storage.presign_get(max(refs, key=lambda r: r.quality_score).storage_key) if refs else None


@router.get("/models/genders")
async def genders(_: CurrentUser = Depends(current_user), db: AsyncSession = Depends(get_db)):
    """Genders present in the library, each with its best-quality photo as cover."""
    out = []
    for g in await db.scalars(select(ModelReference.gender).distinct().order_by(ModelReference.gender)):
        refs = await _refs(db, g, RANDOM)
        out.append({"gender": g, "label": human(g), "cover_url": _cover(refs), "count": len(refs)})
    return out


@router.get("/scenarios")
async def scenarios(
    gender: GenderQ = Query(...), _: CurrentUser = Depends(current_user), db: AsyncSession = Depends(get_db)
):
    """Only scenarios with at least one reference of this gender."""
    out = []
    for s in await db.scalars(select(Scenario).order_by(Scenario.position)):
        refs = await _refs(db, gender, s.slug)
        if refs:
            out.append(
                {
                    "slug": s.slug,
                    "title": s.title,
                    "description": s.description,
                    "cover_url": _cover(refs),
                    "count": len(refs),
                    "surprise": s.slug == RANDOM,
                }
            )
    return out


@router.get("/scenarios/{slug}/options")
async def scenario_options(
    slug: str,
    gender: GenderQ = Query(...),
    _: CurrentUser = Depends(current_user),
    db: AsyncSession = Depends(get_db),
):
    """The time_of_day, camera_angle and framing values that really exist for this gender + scenario."""
    refs = await _refs(db, gender, slug)
    if not refs:
        raise not_found("Scenario")
    order = {
        k: i
        for i, k in enumerate(
            (
                "day",
                "golden_hour_sunset",
                "night",
                "studio_light",
                "front",
                "three_quarter",
                "side",
                "back",
                "low_angle",
                "high_angle",
                "full_body",
                "three_quarter_body",
                "half_body",
                "close_up",
            )
        )
    }

    def values(field: str):
        counts: dict[str, int] = {}
        for r in refs:
            counts[getattr(r, field)] = counts.get(getattr(r, field), 0) + 1
        return [
            {"value": v, "label": human(v), "count": n}
            for v, n in sorted(counts.items(), key=lambda kv: order.get(kv[0], 99))
        ]

    return {
        "count": len(refs),
        "time_of_day": values("time_of_day"),
        "camera_angle": values("camera_angle"),
        "framing": values("framing"),
    }


class PhotoshootIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    article_image_id: uuid.UUID  # a ready garment (Apparel) id
    article_type: str | None = Field(None, min_length=2, max_length=60)
    gender: GenderQ
    scenario_slug: str = Field(min_length=1, max_length=50)
    time_of_day: str | None = None
    camera_angle: str | None = None
    framing: str | None = None
    num_images: int = Field(1, ge=1)


@router.post("/generate/photoshoot", response_model=ShootOut, status_code=201)
async def generate_photoshoot(
    body: PhotoshootIn,
    key: str = Header(..., alias="Idempotency-Key", min_length=8, max_length=200),
    user: CurrentUser = Depends(current_user),
    db: AsyncSession = Depends(get_db),
):
    """Start a scenario shoot. Credits are held now and settled by keep / finalize like every other shoot.
    The worker picks the reference per image; each output's `scenario_reference` shows which one was used."""
    if body.scenario_slug not in SCENARIO_BY_SLUG:
        raise not_found("Scenario")
    if not await db.scalar(
        select(func.count()).select_from(references_query(body.gender, body.scenario_slug).subquery())
    ):
        raise AppError("scenario_unavailable", "This scenario has no photos for the chosen model yet", 422)
    params = body.model_dump(
        include={"gender", "scenario_slug", "time_of_day", "camera_angle", "framing", "article_type"}
    )
    job = JobIn(garment_id=body.article_image_id, params=params, num_images=body.num_images)
    return await start_job("scenario_shoot", job, key, user, db)
