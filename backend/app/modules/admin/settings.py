"""Persistent admin settings. Report learning runtime availability separately from the saved switch."""

import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.errors import AppError, not_found
from app.core.security import CurrentAdmin, permit
from app.db.models import AuditLog, CorrectionOutcome, GlobalWeakness, LearningRun, LearningSettings, Workspace
from app.db.session import get_db
from app.learning import catalogue

router = APIRouter(prefix="/v1/admin/settings", tags=["admin-settings"])
log = logging.getLogger(__name__)


class SelfLearningOut(BaseModel):
    enabled: bool | None
    revision: int | None
    updated_at: datetime | None
    status: Literal["off", "collecting", "active", "unavailable"]
    status_reason: str


class SelfLearningPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: StrictBool
    expected_revision: StrictInt = Field(ge=1)


def snapshot(setting: LearningSettings, active_models: int = 0) -> SelfLearningOut:
    healthy = (setting.worker_revision == setting.revision and setting.worker_heartbeat_at is not None
               and setting.worker_heartbeat_at >= datetime.now(UTC) - timedelta(minutes=3))
    status = "off" if not setting.enabled else "unavailable" if not healthy else "active" if active_models else "collecting"
    reason = {
        "off": "New shoots use standard generation.",
        "unavailable": "Waiting for the learning worker to report in. Standard ranking remains in use.",
        "collecting": (f"Collecting eligible feedback from consenting workspaces. Training needs at least "
                       f"{settings.learning_min_labels} ratings across {settings.learning_min_garments} garments per workspace "
                       "and both positive and negative outcomes. Models must pass validation before use."),
        "active": "Validated preference models improve best-shot recommendations for eligible workspaces.",
    }[status]
    return SelfLearningOut(
        enabled=setting.enabled,
        revision=setting.revision,
        updated_at=setting.updated_at,
        status=status,
        status_reason=reason,
    )


async def read_setting(db: AsyncSession, *, lock: bool = False) -> LearningSettings:
    query = select(LearningSettings).where(LearningSettings.id == 1)
    if lock:
        query = query.with_for_update()
    setting = await db.scalar(query)
    if setting is None:
        raise AppError("learning_unavailable", "The self-learning setting has not been initialized. Apply database migrations.", 503)
    return setting


@router.get("/self-learning", response_model=SelfLearningOut)
async def get_self_learning(
    admin: CurrentAdmin = Depends(permit("learning.view")), db: AsyncSession = Depends(get_db),
):
    try:
        setting = await read_setting(db)
        active = 0
        if setting.enabled:
            active = await db.scalar(select(func.count()).select_from(LearningRun).join(
                Workspace, Workspace.id == LearningRun.workspace_id,
            ).where(LearningRun.status == "active", LearningRun.settings_revision == setting.revision,
                    Workspace.ml_consent.is_(True), Workspace.consent_policy_version == settings.ml_consent_policy_version))
        return snapshot(setting, active)
    except (SQLAlchemyError, AppError):
        await db.rollback()
        log.warning("Self-learning setting could not be read; database migrations may be missing")
        return SelfLearningOut(
            enabled=None, revision=None, updated_at=None, status="unavailable",
            status_reason="The saved setting is unavailable. Check database migrations and try again.",
        )


@router.patch("/self-learning", response_model=SelfLearningOut)
async def patch_self_learning(
    body: SelfLearningPatch, admin: CurrentAdmin = Depends(permit("learning.configure")), db: AsyncSession = Depends(get_db),
):
    try:
        setting = await read_setting(db, lock=True)
        if setting.revision != body.expected_revision:
            raise AppError("stale_revision", "This setting was changed by someone else. Review the saved value and try again.", 409)
        if setting.enabled == body.enabled:
            return snapshot(setting)
        before = {"enabled": setting.enabled, "revision": setting.revision}
        setting.enabled = body.enabled
        setting.revision += 1
        setting.updated_at = datetime.now(UTC)
        db.add(AuditLog(
            actor_id=admin.user_id, action="self_learning_on" if body.enabled else "self_learning_off",
            entity="learning_settings", entity_id="1", before=before,
            after={"enabled": setting.enabled, "revision": setting.revision},
        ))
        result = snapshot(setting)
        await db.commit()
        return result
    except SQLAlchemyError as exc:
        await db.rollback()
        log.warning("Self-learning setting could not be saved")
        raise AppError("learning_unavailable", "Could not save the self-learning setting. Check database migrations and try again.", 503) from exc


# ---------------------------------------------------------------- what customers report, across workspaces
class WeaknessPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: StrictBool


def weakness_out(row: GlobalWeakness) -> dict:
    return {
        "id": str(row.id), "garment_category": row.garment_category, "issue": catalogue.LABEL.get(row.category, row.category),
        "correction": catalogue.correction(row.category, row.problem), "images": row.images,
        "workspaces": row.workspaces, "rated_images": row.rated_images, "enabled": row.enabled,
    }  # fmt: skip


def effectiveness(rows) -> list[dict]:
    """Answers and measurements per kind of correction, only where enough workspaces contributed to stay anonymous."""
    groups: dict[str, dict] = {}
    for row in rows:
        for category in {i["category"] for i in row.issues} & set(catalogue.LABEL):
            g = groups.setdefault(category, {"workspaces": set(), "answers": {}, "measured": {}})
            g["workspaces"].add(row.workspace_id)
            answer = row.answer or "unanswered"
            verdict = (row.checks.get(category) or {}).get("verdict", "unknown")
            g["answers"][answer] = g["answers"].get(answer, 0) + 1
            g["measured"][verdict] = g["measured"].get(verdict, 0) + 1
    return [{"issue": catalogue.LABEL[c], "workspaces": len(g["workspaces"]), "answers": g["answers"],
             "measured": g["measured"]}
            for c, g in sorted(groups.items()) if len(g["workspaces"]) >= settings.global_min_workspaces]  # fmt: skip


@router.get("/self-learning/insights")
async def insights(admin: CurrentAdmin = Depends(permit("learning.view")), db: AsyncSession = Depends(get_db)):
    weaknesses = (await db.scalars(select(GlobalWeakness).order_by(GlobalWeakness.images.desc()))).all()
    since = datetime.now(UTC) - timedelta(days=90)
    outcomes = (await db.scalars(
        select(CorrectionOutcome).join(Workspace, Workspace.id == CorrectionOutcome.workspace_id)
        .where(Workspace.ml_consent.is_(True), CorrectionOutcome.created_at >= since)
        .order_by(CorrectionOutcome.created_at.desc()).limit(5000)
    )).all()  # fmt: skip
    return {
        "weaknesses": [weakness_out(w) for w in weaknesses if w.category in catalogue.CORRECTION],
        "effectiveness": effectiveness(outcomes),
        "minimum": {"workspaces": settings.global_min_workspaces, "images": settings.global_min_images,
                    "share": settings.global_min_share},
    }  # fmt: skip


@router.patch("/self-learning/weaknesses/{weakness_id}")
async def patch_weakness(
    weakness_id: uuid.UUID, body: WeaknessPatch,
    admin: CurrentAdmin = Depends(permit("learning.configure")), db: AsyncSession = Depends(get_db),
):
    """Send this fixed correction with every new image of that garment type (workspaces that use self-learning)."""
    row = await db.get(GlobalWeakness, weakness_id, with_for_update=True)
    if row is None:
        raise not_found("Weakness")
    if row.enabled != body.enabled:
        row.enabled = body.enabled
        db.add(AuditLog(
            actor_id=admin.user_id, action="weakness_on" if body.enabled else "weakness_off",
            entity="global_weaknesses", entity_id=str(row.id), before={"enabled": not body.enabled},
            after={"enabled": body.enabled, "garment": row.garment_category, "category": row.category,
                   "problem": row.problem},
        ))  # fmt: skip
        await db.commit()
    return weakness_out(row)
