"""API side of top + bottom shoots (app.locked.outfit): the request field, and the checks that run before any
credit hold or provider call. Kept out of router.py so the single-garment path reads exactly as before."""

import uuid

from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.ai.garment_analysis import require_verified
from app.ai.tools import ShootIn
from app.core.errors import AppError, not_found
from app.core.security import CurrentUser
from app.db.models import Apparel
from app.locked import outfit


class OutfitShootIn(ShootIn):
    # optional lower-body garment worn with the top (reference-locked shoots only)
    bottom_apparel_id: uuid.UUID | None = None

    def stored_params(self, **kwargs) -> dict:
        # stored under params[outfit.PARAM] with its verification proof instead (see shoot_params)
        kwargs["exclude"] = {*kwargs.get("exclude", ()), "bottom_apparel_id"}
        return super().stored_params(**kwargs)


def refused(reason: str, message: str | None = None) -> AppError:
    return AppError("incompatible_reference", message or outfit.REASONS[reason], 422, {"reason": reason})


async def load_bottom(db: AsyncSession, user: CurrentUser, bottom_id: uuid.UUID, top: Apparel) -> tuple[Apparel, dict]:
    """The workspace's verified bottom and its verification proof."""
    if bottom_id == top.id:
        raise refused("outfit_bottom_required", "Upload the bottom as its own photo.")
    bottom = await db.get(Apparel, bottom_id)
    if not bottom or bottom.workspace_id != user.workspace_id:
        raise not_found("Bottom")
    proof = await run_in_threadpool(require_verified, bottom, user.user_id)
    return bottom, proof


def decide(top: Apparel, bottom: Apparel, entry: dict | None) -> outfit.PairDecision:
    return outfit.decide_pair(top.category, top.Apparel_json, bottom.category, bottom.Apparel_json, entry,
                              len(top.source_keys), len(bottom.source_keys))  # fmt: skip


async def shoot_params(db: AsyncSession, user: CurrentUser, body: OutfitShootIn, top: Apparel, entry) -> dict:
    """{} for a single-garment shoot; else {outfit.PARAM: {...}} to merge into Shoot.params. Raises on refusal."""
    if body.bottom_apparel_id is None:
        return {}
    if not body.reference_locked:
        raise refused("outfit_locked_only")
    bottom, proof = await load_bottom(db, user, body.bottom_apparel_id, top)
    d = decide(top, bottom, entry)
    if not d.compatible:
        raise AppError("incompatible_reference", d.message, 422, {"reason": d.reason, "rules_version": d.rules_version})
    return {outfit.PARAM: {"bottom_apparel_id": str(bottom.id), "bottom_verification": proof}}
