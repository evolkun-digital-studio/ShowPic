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
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import func, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.ai import export, imaging, prompts, style_library
from app.ai.garment_analysis import require_verified
from app.ai.tools import ReferenceOut, ShootIn, registry
from app.ai.tools.base import REFERENCE_MODE_REMOVED
from app.contracts.quality import AcceptanceDecision, QAVerdict, gate_for_output
from app.core import storage
from app.core.cleaner import CleanerError
from app.core.config import settings
from app.core.errors import AppError, not_found
from app.core.redis import async_redis, rate_limit, shoot_channel
from app.core.security import CurrentUser, allowed, current_user, current_user_sse
from app.db.models import Apparel, BrandModel, Output, Preset, ProviderCall, Shoot
from app.db.session import get_db
from app.identity import MODEL_IDENTITY_REFERENCE, is_identity
from app.identity import scene as identity_scene
from app.identity import store as identity_store
from app.intelligence.events import capture_output
from app.locked import preflight
from app.modules.credits import ledger, output_credits
from app.modules.shoots import cleaning
from app.modules.subscriptions import service as subscriptions
from app.workers import previews

router = APIRouter(prefix="/v1", tags=["shoots"])
# Tool params that uploaded reference photos before the style library replaced them
LEGACY_REFERENCE_KEYS = ("pose_reference_key", "model_reference_key", "scene_reference_key")
RETIRED_TOOLS = frozenset({"colour_changer"})
log = logging.getLogger("shoots")

RedoReason = Literal["colour", "logo", "print", "fit", "face", "pose", "background", "other"]


# Look option values come from the prompt library, so the API, prompts and /look-options never drift apart
class OutputOut(BaseModel):
    id: uuid.UUID
    position: int
    status: str
    # Unkept: the watermarked preview. Kept: the clean display copy (<= DISPLAY_MAX_SIDE). Never the raw file;
    # full resolution only through download_url once kept.
    image_url: str | None
    preview: bool = True  # image_url is a watermarked preview (the web app adds screenshot deterrents)
    qa_score: float | None
    qa_details: dict
    model: str | None
    kept: bool
    clean_status: str = "none"
    download_url: str | None = None
    redo_count: int
    redos_left: int
    # The highest QA-scoring finished image in the shoot: surfaced as the "best shot" so brands review it first
    recommended: bool = False
    # The shared QA gate (app.contracts.quality): False = a mandatory check is FAIL or UNKNOWN, so keep and
    # download refuse it. blocked_reason is the gate's summary, for the customer and reviewers.
    accepted: bool = True
    qa_override: bool = False
    blocked_reason: str | None = None


class SelectedModel(BaseModel):
    id: uuid.UUID
    name: str


class ShootOut(BaseModel):
    id: uuid.UUID
    # Which /shoot workflow made it; None = the older ones. The next three are only set for the model shoot.
    generation_mode: str | None = None
    selected_model: SelectedModel | None = None
    reference_image_id: str | None = None
    identity_validation_status: str | None = None
    status: str
    Apparel_id: uuid.UUID | None
    tool: str
    params: dict
    source_url: str | None
    warnings: list[str]
    preset_id: uuid.UUID
    preset_name: str | None
    brand_model_id: uuid.UUID | None
    num_images: int
    prompt_mode: str
    custom_prompt: str | None
    look: dict
    # Read-only: photos of shoots made in the removed reference mode. New shoots use the style library instead.
    references: list[ReferenceOut] = []
    model_ref_mode: str = "inspiration"
    credits_held: int
    error: str | None
    finalized: bool
    created_at: datetime
    outputs: list[OutputOut] = []


def _api_url(path: str) -> str:
    return f"{settings.public_api_base.rstrip('/')}{path}"


def shown_key(o: Output) -> tuple[str | None, bool]:
    """(key the browser may load, is it the watermarked preview). A kept image without a display copy yet (made
    before previews existed) keeps showing its preview until keep/backfill builds one."""
    if o.kept_at is not None and o.display_key:
        return o.display_key, False
    return o.preview_key, True


def _override_enabled() -> bool:
    """settings.qa_allow_unverified, never in production."""
    return settings.qa_allow_unverified and settings.environment.strip().lower() not in ("production", "prod")


def acceptance(out: Output) -> AcceptanceDecision:
    """The shared gate, plus the testing override: with settings.qa_allow_unverified an image blocked ONLY by
    UNKNOWN checks is let through, and says so in its summary. A measured FAIL is never unblocked, and nothing
    about the stored report changes - switching the setting off blocks the same images again."""
    decision = gate_for_output(out.qa_details)
    if decision.accepted or not decision.blocking or not _override_enabled():
        return decision
    if any(c.effective_verdict() != QAVerdict.UNKNOWN for c in decision.blocking):
        return decision
    return AcceptanceDecision(True, decision.blocking, "Testing override: not every quality check could be run")


def output_out(o: Output) -> OutputOut:
    kept = o.kept_at is not None
    key, is_preview = shown_key(o)
    gate = acceptance(o)
    return OutputOut(
        id=o.id,
        position=o.position,
        status=o.status,
        image_url=storage.presign_get(key),
        preview=is_preview,
        qa_score=float(o.qa_score) if o.qa_score is not None else None,
        qa_details=o.qa_details,
        model=o.model,
        kept=kept,
        redo_count=o.redo_count,
        redos_left=max(0, settings.max_free_redos_per_output - o.redo_count),
        clean_status=o.clean_status or "none",
        download_url=_api_url(f"/v1/shoots/{o.shoot_id}/outputs/{o.id}/download") if kept else None,
        accepted=gate.accepted,
        qa_override=gate.accepted and bool(gate.blocking),
        blocked_reason=None if gate.accepted else gate.summary,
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


async def _source_url(db: AsyncSession, s: Shoot) -> str | None:
    """The job's input ("Before"). Uploads and garments are the user's own photos, shown as is. When the input was an
    earlier generated image, show what that image may show (preview, or display copy once kept), never its raw file."""
    if not s.source_keys:
        return None
    key = s.source_keys[0]
    if not storage.is_raw_output(key):
        return storage.presign_get(key)
    source_id = (s.preset_snapshot or {}).get("source_output_id")
    q = select(Output).where(Output.workspace_id == s.workspace_id)
    q = q.where(Output.id == uuid.UUID(source_id)) if source_id else q.where(Output.image_key == key)
    source = await db.scalar(q.limit(1))
    if source is None:  # the earlier image was regenerated: its old raw file is not shown either
        return None
    return storage.presign_get(shown_key(source)[0])


FINISHED = ("ready", "needs_review")


async def _ensure_shown(db: AsyncSession, rows: list[Output]) -> list[Output]:
    """A finished image always has something to show. Missing renditions are built now (synchronously, once); a
    preview from an older PREVIEW_VERSION is still served while a worker rebuilds it in the background."""
    missing = [
        o.id
        for o in rows
        if o.status in FINISHED and o.image_key and not (o.display_key if o.kept_at else o.preview_key)
    ]
    for output_id in missing:
        try:
            await run_in_threadpool(previews.ensure, output_id)
        except Exception:
            log.exception("could not build preview for %s", output_id)
    if missing:
        ids = {o.id for o in rows}
        fresh = await db.execute(select(Output).where(Output.id.in_(ids)).execution_options(populate_existing=True))
        by_id = {o.id: o for o in fresh.scalars()}
        rows = [by_id.get(o.id, o) for o in rows]
    for o in rows:
        if o.status in FINISHED and o.kept_at is None and o.preview_key and previews.outdated(o):
            _enqueue_preview_refresh(o.id)
    return rows


def _enqueue_preview_refresh(output_id: uuid.UUID) -> None:
    from app.core.redis import sync_redis
    from app.workers.tasks import refresh_preview

    try:  # once per output per 10 minutes, however often the page polls
        if sync_redis.set(f"preview-refresh:{output_id}", 1, nx=True, ex=600):
            refresh_preview.apply_async(args=[str(output_id)], queue="maintenance")
    except Exception:
        log.warning("could not enqueue preview refresh for %s", output_id, exc_info=True)


async def shoot_out(db: AsyncSession, s: Shoot, with_outputs: bool = True) -> ShootOut:
    outs = []
    if with_outputs:
        rows = (await db.scalars(select(Output).where(Output.shoot_id == s.id).order_by(Output.position))).all()
        outs = _mark_recommended(await _ensure_shown(db, list(rows)))
        from app.learning.runtime import learned_best

        eligible = [o for o, result in zip(rows, outs, strict=True)
                    if o.status in FINISHED and result.accepted]
        preferred = await db.run_sync(lambda session: learned_best(session, s.workspace_id, eligible))
        if preferred is not None:
            for result in outs:
                result.recommended = result.id == preferred
    chosen = await db.run_sync(lambda session: identity_store.selection(session, s.id)) if is_identity(s.params) else None
    return ShootOut(
        id=s.id,
        generation_mode=MODEL_IDENTITY_REFERENCE if chosen else "REFERENCE_LOCKED" if s.params.get("reference_locked") else None,
        selected_model=SelectedModel(id=chosen.model_id, name=chosen.name) if chosen else None,
        reference_image_id=chosen.reference_image_id if chosen else None,
        identity_validation_status=chosen.validation if chosen else None,
        status=s.status,
        Apparel_id=s.Apparel_id,
        tool=s.tool,
        params=s.params,
        source_url=await _source_url(db, s),
        warnings=s.preset_snapshot.get("warnings", []),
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


def _run_key(shoot_id) -> str:
    return f"shoots.run:{shoot_id}"


def _add_run_job(s, shoot: Shoot) -> None:
    """Inside the creating transaction (R2 outbox): the shoot, its credit hold and its job commit together."""
    from app.workers import outbox

    outbox.add(
        s,
        job_type="shoots.run",
        kwargs={"shoot_id": str(shoot.id)},
        queue=shoot.priority,
        logical_key=_run_key(shoot.id),
        workspace_id=shoot.workspace_id,
    )


def _enqueue_shoot(shoot: Shoot) -> None:
    """After the commit: publish now for low latency. If this fails (or never runs) the committed outbox row is
    published by maintenance.dispatch_outbox, so the shoot is never lost."""
    from app.workers import outbox

    outbox.nudge(_run_key(shoot.id))


@router.get("/look-options")
async def look_options(_: CurrentUser = Depends(current_user)) -> dict:
    """Every look option value with a human label, so clients don't hardcode them."""
    return prompts.look_options()


class ReferenceCompatibility(BaseModel):
    style_id: str
    name: str
    compatible: bool
    reason: str | None = None  # app.locked.preflight.REASONS key when refused
    message: str | None = None


@router.get("/reference-compatibility", response_model=list[ReferenceCompatibility])
async def reference_compatibility(
    apparel_id: uuid.UUID = Query(...),
    user: CurrentUser = Depends(current_user),
    db: AsyncSession = Depends(get_db),
):
    """Which library photographs this garment can be generated on (reference-locked flow). Names and verdicts
    only: nothing about how a photo is shot."""
    from app.modules.style_library.router import display_name

    apparel = await db.get(Apparel, apparel_id)
    if not apparel or apparel.workspace_id != user.workspace_id:
        raise not_found("Apparel")
    await run_in_threadpool(require_verified, apparel, user.user_id)
    out = []
    for entry in style_library.load_library():
        d = preflight.decide(apparel.category, apparel.Apparel_json, entry, len(apparel.source_keys))
        out.append(ReferenceCompatibility(style_id=entry["id"], name=display_name(entry), compatible=d.compatible,
                                          reason=d.reason, message=d.message))  # fmt: skip
    return out


@router.post("/shoots", response_model=ShootOut, status_code=201)
async def create_shoot(
    body: ShootIn,
    idempotency_key: str = Header(..., alias="Idempotency-Key", min_length=8, max_length=200),
    user: CurrentUser = Depends(allowed("image_generation", "credit_consumption")),
    db: AsyncSession = Depends(get_db),
):
    existing = await db.scalar(
        select(Shoot).where(Shoot.workspace_id == user.workspace_id, Shoot.idempotency_key == idempotency_key)
    )
    if existing:
        return await shoot_out(db, existing)

    await subscriptions.require(db, user, "photoshoots", style=body.style_id, model=body.model_identity_id)
    await rate_limit(f"shoots:{user.workspace_id}", settings.shoot_rate_limit_per_minute)
    if body.num_images > settings.max_images_per_shoot:
        raise AppError("too_many_images", f"Max {settings.max_images_per_shoot} images per shoot")
    await _check_spend_cap(db)

    apparel = await db.get(Apparel, body.Apparel_id)
    if not apparel or apparel.workspace_id != user.workspace_id:
        raise not_found("Apparel")
    proof = await run_in_threadpool(require_verified, apparel, user.user_id)
    if body.reference_locked:  # refused pairs: no shoot, no credit hold, no provider call
        if body.style_id not in {e["id"] for e in style_library.load_library()}:
            raise AppError("incompatible_reference", "This library photo is not available", 422,
                           {"reason": "unknown_reference"})
        decision = preflight.decide(apparel.category, apparel.Apparel_json, style_library.get_entry(body.style_id),
                                    len(apparel.source_keys))  # fmt: skip
        if not decision.compatible:
            raise AppError(
                "incompatible_reference", decision.message, 422,
                {"reason": decision.reason, "rules_version": decision.rules_version},
            )  # fmt: skip
    model = None
    if body.generation_mode == MODEL_IDENTITY_REFERENCE:  # all refusals come before the credit hold
        model = await db.run_sync(lambda s: identity_store.available_one(s, body.model_identity_id))
        if model is None:
            raise AppError("model_unavailable", "This model is not available. Choose another one.", 422)
        entry = next((e for e in style_library.load_library() if e["id"] == body.style_id), None)
        verdict = await run_in_threadpool(identity_scene.compatible, model.collection, apparel.category,
                                          apparel.Apparel_json, entry, len(apparel.source_keys))  # fmt: skip
        if not verdict.compatible:
            raise AppError("incompatible_reference", verdict.message, 422, {"reason": verdict.reason})
        if not await db.run_sync(lambda s: identity_store.heads(s, model.id, model.asset_version)):
            raise AppError("model_needs_review", "This model's photos need a review first. Choose another one.", 409)
    preset = await db.get(Preset, body.preset_id)
    if not preset or not preset.active:
        raise not_found("Preset")
    if body.auto_styling:
        from app.intelligence.models import IntelligenceControl
        if not settings.intelligence_enabled:
            raise AppError('styling_unavailable', 'Automatic styling is not activated.', 409)
        control = await db.get(IntelligenceControl, 1)
        if not control or not control.flags.get('auto_styling') or preset.slug != 'studio-white':
            raise AppError('styling_unavailable', 'Automatic styling is not available for this shoot.', 409)
    if body.brand_model_id:
        bm = await db.get(BrandModel, body.brand_model_id)
        if not bm or (bm.workspace_id != user.workspace_id and not bm.is_house):
            raise not_found("Brand model")

    custom = (body.custom_prompt or "").strip()
    if body.prompt_mode == "custom":
        if len(custom) < 10:
            raise AppError("prompt_too_short", "Describe the scene and model in at least a few words", 400)
        await db.commit()  # reads only so far: give the connection back during the moderation call
        await _moderate_text(custom)

    cost = body.num_images * preset.credits_per_image
    shoot = Shoot(
        workspace_id=user.workspace_id,
        Apparel_id=apparel.id,
        preset_id=preset.id,
        source_keys=[(apparel.Apparel_json or {}).get("back_source_key", apparel.clean_key)
                     if preflight.view(style_library.get_entry(body.style_id) or {}) == "back" else apparel.clean_key],
        params=body.stored_params(exclude={"Apparel_id", "num_images"}),
        brand_model_id=body.brand_model_id,
        preset_snapshot={
            "garment_verification": proof,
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
        custom_prompt=custom if body.prompt_mode == "custom" else None,
        look={**body.look.model_dump(), "extras": list(dict.fromkeys(body.look.extras))},
        idempotency_key=idempotency_key,
        credits_held=cost,
        status="queued",
    )
    return await save_job(db, user, shoot, model=model)


async def save_job(db, user, shoot, model=None):
    cost, idempotency_key = shoot.credits_held, shoot.idempotency_key
    db.add(shoot)
    try:
        await db.flush()
        # hold + shoot + outputs commit together, or not at all
        await db.run_sync(lambda s: ledger.hold_for_shoot(s, user.workspace_id, shoot.id, cost))
        if model is not None:
            await db.run_sync(lambda s: identity_store.bind_shoot(s, shoot.id, model=model,
                                                                  reference_id=shoot.params["style_id"]))  # fmt: skip
        db.add_all(
            [Output(workspace_id=user.workspace_id, shoot_id=shoot.id, position=i) for i in range(shoot.num_images)]
        )
        await db.run_sync(lambda s: _add_run_job(s, shoot))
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

    await run_in_threadpool(_enqueue_shoot, shoot)
    return await shoot_out(db, shoot)


@router.get("/shoots", response_model=list[ShootOut])
async def list_shoots(
    user: CurrentUser = Depends(current_user),
    db: AsyncSession = Depends(get_db),
    before: datetime | None = Query(default=None),
    limit: int = Query(default=20, le=100),
):
    q = select(Shoot).where(Shoot.workspace_id == user.workspace_id)
    if before:
        q = q.where(Shoot.created_at < before)
    rows = (await db.scalars(q.order_by(Shoot.created_at.desc()).limit(limit))).all()
    return [await shoot_out(db, s) for s in rows]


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
    await db.rollback()  # authorization was read-only; the event stream may stay open for ten minutes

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
    user: CurrentUser = Depends(allowed("credit_consumption")),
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
    _require_accepted(out)  # before any charge: a blocked image is never captured
    cost = output_credits.per_image_cost(shoot.preset_snapshot)
    await db.run_sync(lambda s: output_credits.capture_kept(s, user.workspace_id, shoot.id, out.id, cost))
    out.kept_at = datetime.now(UTC)
    from app.learning.runtime import record_implicit

    await db.run_sync(lambda session: record_implicit(session, shoot, out, "keep"))
    await db.run_sync(lambda session: capture_output(session, out.id, "customer_saved"))
    await db.commit()
    _enqueue_clean(out.id)  # after the commit, so keeping stays instant; the sweep re-enqueues if this is lost
    if not out.display_key:  # made before previews existed: build its clean display copy now (one resize)
        try:
            await run_in_threadpool(previews.ensure, out.id)
            await db.refresh(out)
        except Exception:
            log.warning("could not build display copy for %s", out.id, exc_info=True)
    return output_out(out)


def _require_accepted(out: Output) -> None:
    """Shared QAVerdict contract (app.contracts.quality): a mandatory FAIL or UNKNOWN blocks keep and download."""
    decision = acceptance(out)
    if not decision.accepted:
        raise AppError(
            "qa_blocked",
            "This image did not pass the required quality checks, so it can't be kept or downloaded",
            409,
            {"summary": decision.summary, "checks": [c.name for c in decision.blocking]},
        )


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
    apparel = await db.get(Apparel, shoot.Apparel_id) if shoot.Apparel_id else None
    return f"{_slug(apparel.name if apparel else None, 'apparel')}_{_slug(shoot.preset_snapshot.get('slug'), 'shoot')}"


async def _clean_key(out: Output) -> str:
    """The clean copy's key, cleaning synchronously if it is missing. 503 when that fails - no raw fallback."""
    if out.clean_status == "clean" and out.clean_key:
        return out.clean_key
    try:
        return await asyncio.to_thread(cleaning.clean_now, out.id)
    except CleanerError as exc:
        raise AppError("cleaning_failed", "Could not remove the image's metadata; try again in a moment", 503) from exc


def _jpeg_export_key(png_clean_key: str) -> str:
    return os.path.splitext(png_clean_key)[0] + ".jpg"


async def _clean_jpeg_key(out: Output) -> str:
    """The clean JPEG export's key, built once and stored next to the clean PNG: one q95 4:4:4 encode of the lossless
    master (app.ai.export), then through the cleaner like every download (metadata stripped, AI label added)."""
    key = _jpeg_export_key(await _clean_key(out))
    if await run_in_threadpool(storage.head, key) is not None:
        return key

    def build() -> None:
        jpeg = export.jpeg_export(storage.get_bytes(out.image_key))
        storage.put_bytes(key, cleaning.clean_image(jpeg, "output.jpg"), "image/jpeg")  # same cleaner as the PNG

    try:
        await run_in_threadpool(build)
    except export.NotLossless as exc:  # never a JPEG of a JPEG: the PNG download is the faithful copy
        raise AppError("jpeg_unavailable", "This image can only be downloaded as PNG", 409) from exc
    except CleanerError as exc:
        raise AppError("cleaning_failed", "Could not remove the image's metadata; try again in a moment", 503) from exc
    return key


def _attachment(filename: str) -> dict:
    return {"Content-Disposition": f'attachment; filename="{filename}"', "Cache-Control": "private, no-store"}


@router.get("/shoots/{shoot_id}/outputs/{output_id}/download")
async def download_output(
    shoot_id: uuid.UUID,
    output_id: uuid.UUID,
    user: CurrentUser = Depends(allowed("downloads")),
    db: AsyncSession = Depends(get_db),
    format: Literal["png", "jpeg"] = Query("png"),
):
    """Stream the metadata-free copy of a kept image. Never serves the raw generated file.
    png (default): the lossless master at full size. jpeg: one q95 4:4:4 encode of it, same size (app.ai.export)."""
    shoot = await get_shoot(db, user, shoot_id)  # 404 for other workspaces
    out = await db.scalar(select(Output).where(Output.id == output_id, Output.shoot_id == shoot.id))
    if not out:
        raise not_found("Output")
    if out.kept_at is None:
        raise AppError("not_kept", "Keep this image to download it", 403)
    await subscriptions.require(db, user, "downloads", creating=False)
    _require_accepted(out)  # a later re-check can block an image that was kept earlier
    await rate_limit(f"download:{user.workspace_id}", 120)
    filename = f"{await _download_base(db, shoot)}_{out.position + 1}"
    await db.run_sync(lambda session: capture_output(session, out.id, "download_requested"))
    await db.commit()  # record the request, not a completed transfer; release before storage calls
    key = await (_clean_jpeg_key(out) if format == "jpeg" else _clean_key(out))
    obj = await run_in_threadpool(storage.internal.get_object, Bucket=settings.s3_bucket, Key=key)
    ext = os.path.splitext(key)[1] or ".png"
    headers = _attachment(f"{filename}{ext}")
    if obj.get("ContentLength") is not None:
        headers["Content-Length"] = str(obj["ContentLength"])
    return StreamingResponse(
        obj["Body"].iter_chunks(64 * 1024), media_type=obj.get("ContentType") or "image/png", headers=headers
    )


@router.post("/shoots/{shoot_id}/download-zip")
async def download_zip(
    shoot_id: uuid.UUID, user: CurrentUser = Depends(allowed("downloads")), db: AsyncSession = Depends(get_db)
):
    """Zip of the metadata-free copies of every kept image (missing copies are cleaned first)."""
    await subscriptions.require(db, user, "downloads", creating=False)
    shoot = await get_shoot(db, user, shoot_id)
    kept = (
        await db.scalars(
            select(Output).where(Output.shoot_id == shoot.id, Output.kept_at.is_not(None)).order_by(Output.position)
        )
    ).all()
    if not kept:
        raise AppError("nothing_kept", "Keep at least one image to download", 409)
    for o in kept:
        _require_accepted(o)
    await rate_limit(f"download:{user.workspace_id}", 120)
    base = await _download_base(db, shoot)
    for image in kept:
        await db.run_sync(lambda session, oid=image.id: capture_output(session, oid, "download_requested"))
    await db.commit()  # requests are operational events; no completed-transfer claim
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
    user: CurrentUser = Depends(allowed("image_generation", "credit_consumption")),
    db: AsyncSession = Depends(get_db),
):
    """Regenerate one image. Free up to MAX_FREE_REDOS_PER_OUTPUT; the reason is stored as a labelled failure."""
    shoot, out = await _get_output_locked(db, user, shoot_id, output_id)
    await subscriptions.require(db, user, "gallery")  # a new image: only while the trial runs
    if shoot.tool in RETIRED_TOOLS:
        raise AppError("tool_retired", "This image tool is no longer available", 410)
    if shoot.Apparel_id:
        garment = await db.get(Apparel, shoot.Apparel_id)
        proof = await run_in_threadpool(require_verified, garment, user.user_id)
        if shoot.preset_snapshot.get("garment_verification") != proof:
            raise AppError("garment_changed", "Verify this garment and create a new shoot", 409)
    if shoot.finalized_at is not None:
        raise AppError("shoot_finalised", "This shoot is finalised", 409)
    if out.kept_at is not None:
        raise AppError("already_kept", "Kept images cannot be regenerated", 409)
    if out.status not in ("ready", "needs_review", "failed"):
        raise AppError("output_busy", "This image is still being generated", 409)
    if is_identity(shoot.params):
        chosen = await db.run_sync(lambda s: identity_store.selection(s, shoot.id))
        if chosen is None or chosen.authorization_status != "authorized":
            raise AppError("model_unavailable", "This model is no longer available for new images", 409)
    if out.redo_count >= settings.max_free_redos_per_output:
        raise AppError("redo_limit", "No free redos left for this image", 402)
    await rate_limit(f"redo:{user.workspace_id}", settings.shoot_rate_limit_per_minute * 3)
    if not shoot.preset_snapshot.get("local"):
        await _check_spend_cap(db)
    from app.learning.runtime import record_implicit

    await db.run_sync(lambda session: record_implicit(session, shoot, out, "redo"))
    await db.run_sync(lambda session: capture_output(session, out.id, "regeneration_requested"))
    out.redo_count += 1
    out.redo_reasons = [
        *out.redo_reasons,
        {"reason": body.reason, "note": body.note, "previous_key": out.image_key, "at": datetime.now(UTC).isoformat()},
    ]
    out.status = "pending"
    from app.workers import outbox

    # One job per redo, committed with it (R2 outbox): a lost publish is retried by maintenance.dispatch_outbox
    redo_key = f"shoots.regenerate_output:{out.id}:{out.redo_count}"
    await db.run_sync(
        lambda s: outbox.add(
            s,
            job_type="shoots.regenerate_output",
            kwargs={"output_id": str(out.id)},
            queue="exports" if shoot.priority == "exports" else "realtime",
            logical_key=redo_key,
            workspace_id=user.workspace_id,
        )
    )
    await db.commit()
    await run_in_threadpool(outbox.nudge, redo_key)
    return output_out(out)


@router.post("/shoots/{shoot_id}/cancel", response_model=ShootOut)
async def cancel_shoot(
    shoot_id: uuid.UUID, user: CurrentUser = Depends(current_user), db: AsyncSession = Depends(get_db),
):
    """Fence unfinished outputs and release reservations; an in-flight provider call may still finish remotely."""
    shoot = await db.scalar(select(Shoot).where(
        Shoot.id == shoot_id, Shoot.workspace_id == user.workspace_id).with_for_update())
    if shoot is None:
        raise not_found("Shoot")
    if shoot.finalized_at is not None and shoot.error == "Cancelled by customer":
        return await shoot_out(db, shoot)
    if shoot.finalized_at is not None or shoot.status not in ("queued", "processing"):
        raise AppError("shoot_not_running", "This shoot has already finished", 409)
    ids = (await db.execute(text(
        "UPDATE outputs SET status='failed', updated_at=now(), "
        "qa_details=qa_details || '{\"error\":\"Cancelled by customer\"}'::jsonb, "
        "claim_owner=NULL, claimed_at=NULL, heartbeat_at=NULL, lease_expires_at=NULL "
        "WHERE shoot_id=:sid AND status IN ('pending','generating') RETURNING id"
    ), {"sid": shoot.id})).scalars().all()
    await db.run_sync(lambda session: output_credits.release_failed_in_shoot(session, shoot.id))
    for oid in ids:
        await db.run_sync(lambda session, output_id=oid: capture_output(
            session, output_id, "generation_cancelled", extra={"failure_code": "CUSTOMER_CANCELLED"}))
    await db.run_sync(lambda session: output_credits.release_unkept(
        session, user.workspace_id, shoot.id, note="customer cancelled"))
    usable = await db.scalar(select(func.count()).select_from(Output).where(
        Output.shoot_id == shoot.id, Output.status.in_(("ready", "needs_review"))))
    shoot.status = "done" if usable else "failed"
    shoot.error, shoot.finalized_at = "Cancelled by customer", datetime.now(UTC)
    await db.commit()
    return await shoot_out(db, shoot)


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
        await db.run_sync(lambda s: output_credits.release_unkept(s, user.workspace_id, shoot.id))
        await db.execute(update(Shoot).where(Shoot.id == shoot.id).values(finalized_at=func.now()))
        await db.commit()
        await db.refresh(shoot)
    return await shoot_out(db, shoot)


class JobIn(BaseModel, extra="forbid"):
    garment_id: uuid.UUID | None = None
    source_keys: list[str] = Field(default_factory=list, max_length=1)
    source_output_id: uuid.UUID | None = None
    params: dict = Field(default_factory=dict)
    num_images: int = Field(1, ge=1)


def get_tool(tool):
    if tool not in registry:
        raise not_found("Tool")
    return registry[tool]()


@router.get("/tools")
async def list_tools(user: CurrentUser = Depends(current_user)):
    return [
        dict(
            name=t.name,
            label=t.label,
            credits_per_image=t.credits_per_image,
            max_images=t.max_images,
            needs_garment=t.needs_garment,
            needs_source_photo=t.needs_source_photo,
            accepts_garment=t.accepts_garment,
            params=t.Params.model_json_schema(),
        )
        for t in registry.values()
        if t.name not in RETIRED_TOOLS
    ]


@router.get("/tools/{tool}/jobs")
async def tool_history(
    tool: str,
    cursor: uuid.UUID | None = None,
    limit: int = Query(10, ge=1, le=50),
    user: CurrentUser = Depends(current_user),
    db: AsyncSession = Depends(get_db),
):
    from sqlalchemy import tuple_

    get_tool(tool)
    name = "photoshoot" if tool == "ai_model_tryon" else tool
    q = select(Shoot).where(Shoot.workspace_id == user.workspace_id, Shoot.tool == name)
    if cursor:
        last = await get_shoot(db, user, cursor)
        q = q.where(tuple_(Shoot.created_at, Shoot.id) < (last.created_at, last.id))
    rows = (await db.scalars(q.order_by(Shoot.created_at.desc(), Shoot.id.desc()).limit(limit + 1))).all()
    return {
        "items": [await shoot_out(db, s) for s in rows[:limit]],
        "next_cursor": rows[limit - 1].id if len(rows) > limit else None,
    }


def clean_upload(key, ws, moderate):
    if not key.startswith(f"ws/{ws}/uploads/") or ".." in key:
        raise AppError("forbidden_key", "Invalid workspace upload", 403)
    meta = storage.head(key)
    if not meta or meta["ContentLength"] > settings.max_upload_bytes:
        raise AppError("invalid_upload", "Upload missing or too large", 422)
    try:
        png, img = imaging.reencode(storage.get_bytes(key))
        quality = imaging.input_quality(img)
    except Exception as exc:
        raise AppError("invalid_image", "Cannot read this image", 422) from exc
    if moderate and not settings.use_mock_ai:
        from app.ai.providers.base import ProviderError
        from app.ai.providers.openai_provider import moderate_image

        try:
            if moderate_image(png)["flagged"]:
                raise AppError("image_blocked", "Image failed moderation", 422)
        except ProviderError as exc:
            raise AppError("moderation_unavailable", "Try again later", 503) from exc
    dest = f"ws/{ws}/inputs/{uuid.uuid4()}.png"
    storage.put_bytes(dest, png)
    return dest, quality["issues"] + quality["warnings"]


@router.post("/tools/{tool}/jobs", response_model=ShootOut, status_code=201)
async def start_job(
    tool: str,
    body: JobIn,
    key: str = Header(..., alias="Idempotency-Key", min_length=8, max_length=200),
    user: CurrentUser = Depends(allowed("image_editing", "credit_consumption")),
    db: AsyncSession = Depends(get_db),
):
    engine = get_tool(tool)
    ws = user.workspace_id
    previous = await db.scalar(select(Shoot).where(Shoot.workspace_id == ws, Shoot.idempotency_key == key))
    if previous:
        return await shoot_out(db, previous)
    if tool in RETIRED_TOOLS:
        raise AppError("tool_retired", "This image tool is no longer available", 410)
    if body.num_images > engine.max_images:
        raise AppError("too_many_images", "Image limit exceeded", 422)
    if (body.source_keys and body.source_output_id) or (
        engine.needs_garment and (not body.garment_id or body.source_output_id or body.source_keys)
    ):
        raise AppError("invalid_source", "Choose one valid input", 422)
    if any(k in body.params for k in LEGACY_REFERENCE_KEYS) or body.params.get("prompt_mode") == "reference":
        raise AppError("reference_mode_removed", REFERENCE_MODE_REMOVED, 400)
    try:
        p = engine.Params.model_validate(body.params)
    except ValidationError as exc:
        raise AppError("invalid_params", exc.errors()[0]["msg"], 422) from exc
    if tool == "ai_model_tryon":
        return await create_shoot(
            ShootIn(Apparel_id=body.garment_id, num_images=body.num_images, **p.model_dump()), key, user, db
        )
    await subscriptions.require(db, user, "tools", tool=tool)
    await rate_limit(f"shoots:{ws}", settings.shoot_rate_limit_per_minute)
    if not engine.local:
        await _check_spend_cap(db)
    source = list(body.source_keys)
    source_output_id = None
    garment_id = body.garment_id
    if body.source_output_id:
        out = await db.get(Output, body.source_output_id)
        if not out or out.workspace_id != ws or not out.image_key or out.status not in ("ready", "needs_review"):
            raise not_found("Output")
        source = [out.image_key]  # read by the worker only; the browser sees the output's preview (_source_url)
        source_output_id = str(out.id)
        garment_id = garment_id or (await get_shoot(db, user, out.shoot_id)).Apparel_id
    garment = await db.get(Apparel, garment_id) if garment_id else None
    if garment_id and (not garment or garment.workspace_id != ws):
        raise not_found("Garment")
    proof = await run_in_threadpool(require_verified, garment, user.user_id) if garment else None
    if garment and not source and (engine.needs_garment or engine.accepts_garment):
        source = [garment.clean_key]
    brand = getattr(p, "brand_model_id", None)
    if brand:
        bm = await db.get(BrandModel, brand)
        if not bm or (bm.workspace_id != ws and not bm.is_house):
            raise not_found("Brand model")
    preset = await db.scalar(select(Preset).where(Preset.slug == "studio-white"))
    if not preset:
        raise not_found("Studio preset")
    snapshot = dict(
        slug=tool,
        name=engine.label,
        credits_per_image=engine.credits_per_image,
        category=garment.category if garment else None,
        uploaded=bool(body.source_keys),
        warnings=[],
        local=engine.local,
        source_output_id=source_output_id,
        garment_verification=proof,
    )
    shoot = Shoot(
        tool=tool,
        workspace_id=ws,
        Apparel_id=garment_id,
        preset_id=preset.id,
        brand_model_id=brand,
        preset_snapshot=snapshot,
        params=p.model_dump(mode="json"),
        num_images=body.num_images,
        source_keys=source,
        idempotency_key=key,
        credits_held=engine.credits_per_image * body.num_images,
        priority="exports" if tool == "remove_background" else "realtime",
    )
    engine.validate(shoot, p)
    await db.commit()  # reads only so far (shoot is not added yet): no connection held during moderation and storage
    if getattr(p, "custom_scene", None):
        await _moderate_text(p.custom_scene)
    if body.source_keys:
        source[0], snapshot["warnings"] = await run_in_threadpool(
            clean_upload, source[0], ws, tool != "remove_background"
        )
    if garment and (getattr(p, "pose", None) == "back_view" or getattr(p, "angle", None) == "back"):
        if (garment.Apparel_json or {}).get("back_source_key"):
            back = garment.Apparel_json["back_source_key"]
            source.append(back)
            snapshot["back"] = True
    return await save_job(db, user, shoot)
