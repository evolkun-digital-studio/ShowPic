import asyncio
import uuid
from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import String, cast, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased
from starlette.concurrency import run_in_threadpool

from app.ai.garment_analysis import (
    ACTIVE,
    MAX_COLOUR_NAMES,
    POLICY_VERSION,
    TAXONOMY,
    TERMINAL,
    digest,
    require_verified,
)
from app.core import storage
from app.core.config import settings
from app.core.errors import AppError, not_found
from app.core.redis import rate_limit
from app.core.security import CurrentAdmin, CurrentUser, allowed, current_user, permit
from app.db.models import Apparel, AuditLog, LearningSettings, TrainingConsent, Workspace
from app.db.session import AsyncSessionLocal, get_db
from app.modules.subscriptions import service as subscriptions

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
async def sign_uploads(body: SignIn, user: CurrentUser = Depends(allowed("garment_uploads")), db: AsyncSession = Depends(get_db)):
    await subscriptions.require(db, user, "uploads")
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
    # Required, no default: a garment sent as the wrong type is dressed as that type (audit 2026-12-28: jeans sent
    # with the old "top" default came back as a jacket). Missing -> 422, never reinterpreted.
    category: str
    source_keys: list[str] = Field(min_length=1, max_length=5, description="Front shot first, then back/detail shots")


class ApparelConfirmIn(BaseModel):
    """The brand corrects and confirms what we read. Confirmed fields become must-keep constraints."""

    colour_names: list[str] = Field(default_factory=list, max_length=MAX_COLOUR_NAMES)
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
    from app.intelligence.garment import profile
    data = dict(g.Apparel_json or {})
    if data.get("analysis"):
        data["intelligence_profile"] = profile(data["analysis"], g.input_quality)
    return ApparelOut(
        id=g.id,
        name=g.name,
        category=g.category,
        status=g.status,
        confirmed=g.confirmed,
        Apparel_json=data,
        input_quality=g.input_quality,
        image_url=storage.presign_get(g.clean_key or (g.source_keys[0] if g.source_keys else None)),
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
    body: ApparelIn, user: CurrentUser = Depends(allowed("garment_uploads")), db: AsyncSession = Depends(get_db)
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
    await rate_limit(f"garment_scans:{user.workspace_id}", settings.shoot_rate_limit_per_minute)
    g = Apparel(
        workspace_id=user.workspace_id,
        name=body.name,
        category=body.category,
        source_keys=body.source_keys,
        status="UPLOADED",
        Apparel_json={"uploaded_by": str(user.user_id), "asset_version": str(uuid.uuid4())},
    )
    db.add(g)
    await db.commit()
    from app.workers.tasks import analyse_Apparel

    try:
        analyse_Apparel.delay(str(g.id))
    except Exception:
        g.status = "FAILED"
        g.input_quality = {"ok": False, "issues": ["analysis_unavailable"]}
        await db.commit()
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
    g = await get_Apparel(db, user, Apparel_id)
    if g.status == "VERIFIED":
        try:
            await run_in_threadpool(require_verified, g)
        except AppError:
            g.status, g.confirmed = "NEEDS_REVIEW", False
            data = dict(g.Apparel_json or {})
            data.pop("verification", None)
            data["analysis"] = {**data.get("analysis", {}), "can_proceed": False,
                                "status": "NEEDS_REVIEW", "rejection_reason": "SOURCE_CHANGED"}
            g.Apparel_json = data
            await db.commit()
    return Apparel_out(g)


@router.post("/Apparels/{Apparel_id}/reanalyse", response_model=ApparelOut)
async def reanalyse_Apparel(
    Apparel_id: uuid.UUID, user: CurrentUser = Depends(current_user), db: AsyncSession = Depends(get_db)
):
    """Re-run the input checks on a rejected Apparel (e.g. after thresholds changed) without re-uploading."""
    g = await db.scalar(select(Apparel).where(Apparel.id == Apparel_id).with_for_update())
    if not g or g.workspace_id != user.workspace_id:
        raise not_found("Apparel")
    if g.status in ACTIVE:
        return Apparel_out(g)
    if g.status == "VERIFIED":
        raise AppError("already_verified", "This garment is already verified", 409)
    if (g.Apparel_json or {}).get("analysis", {}).get("rejection_reason") == "NON_GARMENT_OBJECT":
        raise AppError("non_garment_object", "Upload a clothing item to continue", 409)
    await rate_limit(f"garment_scans:{user.workspace_id}", settings.shoot_rate_limit_per_minute)
    g.status = "UPLOADED"
    g.confirmed = False
    g.clean_key = None
    g.input_quality = {}
    g.Apparel_json = {"uploaded_by": str(user.user_id), "asset_version": str(uuid.uuid4()),
                      "stage_changed_at": datetime.now(UTC).isoformat()}
    await db.commit()
    from app.workers.tasks import analyse_Apparel

    try:
        analyse_Apparel.delay(str(g.id))
    except Exception:
        g.status = "FAILED"
        g.input_quality = {"ok": False, "issues": ["analysis_unavailable"]}
        await db.commit()
    return Apparel_out(g)


@router.post("/Apparels/{Apparel_id}/confirm", response_model=ApparelOut)
async def confirm_Apparel(
    Apparel_id: uuid.UUID,
    body: ApparelConfirmIn,
    user: CurrentUser = Depends(current_user),
    db: AsyncSession = Depends(get_db),
):
    g = await get_Apparel(db, user, Apparel_id)
    await run_in_threadpool(require_verified, g, user.user_id)
    data = dict(g.Apparel_json)
    data["confirmed"] = body.model_dump(exclude_none=True)
    g.Apparel_json = data
    g.confirmed = True
    await db.commit()
    return Apparel_out(g)


@router.get("/Apparels/{Apparel_id}/events")
async def analysis_events(Apparel_id: uuid.UUID, user: CurrentUser = Depends(current_user),
                          db: AsyncSession = Depends(get_db)):
    await get_Apparel(db, user, Apparel_id)
    await db.commit()  # SSE holds no database connection between snapshots.

    async def stream():
        previous = None
        for _ in range(240):
            async with AsyncSessionLocal() as session:
                garment = await get_Apparel(session, user, Apparel_id)
                payload = Apparel_out(garment).model_dump_json()
                state = garment.status
            if payload != previous:
                yield f"event: analysis\ndata: {payload}\n\n"
                previous = payload
            else:
                yield ": keep-alive\n\n"
            if state in TERMINAL:
                return
            await asyncio.sleep(0.5)

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


class ClassificationCorrection(BaseModel):
    category: Literal["upper_body", "lower_body", "full_body", "footwear", "accessories", "non_garment", "unknown"]
    subcategory: str | None = None
    problem: Literal["incorrectly_accepted", "incorrectly_rejected", "wrong_category"]


async def _learning_eligible(db, workspace_id):
    enabled = await db.scalar(select(LearningSettings.enabled).where(LearningSettings.id == 1))
    consent = await db.get(TrainingConsent, workspace_id)
    ws = await db.get(Workspace, workspace_id)
    return bool(enabled and consent and ws and ws.ml_consent and ws.ml_consent_at
                and consent.granted_at >= ws.ml_consent_at
                and consent.policy_version == settings.training_consent_policy_version)


@router.post("/Apparels/{Apparel_id}/classification-correction", status_code=202)
async def classification_correction(Apparel_id: uuid.UUID, body: ClassificationCorrection,
                                    user: CurrentUser = Depends(current_user), db: AsyncSession = Depends(get_db)):
    """A proposal for human review. It never changes eligibility or becomes a training label automatically."""
    g = await get_Apparel(db, user, Apparel_id)
    if not await _learning_eligible(db, user.workspace_id):
        raise AppError("learning_disabled", "Classification learning needs self-learning and training consent", 409)
    if body.subcategory not in (TAXONOMY[body.category] or [None]):
        raise AppError("invalid_category", "Choose a valid classification label", 422)
    keys = [k for k in [g.clean_key, (g.Apparel_json or {}).get("back_source_key")] if k] or g.source_keys
    hashes = await run_in_threadpool(lambda: [digest(storage.get_bytes(k)) for k in keys])
    record = AuditLog(workspace_id=user.workspace_id, actor_id=user.user_id, entity="garment",
                      entity_id=str(g.id), action="garment_classification_proposed",
                      before=(g.Apparel_json or {}).get("analysis", {}), after={
                          **body.model_dump(), "source_keys": keys, "source_hashes": hashes,
                          "model_version": settings.garment_vision_model, "policy_version": POLICY_VERSION,
                          "asset_version": (g.Apparel_json or {}).get("asset_version"), "reviewed": False})
    db.add(record)
    await db.commit()
    return {"id": str(record.id), "status": "pending_review", "can_override_verification": False}


def _decision(record_id):
    """Audit rows never change, so a review is a row of its own that points to the proposal."""
    decided = aliased(AuditLog)
    return select(decided.id).where(decided.entity == "garment_classification", decided.entity_id == cast(record_id, String),
                                    decided.action.in_(["garment_classification_reviewed", "garment_classification_discarded"])).exists()


@router.get("/admin/garment-classifications")
async def classification_reviews(admin: CurrentAdmin = Depends(permit("garments.view")), db: AsyncSession = Depends(get_db)):
    rows = (await db.scalars(select(AuditLog).where(
        AuditLog.action == "garment_classification_proposed", ~_decision(AuditLog.id)).order_by(AuditLog.created_at.desc()).limit(100))).all()
    eligible = []
    for row in rows:
        if await _learning_eligible(db, row.workspace_id):
            eligible.append({"id": str(row.id), "predicted": row.before, "proposed": row.after,
                             "image_urls": [storage.presign_get(k) for k in row.after.get("source_keys", [])]})
    return eligible


class ClassificationReview(BaseModel):
    approved: bool


@router.post("/admin/garment-classifications/{record_id}/review")
async def review_classification(record_id: uuid.UUID, body: ClassificationReview,
                                 admin: CurrentAdmin = Depends(permit("garments.review")), db: AsyncSession = Depends(get_db)):
    row = await db.get(AuditLog, record_id, with_for_update=True)
    # The lock on the proposal makes two reviewers wait for each other
    if row is None or row.action != "garment_classification_proposed" or await db.scalar(
            select(AuditLog.id).where(AuditLog.id == record_id, _decision(AuditLog.id))):
        raise not_found("Pending classification")
    if not await _learning_eligible(db, row.workspace_id):
        raise AppError("learning_disabled", "Training consent or self-learning is disabled", 409)
    label = dict(row.after)
    hashes = await run_in_threadpool(lambda: [digest(storage.get_bytes(k)) for k in label["source_keys"]])
    if hashes != label["source_hashes"]:
        raise AppError("stale_example", "The image has changed since this correction was proposed", 409)
    db.add(AuditLog(workspace_id=row.workspace_id, actor_id=admin.user_id, entity="garment_classification", entity_id=str(row.id),
                    action="garment_classification_reviewed" if body.approved else "garment_classification_discarded",
                    before=row.before, after={**label, "reviewed": True, "approved": body.approved, "reviewed_by": str(admin.user_id)}))
    await db.commit()
    return {"status": "reviewed", "garment_verification_unchanged": True}
