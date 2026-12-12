import asyncio
import logging
import os
import re
import tempfile
import uuid
import zipfile
from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, Depends, Header, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.ai import prompts
from app.ai.prompts import MAX_CUSTOM_PROMPT, MAX_REFERENCE_NOTE
from app.core import storage
from app.core.cleaner import CleanerError
from app.core.config import settings
from app.core.errors import AppError, not_found
from app.core.redis import async_redis, rate_limit, shoot_channel
from app.core.security import CurrentUser, current_user, current_user_sse
from app.db.models import BrandModel, Apparel, Output, Preset, ProviderCall, Shoot
from app.db.session import get_db
from app.modules.credits import ledger
from app.modules.shoots import cleaning

router = APIRouter(prefix="/v1", tags=["shoots"])
log = logging.getLogger("shoots")

RedoReason = Literal["colour", "logo", "print", "fit", "face", "pose", "background", "other"]
ReferenceRole = Literal["model", "outfit", "pose"]
MAX_REFS_PER_ROLE = 3
MAX_REFS_TOTAL = 6
REF_ROLE_NAMES = {"model": "Model look", "outfit": "Outfit styling", "pose": "Pose & scene"}


# Look option values come from the prompt library, so the API, prompts and /look-options never drift apart
class Look(BaseModel):
    style: Literal[tuple(prompts.STYLES)] = "auto"  # type: ignore[valid-type]
    region: Literal[tuple(prompts.REGIONS)] = "any"  # type: ignore[valid-type]
    skin_tone: Literal[tuple(prompts.SKIN_TONES)] = "any"  # type: ignore[valid-type]
    gender: Literal[tuple(prompts.GENDERS)] = "any"  # type: ignore[valid-type]
    age: Literal[tuple(prompts.AGES)] = "any"  # type: ignore[valid-type]
    body_type: Literal[tuple(prompts.BODY_TYPES)] = "any"  # type: ignore[valid-type]
    hair: Literal[tuple(prompts.HAIR)] = "any"  # type: ignore[valid-type]
    extras: list[Literal[tuple(prompts.FACE_EXTRAS)]] = Field(  # type: ignore[valid-type]
        default_factory=list, max_length=prompts.MAX_EXTRAS
    )
    vary_model: bool = False


class ReferenceIn(BaseModel):
    key: str = Field(min_length=1, max_length=500)
    role: ReferenceRole


class ReferenceOut(BaseModel):
    key: str
    role: str
    url: str | None


class ShootIn(BaseModel):
    Apparel_id: uuid.UUID
    preset_id: uuid.UUID
    brand_model_id: uuid.UUID | None = None
    num_images: int = Field(default=4, ge=1)
    priority: Literal["realtime", "batch"] = "realtime"
    # realistic = our prompt + look options; custom = the brand's scene text; reference = from reference images
    prompt_mode: Literal["realistic", "custom", "reference"] = "realistic"
    custom_prompt: str | None = Field(default=None, max_length=MAX_CUSTOM_PROMPT)
    look: Look = Look()  # realistic and custom only; ignored (stored as {}) in reference mode
    # Reference mode only: optional short instruction, e.g. "same vibe but in daylight" (stored in custom_prompt)
    reference_note: str | None = Field(default=None, max_length=MAX_REFERENCE_NOTE)
    # Reference mode only: photos uploaded via POST /v1/uploads/sign. See validate_references for the rules.
    references: list[ReferenceIn] = Field(default_factory=list, max_length=MAX_REFS_TOTAL)
    model_ref_mode: Literal["inspiration", "same_person"] = "inspiration"
    consent_confirmed: bool = False


class OutputOut(BaseModel):
    id: uuid.UUID
    position: int
    status: str
    image_url: str | None
    qa_score: float | None
    qa_details: dict
    model: str | None
    kept: bool
    redo_count: int
    redos_left: int
    # The highest QA-scoring finished image in the shoot: surfaced as the "best shot" so brands review it first
    recommended: bool = False
    clean_status: str = "none"
    download_url: str | None = None


class ShootOut(BaseModel):
    id: uuid.UUID
    status: str
    Apparel_id: uuid.UUID
    preset_id: uuid.UUID
    preset_name: str | None
    brand_model_id: uuid.UUID | None
    num_images: int
    prompt_mode: str
    custom_prompt: str | None
    look: dict
    references: list[ReferenceOut] = []
    model_ref_mode: str = "inspiration"
    credits_held: int
    error: str | None
    finalized: bool
    created_at: datetime
    outputs: list[OutputOut] = []


def _api_url(path: str) -> str:
    return f"{settings.public_api_base.rstrip('/')}{path}"


def output_out(o: Output) -> OutputOut:
    kept = o.kept_at is not None
    return OutputOut(
        id=o.id,
        position=o.position,
        status=o.status,
        image_url=storage.presign_get(o.image_key),
        qa_score=float(o.qa_score) if o.qa_score is not None else None,
        qa_details=o.qa_details,
        model=o.model,
        kept=kept,
        redo_count=o.redo_count,
        redos_left=max(0, settings.max_free_redos_per_output - o.redo_count),
        clean_status=o.clean_status or "none",
        download_url=_api_url(f"/v1/shoots/{o.shoot_id}/outputs/{o.id}/download") if kept else None,
    )


def _mark_recommended(rows: list[Output]) -> list[OutputOut]:
    """Map outputs to OutputOut and flag the single highest-scoring finished image as the best shot.
    Shown in shot order (by position); the flag lets the UI badge/sort the strongest image to review first."""
    best_id = None
    best_score = -1.0
    for o in rows:
        if o.status in ("ready", "needs_review") and o.qa_score is not None and float(o.qa_score) > best_score:
            best_score, best_id = float(o.qa_score), o.id
    outs = []
    for o in rows:
        oo = output_out(o)
        oo.recommended = o.id == best_id
        outs.append(oo)
    return outs


async def shoot_out(
    db: AsyncSession, s: Shoot, with_outputs: bool = True, outputs: list[Output] | None = None
) -> ShootOut:
    """`outputs` (already ordered by position) skips the per-shoot query when the caller loaded them in bulk."""
    outs = []
    if with_outputs:
        if outputs is None:
            outputs = list(
                (await db.scalars(select(Output).where(Output.shoot_id == s.id).order_by(Output.position))).all()
            )
        outs = _mark_recommended(outputs)
    return ShootOut(
        id=s.id,
        status=s.status,
        Apparel_id=s.Apparel_id,
        preset_id=s.preset_id,
        preset_name=s.preset_snapshot.get("name"),
        brand_model_id=s.brand_model_id,
        num_images=s.num_images,
        prompt_mode=s.prompt_mode,
        custom_prompt=s.custom_prompt,
        look=s.look or {},
        references=[
            # the clean copy once the worker made it (metadata stripped; raw uploads may be cleaned up later)
            ReferenceOut(key=r["key"], role=r["role"], url=storage.presign_get(r.get("clean_key") or r["key"]))
            for r in (s.references or [])
        ],
        model_ref_mode=s.model_ref_mode,
        credits_held=s.credits_held,
        error=s.error,
        finalized=s.finalized_at is not None,
        created_at=s.created_at,
        outputs=outs,
    )


async def get_shoot(db: AsyncSession, user: CurrentUser, shoot_id: uuid.UUID) -> Shoot:
    s = await db.get(Shoot, shoot_id)
    if not s or s.workspace_id != user.workspace_id:
        raise not_found("Shoot")
    return s


async def _check_spend_cap(db: AsyncSession) -> None:
    today = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    spent = await db.scalar(
        select(func.coalesce(func.sum(ProviderCall.cost_usd), 0)).where(ProviderCall.created_at >= today)
    )
    if float(spent) >= settings.daily_ai_spend_cap_usd:
        raise AppError("spend_cap_reached", "Daily AI spend cap reached; new shoots are paused until tomorrow", 503)


async def _moderate_text(text_: str) -> None:
    """Block custom prompts that break content rules (only when a real provider is configured)."""
    if settings.use_mock_ai:
        return
    import asyncio as _asyncio

    from app.ai.providers.openai_provider import moderate_text

    result = await _asyncio.to_thread(moderate_text, text_)
    if result["flagged"]:
        raise AppError(
            "prompt_blocked", "This prompt was blocked by content moderation", 422, {"categories": result["categories"]}
        )


def validate_references(body: ShootIn, workspace_id: uuid.UUID, flatlay: bool) -> list[dict]:
    """Role limits, ownership, size, consent and brand-model rules. Returns the references to store."""
    refs = list({r.key: r for r in body.references}.values())  # the same upload twice counts once
    counts = {role: sum(r.role == role for r in refs) for role in REF_ROLE_NAMES}
    for role, n in counts.items():
        if n > MAX_REFS_PER_ROLE:
            raise AppError(
                "too_many_references", f"Up to {MAX_REFS_PER_ROLE} {REF_ROLE_NAMES[role]} images", 422, {"role": role}
            )
    if len(refs) > MAX_REFS_TOTAL:
        raise AppError("too_many_references", f"Up to {MAX_REFS_TOTAL} reference images in total", 422)
    if flatlay and counts["model"]:
        raise AppError("references_not_for_flatlay", "Flat lays have no model; use outfit or pose references", 422)
    if counts["model"] and body.brand_model_id:
        raise AppError("brand_model_and_model_refs", "Choose a brand model OR model references, not both", 422)
    if counts["model"] and body.model_ref_mode == "same_person" and not body.consent_confirmed:
        raise AppError("consent_required", "Confirm you have this person's written consent to use their likeness", 422)
    prefix = f"ws/{workspace_id}/uploads/"
    for r in refs:
        if not r.key.startswith(prefix):
            raise AppError("forbidden_key", "Upload key does not belong to this workspace", 403)
        meta = storage.head(r.key)
        if meta is None:
            raise AppError("upload_missing", f"Upload {r.key} not found; upload the file first", 400)
        if meta["ContentLength"] > settings.max_upload_bytes:  # presigned PUT cannot enforce size, so check here
            raise AppError("file_too_large", "File exceeds the upload limit", 413)
    return [{"key": r.key, "role": r.role, "clean_key": None} for r in refs]


async def _moderate_references(refs: list[dict]) -> None:
    """Check every reference image with the moderation model (only when a real provider is configured)."""
    if settings.use_mock_ai or not refs:
        return
    from app.ai import imaging
    from app.ai.providers.base import ProviderError
    from app.ai.providers.openai_provider import moderate_image

    def check(key: str) -> dict:
        png, _ = imaging.reencode(storage.get_bytes(key))
        return moderate_image(png)

    for i, r in enumerate(refs, start=1):
        try:
            result = await asyncio.to_thread(check, r["key"])
        except ProviderError as exc:
            raise AppError("moderation_unavailable", "Could not check the reference images, try again", 503) from exc
        except Exception as exc:  # not a decodable image
            raise AppError(
                "reference_unreadable", f"Reference image {i} ({REF_ROLE_NAMES[r['role']]}) could not be read", 422
            ) from exc
        if result["flagged"]:
            raise AppError(
                "reference_blocked",
                f"Reference image {i} ({REF_ROLE_NAMES[r['role']]}) was blocked by content moderation",
                422,
                {"index": i, "key": r["key"], "role": r["role"], "categories": result["categories"]},
            )


def _enqueue_shoot(shoot: Shoot) -> None:
    from app.workers.tasks import run_shoot

    try:
        run_shoot.apply_async(args=[str(shoot.id)], queue=shoot.priority)
    except Exception:  # broker hiccup: the shoot and its hold are committed; maintenance.sweep re-enqueues it
        log.warning("could not enqueue shoot %s", shoot.id, exc_info=True)


def _enqueue_redo(output_id: uuid.UUID) -> None:
    from app.workers.tasks import regenerate_output

    try:
        regenerate_output.apply_async(args=[str(output_id)], queue="realtime")
    except Exception:  # broker hiccup: the redo is committed; maintenance.sweep re-enqueues it
        log.warning("could not enqueue redo for %s", output_id, exc_info=True)


@router.get("/look-options")
async def look_options(_: CurrentUser = Depends(current_user)) -> dict:
    """Every look option value with a human label, so clients don't hardcode them."""
    return prompts.look_options()


@router.post("/shoots", response_model=ShootOut, status_code=201)
async def create_shoot(
    body: ShootIn,
    idempotency_key: str = Header(..., alias="Idempotency-Key", min_length=8, max_length=200),
    user: CurrentUser = Depends(current_user),
    db: AsyncSession = Depends(get_db),
):
    existing = await db.scalar(
        select(Shoot).where(Shoot.workspace_id == user.workspace_id, Shoot.idempotency_key == idempotency_key)
    )
    if existing:
        return await shoot_out(db, existing)

    await rate_limit(f"shoots:{user.workspace_id}", settings.shoot_rate_limit_per_minute)
    if body.num_images > settings.max_images_per_shoot:
        raise AppError("too_many_images", f"Max {settings.max_images_per_shoot} images per shoot")
    await _check_spend_cap(db)

    apparel = await db.get(Apparel, body.Apparel_id)
    if not apparel or apparel.workspace_id != user.workspace_id:
        raise not_found("Apparel")
    if apparel.status != "ready":
        raise AppError("Apparel_not_ready", "Apparel is not ready (still analysing or rejected)", 409)
    preset = await db.get(Preset, body.preset_id)
    if not preset or not preset.active:
        raise not_found("Preset")
    if body.brand_model_id:
        bm = await db.get(BrandModel, body.brand_model_id)
        if not bm or bm.workspace_id != user.workspace_id:
            raise not_found("Brand model")

    custom = (body.custom_prompt or "").strip()
    if body.prompt_mode == "custom":
        if len(custom) < 10:
            raise AppError("prompt_too_short", "Describe the scene and model in at least a few words", 400)
        await _moderate_text(custom)

    note = (body.reference_note or "").strip() if body.prompt_mode == "reference" else ""
    if body.prompt_mode == "reference":
        if not body.references:
            raise AppError("references_required", "Add at least one reference image", 400)
        if note:
            await _moderate_text(note)
    elif body.references:
        raise AppError(
            "references_only_in_reference_mode", "Reference images can only be used with the 'reference' mode", 400
        )
    references = validate_references(body, user.workspace_id, flatlay=preset.kind == "flatlay")
    await _moderate_references(references)  # before any credits are held
    has_model_refs = any(r["role"] == "model" for r in references)

    cost = body.num_images * preset.credits_per_image
    shoot = Shoot(
        workspace_id=user.workspace_id,
        Apparel_id=apparel.id,
        preset_id=preset.id,
        brand_model_id=body.brand_model_id,
        preset_snapshot={
            "slug": preset.slug,
            "name": preset.name,
            "kind": preset.kind,
            "version": preset.version,
            "prompt_template": preset.prompt_template,
            "params": preset.params,
            "model_route": preset.model_route,
            "credits_per_image": preset.credits_per_image,
        },
        num_images=body.num_images,
        priority=body.priority,
        prompt_mode=body.prompt_mode,
        # the column holds the brand's scene in custom mode and the optional note in reference mode
        custom_prompt=custom if body.prompt_mode == "custom" else (note or None),
        # in reference mode the references define the look
        look={}
        if body.prompt_mode == "reference"
        else {**body.look.model_dump(), "extras": list(dict.fromkeys(body.look.extras))},
        references=references,
        model_ref_mode=body.model_ref_mode if has_model_refs else "inspiration",
        idempotency_key=idempotency_key,
        credits_held=cost,
        status="queued",
    )
    db.add(shoot)
    try:
        await db.flush()
        # hold + shoot + outputs commit together, or not at all
        await db.run_sync(lambda s: ledger.hold_for_shoot(s, user.workspace_id, shoot.id, cost))
        db.add_all(
            [Output(workspace_id=user.workspace_id, shoot_id=shoot.id, position=i) for i in range(body.num_images)]
        )
        await db.commit()
    except IntegrityError:
        # Same Idempotency-Key raced in from a parallel request: return the winner
        await db.rollback()
        winner = await db.scalar(
            select(Shoot).where(Shoot.workspace_id == user.workspace_id, Shoot.idempotency_key == idempotency_key)
        )
        return await shoot_out(db, winner)
    except AppError:
        await db.rollback()
        raise

    _enqueue_shoot(shoot)
    return await shoot_out(db, shoot)


@router.get("/shoots", response_model=list[ShootOut])
async def list_shoots(
    user: CurrentUser = Depends(current_user),
    db: AsyncSession = Depends(get_db),
    before: datetime | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
):
    q = select(Shoot).where(Shoot.workspace_id == user.workspace_id)
    if before:
        q = q.where(Shoot.created_at < before)
    rows = (await db.scalars(q.order_by(Shoot.created_at.desc()).limit(limit))).all()
    # one query for every shoot's outputs instead of one per shoot
    by_shoot: dict[uuid.UUID, list[Output]] = {s.id: [] for s in rows}
    if rows:
        outputs = await db.scalars(
            select(Output).where(Output.shoot_id.in_(by_shoot)).order_by(Output.shoot_id, Output.position)
        )
        for o in outputs:
            by_shoot[o.shoot_id].append(o)
    return [await shoot_out(db, s, outputs=by_shoot[s.id]) for s in rows]


@router.get("/shoots/{shoot_id}", response_model=ShootOut)
async def read_shoot(
    shoot_id: uuid.UUID, user: CurrentUser = Depends(current_user), db: AsyncSession = Depends(get_db)
):
    return await shoot_out(db, await get_shoot(db, user, shoot_id))


@router.get("/shoots/{shoot_id}/events")
async def shoot_events(
    shoot_id: uuid.UUID,
    request: Request,
    user: CurrentUser = Depends(current_user_sse),
    db: AsyncSession = Depends(get_db),
):
    """Server-sent events. Sends a keep-alive comment every 15 s so proxies (Cloudflare ~100 s) keep it open.
    Clients refetch GET /shoots/{id} on each event; polling every 3 s is the fallback."""
    await get_shoot(db, user, shoot_id)

    async def stream():
        pubsub = async_redis.pubsub()
        await pubsub.subscribe(shoot_channel(shoot_id))
        try:
            yield "event: ready\ndata: {}\n\n"
            started = asyncio.get_running_loop().time()
            while not await request.is_disconnected():
                msg = await pubsub.get_message(ignore_subscribe_messages=True, timeout=15)
                if msg:
                    yield f"event: update\ndata: {msg['data']}\n\n"
                else:
                    yield ": keep-alive\n\n"
                if asyncio.get_running_loop().time() - started > 600:
                    break
        finally:
            await pubsub.unsubscribe()
            await pubsub.aclose()

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        # no-transform: the Next.js /api proxy must not gzip-buffer the event stream
        headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"},
    )


async def _get_output_locked(db: AsyncSession, user: CurrentUser, shoot_id: uuid.UUID, output_id: uuid.UUID):
    shoot = await get_shoot(db, user, shoot_id)
    out = await db.scalar(select(Output).where(Output.id == output_id, Output.shoot_id == shoot.id).with_for_update())
    if not out:
        raise not_found("Output")
    return shoot, out


@router.post("/shoots/{shoot_id}/outputs/{output_id}/keep", response_model=OutputOut)
async def keep_output(
    shoot_id: uuid.UUID,
    output_id: uuid.UUID,
    user: CurrentUser = Depends(current_user),
    db: AsyncSession = Depends(get_db),
):
    """Keeping an image is what we charge for: one held credit becomes a capture."""
    shoot, out = await _get_output_locked(db, user, shoot_id, output_id)
    if out.kept_at is not None:
        return output_out(out)  # idempotent
    if shoot.finalized_at is not None:
        raise AppError("shoot_finalised", "This shoot is finalised; unkept credits were already returned", 409)
    if out.status not in ("ready", "needs_review"):
        raise AppError("output_not_ready", "Only finished images can be kept", 409)
    cost = int(shoot.preset_snapshot.get("credits_per_image", 1))
    await db.run_sync(lambda s: ledger.capture_for_output(s, user.workspace_id, shoot.id, out.id, cost))
    out.kept_at = datetime.now(UTC)
    await db.commit()
    _enqueue_clean(out.id)  # after the commit, so keeping stays instant; the sweep re-enqueues if this is lost
    return output_out(out)


def _enqueue_clean(output_id: uuid.UUID) -> None:
    from app.workers.tasks import enqueue_clean

    try:
        enqueue_clean(output_id)
    except Exception:  # broker hiccup: the keep is committed; maintenance.sweep or the download will clean it
        log.warning("could not enqueue clean for %s", output_id, exc_info=True)


# ---------------------------------------------------------------- downloads (metadata-free copies only)
def _slug(text_: str | None, fallback: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", (text_ or "").lower()).strip("-")[:60].strip("-")
    return s or fallback


async def _download_base(db: AsyncSession, shoot: Shoot) -> str:
    apparel = await db.get(Apparel, shoot.Apparel_id)
    return f"{_slug(apparel.name if apparel else None, 'apparel')}_{_slug(shoot.preset_snapshot.get('slug'), 'shoot')}"


async def _clean_key(out: Output) -> str:
    """The clean copy's key, cleaning synchronously if it is missing. 503 when that fails - no raw fallback."""
    if out.clean_status == "clean" and out.clean_key:
        return out.clean_key
    try:
        return await asyncio.to_thread(cleaning.clean_now, out.id)
    except CleanerError as exc:
        raise AppError(
            "cleaning_failed", "Could not remove the image's metadata; try again in a moment", 503
        ) from exc


def _attachment(filename: str) -> dict:
    return {"Content-Disposition": f'attachment; filename="{filename}"', "Cache-Control": "private, no-store"}


@router.get("/shoots/{shoot_id}/outputs/{output_id}/download")
async def download_output(
    shoot_id: uuid.UUID,
    output_id: uuid.UUID,
    user: CurrentUser = Depends(current_user),
    db: AsyncSession = Depends(get_db),
):
    """Stream the metadata-free copy of a kept image. Never serves the raw generated file."""
    shoot = await get_shoot(db, user, shoot_id)  # 404 for other workspaces
    out = await db.scalar(select(Output).where(Output.id == output_id, Output.shoot_id == shoot.id))
    if not out:
        raise not_found("Output")
    if out.kept_at is None:
        raise AppError("not_kept", "Keep this image to download it", 403)
    await rate_limit(f"download:{user.workspace_id}", 120)
    key = await _clean_key(out)
    obj = await run_in_threadpool(storage.internal.get_object, Bucket=settings.s3_bucket, Key=key)
    ext = os.path.splitext(key)[1] or ".png"
    headers = _attachment(f"{await _download_base(db, shoot)}_{out.position + 1}{ext}")
    if obj.get("ContentLength") is not None:
        headers["Content-Length"] = str(obj["ContentLength"])
    return StreamingResponse(
        obj["Body"].iter_chunks(64 * 1024), media_type=obj.get("ContentType") or "image/png", headers=headers
    )


@router.post("/shoots/{shoot_id}/download-zip")
async def download_zip(
    shoot_id: uuid.UUID, user: CurrentUser = Depends(current_user), db: AsyncSession = Depends(get_db)
):
    """Zip of the metadata-free copies of every kept image (missing copies are cleaned first)."""
    shoot = await get_shoot(db, user, shoot_id)
    kept = (
        await db.scalars(
            select(Output).where(Output.shoot_id == shoot.id, Output.kept_at.is_not(None)).order_by(Output.position)
        )
    ).all()
    if not kept:
        raise AppError("nothing_kept", "Keep at least one image to download", 409)
    await rate_limit(f"download:{user.workspace_id}", 120)
    base = await _download_base(db, shoot)
    keys = [(o.position, await _clean_key(o)) for o in kept]

    def build():
        buf = tempfile.SpooledTemporaryFile(max_size=32 * 1024 * 1024)
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as zf:  # PNG/JPEG are already compressed
            for position, key in keys:
                ext = os.path.splitext(key)[1] or ".png"
                zf.writestr(f"{base}_{position + 1}{ext}", storage.get_bytes(key))
        size = buf.tell()
        buf.seek(0)
        return buf, size

    buf, size = await run_in_threadpool(build)

    def chunks():
        try:
            while chunk := buf.read(64 * 1024):
                yield chunk
        finally:
            buf.close()

    headers = {**_attachment(f"{base}.zip"), "Content-Length": str(size)}
    return StreamingResponse(chunks(), media_type="application/zip", headers=headers)


class RedoIn(BaseModel):
    reason: RedoReason
    note: str | None = Field(default=None, max_length=300)


@router.post("/shoots/{shoot_id}/outputs/{output_id}/redo", response_model=OutputOut)
async def redo_output(
    shoot_id: uuid.UUID,
    output_id: uuid.UUID,
    body: RedoIn,
    user: CurrentUser = Depends(current_user),
    db: AsyncSession = Depends(get_db),
):
    """Regenerate one image. Free up to MAX_FREE_REDOS_PER_OUTPUT; the reason is stored as a labelled failure."""
    shoot, out = await _get_output_locked(db, user, shoot_id, output_id)
    if shoot.finalized_at is not None:
        raise AppError("shoot_finalised", "This shoot is finalised", 409)
    if out.kept_at is not None:
        raise AppError("already_kept", "Kept images cannot be regenerated", 409)
    if out.status not in ("ready", "needs_review", "failed"):
        raise AppError("output_busy", "This image is still being generated", 409)
    if out.redo_count >= settings.max_free_redos_per_output:
        raise AppError("redo_limit", "No free redos left for this image", 402)
    await rate_limit(f"redo:{user.workspace_id}", settings.shoot_rate_limit_per_minute * 3)
    await _check_spend_cap(db)
    out.redo_count += 1
    out.redo_reasons = [
        *out.redo_reasons,
        {"reason": body.reason, "note": body.note, "previous_key": out.image_key, "at": datetime.now(UTC).isoformat()},
    ]
    out.status = "pending"
    await db.commit()
    _enqueue_redo(out.id)
    return output_out(out)


@router.post("/shoots/{shoot_id}/finalize", response_model=ShootOut)
async def finalize_shoot(
    shoot_id: uuid.UUID, user: CurrentUser = Depends(current_user), db: AsyncSession = Depends(get_db)
):
    """Done reviewing: return held credits for every image not kept."""
    shoot = await get_shoot(db, user, shoot_id)
    if shoot.finalized_at is None:
        busy = await db.scalar(
            select(func.count())
            .select_from(Output)
            .where(Output.shoot_id == shoot.id, Output.status.in_(("pending", "generating")))
        )
        if busy:
            raise AppError("shoot_busy", "Wait for all images to finish before finalising", 409)
        await db.run_sync(lambda s: ledger.release_remaining(s, user.workspace_id, shoot.id))
        await db.execute(update(Shoot).where(Shoot.id == shoot.id).values(finalized_at=func.now()))
        await db.commit()
        await db.refresh(shoot)
    return await shoot_out(db, shoot)
