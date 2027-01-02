"""The free trial popup: what the web app asks for, and Appearance -> Subscription Popups in the admin panel."""

import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, File, Header, Query, UploadFile
from fastapi.responses import Response
from PIL import Image
from pydantic import BaseModel, ConfigDict, EmailStr, Field
from sqlalchemy import func, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.ai import style_library
from app.ai.tools import registry
from app.core import storage
from app.core.errors import AppError, not_found
from app.core.redis import rate_limit
from app.core.security import CurrentAdmin, CurrentUser, current_user, permit
from app.db.models import AuditLog, Member, ModelIdentity, PopupEvent, Preset, SubscriptionSettings, User, Workspace
from app.db.session import get_db
from app.modules.admin.pictures import BUILT_IN, prepare
from app.modules.admin.router import validated_image
from app.modules.subscriptions import service
from app.modules.subscriptions.config import Config, Device, default_config

router = APIRouter(prefix="/v1/subscription/popup", tags=["subscription"])
admin = APIRouter(prefix="/v1/admin/appearance/subscription-popups", tags=["admin-appearance"])
log = logging.getLogger(__name__)
HIDDEN = {"show": False}


def _session(authorization: str = Header()) -> str:
    return service.session_id(authorization.split(" ", 1)[-1])


# ---------------------------------------------------------------- customers
@router.get("")
async def get_popup(shoot: uuid.UUID | None = None, user: CurrentUser = Depends(current_user), session: str = Depends(_session),
                    db: AsyncSession = Depends(get_db)):
    """What to show this login, if anything; with `shoot`, the reminder for images that are now ready. Reading it counts nothing; POST /events with "impression" does."""
    try:
        popup = await service.popup_for(db, user, session, shoot)
    except SQLAlchemyError:  # before migration 0036: the dashboard must work without a popup
        await db.rollback()
        log.warning("the subscription popup could not be read")
        return HIDDEN
    if popup is None:
        return HIDDEN
    config = popup.config
    return {"show": True, "state": popup.state, "content": popup.content, "images": config.images, "plan": config.plan,
            "display": config.display.model_dump(include={"dismissible", "overlay", "blur", "animation"}),
            "numbers": popup.numbers, "included": service.included(config, popup.group != "existing")}


class EventIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["impression", "pro", "trial", "dismiss"]
    device: Device
    shoot: uuid.UUID | None = None


@router.post("/events")
async def record(body: EventIn, user: CurrentUser = Depends(current_user), session: str = Depends(_session),
                 db: AsyncSession = Depends(get_db)):
    """`recorded: false` for an impression means: do not open the popup."""
    await rate_limit(f"popup:{user.user_id}", 30)
    try:
        if body.kind == "impression":
            return {"recorded": await service.claim(db, user, session, body.device, body.shoot)}
        key = service.moment(session, body.shoot)
        shown = await db.scalar(select(PopupEvent).where(
            PopupEvent.user_id == user.user_id, PopupEvent.session == key, PopupEvent.kind == "impression",
        ).order_by(PopupEvent.created_at.desc()).limit(1))
        if shown is None:  # an answer to a popup that was never shown is not counted
            return {"recorded": False}
        db.add(PopupEvent(user_id=user.user_id, workspace_id=user.workspace_id, kind=body.kind, state=shown.state,
                          device=shown.device, session=key))
        await db.commit()
        return {"recorded": True}
    except SQLAlchemyError:
        await db.rollback()
        log.warning("a popup event could not be stored")
        return {"recorded": False}


def _key(image_id) -> str:
    return f"site/popups/{image_id}.webp"


def _uploads(*configs: dict | None) -> set[str]:
    return {p["image"] for c in configs if c for p in c["images"].values() if p and p["image"] not in BUILT_IN}


@router.get("/image/{image_id}")
async def published_image(image_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    """Public, because an <img> sends no session; drafts are not served here."""
    config = await service.published_config(db)
    if str(image_id) not in _uploads(config.model_dump(mode="json")):
        raise not_found("Image")
    return Response(await run_in_threadpool(storage.get_bytes, _key(image_id)), media_type="image/webp",
                    headers={"Cache-Control": "public, max-age=31536000, immutable"})


# ---------------------------------------------------------------- administrators: content, images, trial, display
class SaveIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    config: Config
    expected_revision: int = Field(ge=1)


async def _row(db: AsyncSession, expected_revision: int | None = None) -> SubscriptionSettings:
    query = select(SubscriptionSettings).where(SubscriptionSettings.id == 1)
    missing = AppError("popups_unavailable", "Apply the latest database migration to manage subscription popups.", 503)
    try:
        row = await db.scalar(query if expected_revision is None else query.with_for_update())
    except SQLAlchemyError as exc:
        await db.rollback()
        raise missing from exc
    if row is None:
        raise missing
    if expected_revision is not None and row.revision != expected_revision:
        raise AppError("stale_revision", "Someone else changed these settings. Reload to see their version.", 409)
    return row


def _state(row: SubscriptionSettings) -> dict:
    defaults = default_config().model_dump(mode="json")

    def current(stored: dict | None) -> dict | None:  # settings saved before an option existed get its default
        return Config.model_validate(stored).model_dump(mode="json") if stored else None

    return {"revision": row.revision, "published": current(row.published) or defaults, "draft": current(row.draft), "defaults": defaults,
            "updated_at": row.updated_at, "published_at": row.published_at}


async def _save(db: AsyncSession, row: SubscriptionSettings, before: set[str]) -> dict:
    row.revision += 1
    row.updated_at = datetime.now(UTC)
    state, unused = _state(row), before - _uploads(row.published, row.draft)
    await db.commit()
    for image_id in unused:
        try:
            await run_in_threadpool(storage.delete_key, _key(image_id))
        except Exception:  # an orphaned file is harmless
            log.warning("unused popup image was not deleted: %s", image_id)
    return state


def _checked(row: SubscriptionSettings, body: SaveIn) -> dict:
    config = body.config.model_dump(mode="json")
    if _uploads(config) - _uploads(row.published, row.draft):
        raise AppError("unknown_image", "Upload the image again", 422)
    return config


@admin.get("")
async def get_settings(_: CurrentAdmin = Depends(permit("popups.view")), db: AsyncSession = Depends(get_db)):
    """The settings, plus what the trial limits can choose from."""
    state = _state(await _row(db))
    presets = (await db.scalars(select(Preset).where(Preset.active.is_(True)).order_by(Preset.name))).all()
    models = (await db.scalars(select(ModelIdentity).where(ModelIdentity.archived_at.is_(None))
                               .order_by(ModelIdentity.name))).all()
    return {**state, "choices": {
        "tools": [{"id": t.name, "name": t.label} for t in registry.values()
                  if t.name not in ("ai_model_tryon", "colour_changer")],  # the photoshoot itself; a retired tool
        "styles": [{"id": e["id"], "name": e["id"].replace("_", " ").capitalize()} for e in style_library.load_library()],
        "models": [{"id": str(m.id), "name": m.name} for m in models],
        "presets": [{"id": str(p.id), "name": p.name, "credits_per_image": p.credits_per_image} for p in presets],
    }}


@admin.put("/draft")
async def save_draft(body: SaveIn, _: CurrentAdmin = Depends(permit("popups.edit")), db: AsyncSession = Depends(get_db)):
    row = await _row(db, body.expected_revision)
    config, before = _checked(row, body), _uploads(row.published, row.draft)
    row.draft = config
    return await _save(db, row, before)


@admin.delete("/draft")
async def discard_draft(expected_revision: int = Query(ge=1), _: CurrentAdmin = Depends(permit("popups.edit")),
                        db: AsyncSession = Depends(get_db)):
    row = await _row(db, expected_revision)
    before = _uploads(row.published, row.draft)
    row.draft = None
    return await _save(db, row, before)


@admin.post("/publish")
async def publish(body: SaveIn, user: CurrentAdmin = Depends(permit("popups.publish")), db: AsyncSession = Depends(get_db)):
    """Trials that already started keep their dates and credits: they live in workspace_trials, not here."""
    row = await _row(db, body.expected_revision)
    config, before = _checked(row, body), _uploads(row.published, row.draft)
    previous = row.published
    row.published, row.draft, row.published_at = config, None, datetime.now(UTC)
    db.add(AuditLog(actor_id=user.user_id, action="subscription_popups_published", entity="subscription_settings",
                    entity_id="1", before=previous, after=config))
    return await _save(db, row, before)


@admin.post("/image", status_code=201)
async def upload_image(device: Device = Query(), expected_revision: int = Query(ge=1), file: UploadFile = File(...),
                       _: CurrentAdmin = Depends(permit("popups.edit")), db: AsyncSession = Depends(get_db)):
    """Store a picture and use it in the draft for one screen size."""
    data = await validated_image(file)
    try:
        data = await run_in_threadpool(prepare, data)
    except (OSError, ValueError, Image.DecompressionBombError) as exc:
        raise AppError("invalid_file", "Please upload a valid image", 400) from exc
    image_id = str(uuid.uuid4())
    await run_in_threadpool(storage.put_bytes, _key(image_id), data, "image/webp")
    try:
        row = await _row(db, expected_revision)
        before = _uploads(row.published, row.draft)
        config = row.draft or row.published or default_config().model_dump(mode="json")
        picture = {"image": image_id, "focus_x": 50.0, "focus_y": 50.0, "zoom": 1.0}
        row.draft = {**config, "images": {**config["images"], device: picture}}
        return await _save(db, row, before)
    except Exception:
        await db.rollback()
        await run_in_threadpool(storage.delete_key, _key(image_id))
        raise


@admin.get("/image/{image_id}")
async def draft_image(image_id: uuid.UUID, _: CurrentAdmin = Depends(permit("popups.view")), db: AsyncSession = Depends(get_db)):
    row = await _row(db)
    if str(image_id) not in _uploads(row.published, row.draft):
        raise not_found("Image")
    return Response(await run_in_threadpool(storage.get_bytes, _key(image_id)), media_type="image/webp",
                    headers={"Cache-Control": "private, no-store"})


# ---------------------------------------------------------------- administrators: credit prices and plans
class PriceIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    credits_per_image: int = Field(ge=1, le=50)


@admin.patch("/presets/{preset_id}")
async def set_price(preset_id: uuid.UUID, body: PriceIn, user: CurrentAdmin = Depends(permit("subscriptions.manage")),
                    db: AsyncSession = Depends(get_db)):
    """What new shoots cost, for everyone. Shoots already made keep the price they were created with."""
    preset = await db.get(Preset, preset_id, with_for_update=True)
    if preset is None:
        raise not_found("Preset")
    db.add(AuditLog(actor_id=user.user_id, action="preset_price", entity="preset", entity_id=str(preset.id),
                    before={"credits_per_image": preset.credits_per_image}, after=body.model_dump()))
    preset.credits_per_image = body.credits_per_image
    await db.commit()
    return {"id": str(preset_id), "credits_per_image": body.credits_per_image}


class PlanIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: EmailStr
    plan: Literal["free", "pro"]


@admin.post("/plan")
async def set_plan(body: PlanIn, user: CurrentAdmin = Depends(permit("subscriptions.manage")), db: AsyncSession = Depends(get_db)):
    """Give or end a paid plan by hand, for the workspace the person owns (there is no checkout yet)."""
    workspace = await db.scalar(
        select(Workspace).join(Member, Member.workspace_id == Workspace.id).join(User, User.id == Member.user_id)
        .where(User.email == body.email.lower(), Member.role == "owner", Workspace.plan != service.INTERNAL)
        .order_by(Member.created_at).limit(1).with_for_update(of=Workspace))  # the workspace login opens
    if workspace is None:
        raise AppError("not_found", "No account with this email owns a workspace", 404)
    before = workspace.plan
    await service.set_plan(db, workspace, body.plan)
    db.add(AuditLog(actor_id=user.user_id, workspace_id=workspace.id, action="plan_changed", entity="workspace",
                    entity_id=str(workspace.id), before={"plan": before}, after={"plan": body.plan}))
    await db.commit()
    return {"email": body.email, "workspace": workspace.name, "plan": body.plan}


# ---------------------------------------------------------------- administrators: results
# Free balances that fell to zero. Entries of one transaction share a timestamp and count as one step.
_EXHAUSTED = text("""
WITH steps AS (
  SELECT workspace_id, created_at, sum(amount) AS change FROM credit_ledger GROUP BY 1, 2
), running AS (
  SELECT workspace_id, created_at, change, sum(change) OVER (PARTITION BY workspace_id ORDER BY created_at) AS balance
  FROM steps
)
SELECT count(DISTINCT r.workspace_id) FROM running r JOIN workspaces w ON w.id = r.workspace_id
WHERE r.balance <= 0 AND r.change < 0 AND r.created_at >= :since AND w.plan <> 'system'
""")


@admin.get("/analytics")
async def analytics(days: int = Query(default=30, ge=1, le=365), _: CurrentAdmin = Depends(permit("popups.view")),
                    db: AsyncSession = Depends(get_db)):
    await _row(db)
    since = datetime.now(UTC) - timedelta(days=days)
    rows = (await db.execute(
        select(PopupEvent.kind, PopupEvent.device, PopupEvent.state, func.count()).where(PopupEvent.created_at >= since)
        .group_by(PopupEvent.kind, PopupEvent.device, PopupEvent.state))).all()

    def total(kind: str, **match) -> int:
        return sum(n for k, device, state, n in rows
                   if k == kind and match.get("device", device) == device and match.get("state", state) == state)

    def split(**match) -> dict:
        return {kind: total(kind, **match) for kind in ("impression", "pro", "trial", "dismiss")}

    shown = select(PopupEvent.workspace_id).where(PopupEvent.kind == "impression", PopupEvent.created_at >= since)
    reached = await db.scalar(select(func.count(PopupEvent.user_id.distinct())).where(
        PopupEvent.kind == "impression", PopupEvent.created_at >= since))
    accounts = await db.scalar(select(func.count(PopupEvent.workspace_id.distinct())).where(
        PopupEvent.kind == "impression", PopupEvent.created_at >= since))
    converted = await db.scalar(select(func.count(PopupEvent.workspace_id.distinct())).where(
        PopupEvent.kind == "converted", PopupEvent.created_at >= since, PopupEvent.workspace_id.in_(shown)))
    expired = await db.scalar(text("SELECT count(*) FROM workspace_trials t JOIN workspaces w ON w.id = t.workspace_id "
                                   "WHERE t.ends_at >= :since AND t.ends_at <= now() AND w.plan = 'free'"),
                              {"since": since})
    return {"days": days, **split(), "users": reached, "conversions": converted,
            "conversion_rate": round(converted / accounts, 4) if accounts else None,
            "credits_exhausted": await db.scalar(_EXHAUSTED, {"since": since}), "trials_expired": expired,
            "devices": {d: split(device=d) for d in ("desktop", "tablet", "mobile")},
            "states": {s: split(state=s) for s in ("new", "trial", "exhausted", "expired", "reminder")}}
