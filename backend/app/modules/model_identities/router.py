"""Model identities over HTTP (Shoot Option 2), in two tiers.

Customers see the name and thumbnail of approved, active, authorised models and nothing else. Site admins manage them.
Sheets, crops and identity images are only ever served by the admin endpoints below. Every permission is checked here.
"""

import asyncio
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.ai import style_library
from app.ai.garment_analysis import require_verified
from app.core import storage
from app.core.errors import AppError, not_found
from app.core.security import CurrentAdmin, CurrentUser, current_user, permit
from app.db.models import Apparel, ModelIdentity, ModelIdentityAsset
from app.db.session import get_db, sync_session
from app.identity import faces, scene, sheet, store
from app.modules.admin.router import validated_image

router = APIRouter(prefix="/v1/model-identities", tags=["model-identities"])
admin_router = APIRouter(prefix="/v1/admin/model-identities", tags=["model-identities"])

# Face measuring and full-size crops: two at a time, apart from the threads every other request uses
_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="model-identity")
Collection = Literal["male", "female"]


async def _work(fn, *args):
    return await asyncio.get_running_loop().run_in_executor(_pool, fn, *args)


def _private(data: bytes, mime: str) -> Response:
    return Response(data, media_type=mime, headers={"Cache-Control": "private, no-store",
                                                    "X-Robots-Tag": "noindex, noimageindex"})  # fmt: skip


# ---------------------------------------------------------------- customers
class ModelName(BaseModel):
    id: uuid.UUID
    name: str
    collection: str
    thumbnail_url: str


@router.get("", response_model=list[ModelName])
async def list_models(collection: Collection | None = Query(default=None), user: CurrentUser = Depends(current_user),
                      db: AsyncSession = Depends(get_db)):  # fmt: skip
    rows = await db.run_sync(lambda s: store.available(s, collection))
    return [ModelName(id=m.id, name=m.name, collection=m.collection,
                      thumbnail_url=f"/v1/model-identities/{m.id}/thumbnail?v={m.asset_version}") for m in rows]  # fmt: skip


@router.get("/{model_id}/thumbnail")
async def thumbnail(model_id: uuid.UUID, user: CurrentUser = Depends(current_user), db: AsyncSession = Depends(get_db)):
    def find(s):
        model = store.available_one(s, model_id)
        return store.thumbnail(s, model) if model else None

    asset = await db.run_sync(find)
    if asset is None:
        raise not_found("Model")
    key = asset.storage_key
    await db.commit()  # no connection is held while the file is read
    return _private(await run_in_threadpool(storage.get_bytes, key), "image/webp")


class ReferenceOption(BaseModel):
    style_id: str
    name: str
    compatible: bool
    reason: str | None = None
    message: str | None = None
    filters: list[str]


@router.get("/{model_id}/references", response_model=list[ReferenceOption])
async def references(model_id: uuid.UUID, apparel_id: uuid.UUID = Query(...), user: CurrentUser = Depends(current_user),
                     db: AsyncSession = Depends(get_db)):  # fmt: skip
    """Which library photographs this model and garment can be combined in, with the picker's filters."""
    from app.modules.style_library.router import display_name

    model = await db.run_sync(lambda s: store.available_one(s, model_id))
    if model is None:
        raise not_found("Model")
    apparel = await db.get(Apparel, apparel_id)
    if not apparel or apparel.workspace_id != user.workspace_id:
        raise not_found("Apparel")
    await run_in_threadpool(require_verified, apparel, user.user_id)
    collection, category, meta, count = model.collection, apparel.category, apparel.Apparel_json, len(apparel.source_keys)
    await db.commit()

    def build() -> list[ReferenceOption]:
        out = []
        for entry in style_library.load_library():
            v = scene.compatible(collection, category, meta, entry, count)
            out.append(ReferenceOption(style_id=entry["id"], name=display_name(entry), compatible=v.compatible,
                                       reason=v.reason, message=v.message, filters=scene.filters(entry)))  # fmt: skip
        return out

    return await _work(build)


# ---------------------------------------------------------------- administrators
class AssetOut(BaseModel):
    id: uuid.UUID
    asset_type: str
    role: str
    source_asset_id: uuid.UUID | None
    box: dict | None
    confidence: float | None
    flags: list[str]
    quality: dict
    portrait_problems: list[str] | None = None  # why it cannot be the main portrait; empty = it can
    is_primary: bool
    is_thumbnail: bool
    review_decision: str
    validation_status: str
    width: int
    height: int
    image_url: str


class AdminModel(BaseModel):
    id: uuid.UUID
    name: str
    collection: str
    state: str  # processing | ready | needs_review | failed | inactive | archived
    is_active: bool
    shown_to_customers: bool
    authorization_status: str
    authorization_note: str | None
    asset_version: int
    draft_version: int | None
    draft_status: str | None
    draft_error: str | None
    sort_order: int
    archived: bool
    thumbnail_url: str | None
    created_at: datetime
    updated_at: datetime


class AdminModelDetail(AdminModel):
    assets: list[AssetOut]  # of the draft when there is one, else of the approved version
    problems: list[str]  # what still prevents approval (store.approval_problems)
    comparison_available: bool  # False: the views were not compared, the reviewer has to
    roles: list[str] = list(sheet.ROLES)


def _url(model_id, asset_id) -> str:
    return f"/v1/admin/model-identities/{model_id}/assets/{asset_id}/image"


def _state(m: ModelIdentity) -> str:
    if m.archived_at is not None:
        return "archived"
    if m.status == "ready" and not m.is_active:
        return "inactive"
    return m.status


def _summary(m: ModelIdentity, thumb: ModelIdentityAsset | None) -> dict:
    return dict(
        id=m.id, name=m.name, collection=m.collection, state=_state(m), is_active=m.is_active,
        shown_to_customers=bool(m.is_active and m.status == "ready" and m.asset_version > 0 and m.archived_at is None
                                and m.authorization_status == "authorized"),
        authorization_status=m.authorization_status, authorization_note=m.authorization_note,
        asset_version=m.asset_version, draft_version=m.draft_version, draft_status=m.draft_status,
        draft_error=m.draft_error, sort_order=m.sort_order, archived=m.archived_at is not None,
        thumbnail_url=_url(m.id, thumb.id) if thumb else None, created_at=m.created_at, updated_at=m.updated_at,
    )  # fmt: skip


def _detail(s, model_id: uuid.UUID) -> AdminModelDetail:
    m = store.get(s, model_id)
    rows = store.assets(s, m.id, m.draft_version or m.asset_version)
    out = []
    for a in rows:
        if a.review_decision == "removed" or a.asset_type not in ("original", "crop"):
            continue
        out.append(AssetOut(
            id=a.id, asset_type=a.asset_type, role=a.viewing_angle, source_asset_id=a.source_asset_id, box=a.crop_box,
            confidence=float(a.confidence) if a.confidence is not None else None, flags=a.flags, quality=a.quality,
            portrait_problems=faces.portrait_problems(a.quality) if a.viewing_angle in sheet.FACE_ROLES else None,
            is_primary=a.is_primary, is_thumbnail=a.is_thumbnail, review_decision=a.review_decision,
            validation_status=a.validation_status, width=a.width, height=a.height, image_url=_url(m.id, a.id),
        ))  # fmt: skip
    return AdminModelDetail(
        **_summary(m, store.thumbnail(s, m)), assets=out,
        problems=store.approval_problems(m, rows) if m.draft_version else [],
        comparison_available=faces.comparison_available(),
    )  # fmt: skip


async def _change(db: AsyncSession, fn):
    """fn(sync session) in its own transaction, away from the event loop (crops take a moment)."""
    await db.commit()  # the auth check's connection

    def run():
        with sync_session() as s:
            return fn(s)

    return await _work(run)


async def _read(db: AsyncSession, model_id: uuid.UUID) -> AdminModelDetail:
    return await db.run_sync(lambda s: _detail(s, model_id))


@admin_router.get("", response_model=list[AdminModel])
async def admin_list(user: CurrentAdmin = Depends(permit("models.view")), db: AsyncSession = Depends(get_db)):
    def rows(s):
        models = s.scalars(select(ModelIdentity).order_by(ModelIdentity.sort_order, ModelIdentity.created_at)).all()
        thumbs = {a.model_id: a for m in models if (a := store.thumbnail(s, m))}
        return [AdminModel(**_summary(m, thumbs.get(m.id))) for m in models]

    return await db.run_sync(rows)


class ModelIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=100)
    collection: Collection


@admin_router.post("", response_model=AdminModelDetail, status_code=201)
async def create_model(body: ModelIn, user: CurrentAdmin = Depends(permit("models.create")), db: AsyncSession = Depends(get_db)):
    last = await db.scalar(select(func.max(ModelIdentity.sort_order)))
    model = ModelIdentity(name=body.name, collection=body.collection, sort_order=(last or 0) + 1)
    db.add(model)
    await db.commit()
    return await _read(db, model.id)


class OrderIn(BaseModel):
    ids: list[uuid.UUID] = Field(max_length=2000)


@admin_router.put("/order")
async def set_order(body: OrderIn, user: CurrentAdmin = Depends(permit("models.edit")), db: AsyncSession = Depends(get_db)):
    await db.run_sync(lambda s: store.reorder(s, body.ids))
    await db.commit()
    return {"ok": True}


@admin_router.get("/{model_id}", response_model=AdminModelDetail)
async def read_model(model_id: uuid.UUID, user: CurrentAdmin = Depends(permit("models.view")), db: AsyncSession = Depends(get_db)):
    return await _read(db, model_id)


class ModelPatch(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str | None = Field(default=None, min_length=1, max_length=100)
    collection: Collection | None = None
    is_active: bool | None = None
    archived: bool | None = None
    authorization_status: Literal["pending", "authorized", "revoked"] | None = None
    authorization_note: str | None = Field(default=None, max_length=500)


@admin_router.patch("/{model_id}", response_model=AdminModelDetail)
async def edit_model(model_id: uuid.UUID, body: ModelPatch, user: CurrentAdmin = Depends(permit("models.edit")),
                     db: AsyncSession = Depends(get_db)):  # fmt: skip
    def change(s):
        m = store.get(s, model_id, lock=True)
        for key in ("name", "collection", "authorization_note"):
            if key in body.model_fields_set and (value := getattr(body, key)) is not None:
                setattr(m, key, value)
        if body.authorization_status and body.authorization_status != m.authorization_status:
            m.authorization_status = body.authorization_status
            m.authorized_at = datetime.now(UTC) if body.authorization_status == "authorized" else None
        if body.is_active is not None:
            if body.is_active and m.status != "ready":
                raise AppError("not_ready", "Approve the photos before showing this model to customers", 409)
            m.is_active = body.is_active
        if body.archived is not None:
            m.archived_at = (m.archived_at or datetime.now(UTC)) if body.archived else None
            if body.archived:
                m.is_active = False

    await db.run_sync(change)
    await db.commit()
    return await _read(db, model_id)


@admin_router.post("/{model_id}/uploads", response_model=AdminModelDetail, status_code=202)
async def upload(model_id: uuid.UUID, file: UploadFile = File(...), role: str = Form(...),
                 user: CurrentAdmin = Depends(permit("models.edit")), db: AsyncSession = Depends(get_db)):  # fmt: skip
    """role "sheet": one sheet of one person; otherwise the view this photo shows. The views are cut out by a worker."""
    data = await validated_image(file)

    key, dropped = await _change(db, lambda s: store.add_upload(s, model_id, data, file.content_type, role))
    await _work(store.delete_files, dropped)
    if key:
        from app.workers import outbox

        await run_in_threadpool(outbox.nudge, key)
    return await _read(db, model_id)


@admin_router.post("/{model_id}/reprocess", response_model=AdminModelDetail, status_code=202)
async def reprocess(model_id: uuid.UUID, user: CurrentAdmin = Depends(permit("models.edit")), db: AsyncSession = Depends(get_db)):
    key = await _change(db, lambda s: store.reprocess(s, model_id))
    from app.workers import outbox

    await run_in_threadpool(outbox.nudge, key)
    return await _read(db, model_id)


@admin_router.post("/{model_id}/draft", response_model=AdminModelDetail)
async def start_draft(model_id: uuid.UUID, user: CurrentAdmin = Depends(permit("models.edit")), db: AsyncSession = Depends(get_db)):
    """Edit the photos of an approved model: works on a copy, the approved version stays in use."""
    await _change(db, lambda s: store.ensure_draft(s, store.get(s, model_id, lock=True)))
    return await _read(db, model_id)


@admin_router.delete("/{model_id}/draft", response_model=AdminModelDetail)
async def discard_draft(model_id: uuid.UUID, user: CurrentAdmin = Depends(permit("models.edit")), db: AsyncSession = Depends(get_db)):
    keys = await _change(db, lambda s: store.discard_draft(s, model_id))
    await _work(store.delete_files, keys)
    return await _read(db, model_id)


class Box(BaseModel):
    x: float = Field(ge=0, le=1)
    y: float = Field(ge=0, le=1)
    w: float = Field(gt=0, le=1)
    h: float = Field(gt=0, le=1)


class RegionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: uuid.UUID | None = None
    source_asset_id: uuid.UUID
    role: str
    box: Box
    rotation: Literal[0, 90, 180, 270] = 0
    is_primary: bool = False
    is_thumbnail: bool = False
    reviewed: bool = False  # a flagged view the reviewer looked at and keeps


class RegionsIn(BaseModel):
    draft_version: int
    regions: list[RegionIn] = Field(max_length=60)


@admin_router.put("/{model_id}/regions", response_model=AdminModelDetail)
async def save_regions(model_id: uuid.UUID, body: RegionsIn, user: CurrentAdmin = Depends(permit("models.edit")),
                       db: AsyncSession = Depends(get_db)):  # fmt: skip
    def run(s):
        if store.get(s, model_id, lock=True).draft_version != body.draft_version:
            raise AppError("draft_changed", "The photos changed since you opened them. Reload and try again.", 409)
        store.save_regions(s, model_id, [r.model_dump() for r in body.regions])

    await _change(db, run)
    return await _read(db, model_id)


class ApproveIn(BaseModel):
    draft_version: int
    same_person_confirmed: bool = False
    activate: bool = True


@admin_router.post("/{model_id}/approve", response_model=AdminModelDetail)
async def approve(model_id: uuid.UUID, body: ApproveIn, user: CurrentAdmin = Depends(permit("models.approve")),
                  db: AsyncSession = Depends(get_db)):  # fmt: skip
    if not body.same_person_confirmed:
        raise AppError("confirm_same_person", "Confirm that every view shows the same person", 422)
    await _change(db, lambda s: store.approve(s, model_id, body.draft_version, activate=body.activate) and None)
    return await _read(db, model_id)


@admin_router.delete("/{model_id}/photos", response_model=AdminModelDetail)
async def purge_photos(model_id: uuid.UUID, user: CurrentAdmin = Depends(permit("models.delete")), db: AsyncSession = Depends(get_db)):
    """Withdrawn authorisation: every photo is deleted for good. Only for an archived model."""
    keys = await _change(db, lambda s: store.purge(s, model_id))
    await _work(store.delete_files, keys)
    return await _read(db, model_id)


@admin_router.get("/{model_id}/assets/{asset_id}/image")
async def asset_image(model_id: uuid.UUID, asset_id: uuid.UUID, user: CurrentAdmin = Depends(permit("models.view")),
                      db: AsyncSession = Depends(get_db)):  # fmt: skip
    asset = await db.get(ModelIdentityAsset, asset_id)
    if asset is None or asset.model_id != model_id:
        raise not_found("Photo")
    key = asset.storage_key
    await db.commit()
    mime = {"webp": "image/webp", "jpg": "image/jpeg"}.get(key.rsplit(".", 1)[-1], "image/png")
    return _private(await run_in_threadpool(storage.get_bytes, key), mime)
