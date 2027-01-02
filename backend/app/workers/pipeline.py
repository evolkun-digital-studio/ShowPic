"""The shoot pipeline. Every state change is a compare-and-set, so a sweeper, a retry and a redelivered
task can never overwrite each other's work or charge twice."""

import logging
import random
import threading
import time
import uuid
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from functools import lru_cache

from sqlalchemy import DateTime, cast, column, func, select, text, update
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Session

from app import identity, locked
from app.ai import fingerprint, imaging, prompts, protection, qa, style_library
from app.ai.garment_analysis import ACTIVE, require_verified
from app.ai.providers.base import GenerationRequest, PermanentProviderError, ProviderError
from app.ai.router import route
from app.contracts.quality import REPORT_KEY, gate_for_output
from app.core import storage
from app.core.config import settings
from app.intelligence.events import capture_output
from app.core.redis import publish_shoot_event
from app.db.models import Apparel, BrandModel, ModelIdentity, Output, OutputAttempt, ProviderCall, Shoot
from app.db.session import sync_session
from app.identity import engine as identity_engine
from app.identity import store as identity_store
from app.locked import engine as locked_engine
from app.learning import corrections, outcomes
from app.locked import outfit as locked_outfit
from app.locked import prompt as locked_prompt
from app.modules.credits import output_credits
from app.workers import previews

log = logging.getLogger("pipeline")

# Output leases (R2, columns from migration 0014, not mapped in app.db.models yet: raw SQL / column()).
# A worker owns an output while its lease is fresh; a keeper thread renews it every OUTPUT_LEASE_SECONDS / 3 for as
# long as the process lives (including a long provider call). If the process dies the renewals stop, the lease
# expires and maintenance.sweep hands the output back (pending) to be generated again, at most MAX_LEASE_RECLAIMS
# times; then it fails and its credit is returned.
OUTPUT_LEASE_SECONDS = 120
MAX_LEASE_RECLAIMS = 2
_claim_owner = column("claim_owner", PG_UUID(as_uuid=True))
_CLEAR_LEASE = "claim_owner = NULL, claimed_at = NULL, heartbeat_at = NULL, lease_expires_at = NULL"


def release_connection(db: Session) -> None:
    """End the read transaction, so its connection goes back to the pool before slow work (storage, imaging, a
    provider) or before another session is opened. Objects already loaded stay usable (expire_on_commit=False) and a
    later query checks a connection out again. Call it only while no row lock is needed: it commits.
    Holding one connection while asking for a second is how a pool deadlocks against itself."""
    if db.new or db.dirty or db.deleted:
        raise RuntimeError("Cannot release a read connection with pending writes")
    db.commit()


# ---------------------------------------------------------------- claims and heartbeats
def claim_shoot(shoot_id: uuid.UUID) -> bool:
    """Atomically move queued -> processing (or take over a processing shoot whose heartbeat went stale)."""
    with sync_session() as db:
        row = db.execute(
            text("""
            UPDATE shoots SET status = 'processing', heartbeat_at = now(), attempts = attempts + 1, updated_at = now()
            WHERE id = :id AND (
                status = 'queued'
                OR (status = 'processing' AND heartbeat_at < now() - make_interval(mins => :mins))
            )
            RETURNING id
        """),
            {"id": shoot_id, "mins": settings.heartbeat_timeout_minutes},
        ).first()
    return row is not None


def heartbeat(shoot_id: uuid.UUID) -> None:
    with sync_session() as db:
        db.execute(
            text("UPDATE shoots SET heartbeat_at = now() WHERE id = :id AND status = 'processing'"), {"id": shoot_id}
        )


def claim_output(db: Session, output_id: uuid.UUID, owner: uuid.UUID | None = None) -> uuid.UUID | None:
    """pending -> generating under a fresh lease. Returns the lease owner (truthy), or None if not claimable."""
    owner = owner or uuid.uuid4()
    row = db.execute(
        text(
            "UPDATE outputs SET status = 'generating', updated_at = now(), claim_owner = :owner, claimed_at = now(), "
            "heartbeat_at = now(), lease_expires_at = now() + make_interval(secs => :lease) "
            "WHERE id = :id AND status = 'pending' RETURNING id"
        ),
        {"id": output_id, "owner": owner, "lease": OUTPUT_LEASE_SECONDS},
    ).first()
    return owner if row else None


def renew_lease(output_id: uuid.UUID, owner: uuid.UUID, shoot_id: uuid.UUID | None = None) -> bool:
    """Extend the lease while this owner still holds it; also keeps the shoot's heartbeat fresh."""
    with sync_session() as db:
        row = db.execute(
            text(
                "UPDATE outputs SET heartbeat_at = now(), lease_expires_at = now() + make_interval(secs => :lease) "
                "WHERE id = :id AND claim_owner = :owner AND status = 'generating' RETURNING id"
            ),
            {"id": output_id, "owner": owner, "lease": OUTPUT_LEASE_SECONDS},
        ).first()
        if row and shoot_id:
            db.execute(
                text("UPDATE shoots SET heartbeat_at = now() WHERE id = :id AND status = 'processing'"),
                {"id": shoot_id},
            )
    return row is not None


@contextmanager
def lease_keeper(
    output_id: uuid.UUID, owner: uuid.UUID, shoot_id: uuid.UUID | None = None, interval: float | None = None
):
    """Renew the lease in a background thread for the duration of the block. Renewal stops when the lease is lost
    (reclaimed by the sweeper): the owner's final write is then fenced out (see generate_output)."""
    stop = threading.Event()
    every = interval if interval is not None else OUTPUT_LEASE_SECONDS / 3

    def run():
        while not stop.wait(every):
            try:
                if not renew_lease(output_id, owner, shoot_id):
                    return
            except Exception:  # a DB blip: try again next tick; the lease has 3 ticks of slack
                log.warning("lease renewal failed for %s", output_id, exc_info=True)

    t = threading.Thread(target=run, name=f"lease-{str(output_id)[:8]}", daemon=True)
    t.start()
    try:
        yield
    finally:
        stop.set()
        t.join(timeout=5)


def requeue_shoot(shoot_id: uuid.UUID) -> None:
    """Before a Celery retry: hand the shoot back so the retried task can claim it again."""
    with sync_session() as db:
        db.execute(
            text("UPDATE shoots SET status = 'queued' WHERE id = :id AND status = 'processing'"), {"id": shoot_id}
        )
        db.execute(
            text(
                f"UPDATE outputs SET status = 'pending', {_CLEAR_LEASE} WHERE shoot_id = :id AND status = 'generating'"
            ),
            {"id": shoot_id},
        )


def emit(shoot_id, **event) -> None:
    publish_shoot_event(shoot_id, {"shoot_id": str(shoot_id), **event})


# ---------------------------------------------------------------- Apparel analysis
class BackPhotoRejected(Exception):
    """The back photo cannot be used; the message is the input_quality issue."""


def back_view_fields(source_key: str) -> dict:
    """Clean and moderate a garment's back photo, store the clean copy, and return the garment_json fields that
    unlock back-view references. Shared by the analysis and app.scripts.backfill_back_views."""
    raw = storage.get_bytes(source_key)
    try:
        back_png, _ = imaging.reencode(raw)
    except Exception as exc:  # not a decodable image
        raise BackPhotoRejected("unreadable_image") from exc
    if not settings.use_mock_ai:
        from app.ai.providers.openai_provider import moderate_image

        if moderate_image(back_png)["flagged"]:
            raise BackPhotoRejected("moderation")
    back_key = source_key.rsplit(".", 1)[0] + "-clean.png"
    storage.put_bytes(back_key, back_png)
    return {"view": "back", "back_source_key": back_key}


def analyse_Apparel(Apparel_id: uuid.UUID) -> None:
    from app.workers.garment_analysis import analyse
    analyse(Apparel_id)


ANALYSIS_UNAVAILABLE = "analysis_unavailable"  # the check itself failed (provider down, expired key): not the photo
ANALYSIS_TIMEOUT = timedelta(minutes=10)


def fail_Apparel_analysis(Apparel_id: uuid.UUID, reason: str) -> bool:
    """Fail closed if a task could not start or a scan timed out. Never publish provider errors to customers."""
    with sync_session() as db:
        res = db.execute(
            update(Apparel)
            .where(Apparel.id == Apparel_id, Apparel.status.in_(ACTIVE))
            .values(
                status="FAILED",
                input_quality={"ok": False, "issues": [ANALYSIS_UNAVAILABLE]},
            )
            .execution_options(synchronize_session=False)
        )
    if res.rowcount:
        log.warning("analysis of %s failed: %s", Apparel_id, reason)
    return bool(res.rowcount)


def stuck_Apparels() -> list[uuid.UUID]:
    """Uploads still 'analysing' after ANALYSIS_TIMEOUT: the task was lost or crashed."""
    cutoff = datetime.now(UTC) - ANALYSIS_TIMEOUT
    with sync_session() as db:
        return list(
            db.scalars(
                select(Apparel.id).where(Apparel.status.in_(ACTIVE), func.coalesce(
                    cast(Apparel.Apparel_json["stage_changed_at"].astext, DateTime(timezone=True)),
                    Apparel.created_at) < cutoff)
            ).all()
        )


# ---------------------------------------------------------------- generation
def _spend_today(db: Session) -> float:
    today = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    return float(
        db.scalar(select(func.coalesce(func.sum(ProviderCall.cost_usd), 0)).where(ProviderCall.created_at >= today))
    )


def _record_call(db: Session, shoot: Shoot, task: str, provider: str, model: str, result=None, error=None) -> None:
    db.add(
        ProviderCall(
            workspace_id=shoot.workspace_id,
            shoot_id=shoot.id,
            task=task,
            provider=provider,
            model=model,
            tokens_in=getattr(result, "tokens_in", 0),
            tokens_out=getattr(result, "tokens_out", 0),
            cost_usd=getattr(result, "cost_usd", 0),
            latency_ms=getattr(result, "latency_ms", 0),
            success=error is None,
            error=error,
        )
    )


def _generate_with_fallback(shoot: Shoot, req: GenerationRequest, on_partial=None):
    """Try each (provider, model) on the route. Temporary errors move to the next; the last one is raised.
    The preview route uses settings.image_quality_preview; the final route keeps the request's quality.
    With on_partial and req.partial_images > 0 the provider streams partial frames to it."""
    last_exc: Exception | None = None
    route_name = shoot.preset_snapshot.get("model_route") or "final"
    if route_name == "preview":
        req.quality = settings.image_quality_preview
    for provider, model in route(route_name):
        req.model = model
        try:
            result = provider.generate_stream(req, on_partial) if on_partial else provider.generate(req)
            with sync_session() as db:
                _record_call(db, shoot, "generate", provider.name, model, result)
            return result
        except ProviderError as exc:
            last_exc = exc
            with sync_session() as db:
                _record_call(db, shoot, "generate", provider.name, model, error=str(exc)[:500])
            log.warning("provider %s/%s failed: %s", provider.name, model, exc)
    raise last_exc or ProviderError("no provider available")


def qa_status(score: float) -> str:
    """QA alone never discards an image: below the pass threshold it is shown as "needs_review" (check closely).
    "failed" is reserved for generation/provider errors."""
    return "ready" if score >= settings.qa_pass_threshold else "needs_review"


def qa_details(report: dict, **extra) -> dict:
    details = {k: v for k, v in report.items() if k != "signature"} | extra
    if report["score"] < settings.qa_review_threshold:
        details["low_confidence"] = True  # the UI warns: compare colour and logo before keeping
    return details


def Apparel_reference_signature(Apparel_png: bytes) -> list[float]:
    """Lightness-independent a*b* signature of the product photo (its plain background suits Apparel_mask).
    Computed on demand so it always matches qa.score's output signature, also for older Apparels."""
    return imaging.ab_signature(imaging.load(Apparel_png))


@lru_cache(maxsize=16)
def apparel_inputs(clean_key: str) -> tuple[bytes, list[float]]:
    """The garment's clean PNG and its QA reference signature, cached per worker process: every image of a shoot
    (and every redo) uses the same ones. clean_key never changes content (re-analysis re-encodes the same upload)."""
    png = storage.get_bytes(clean_key)
    return png, Apparel_reference_signature(png)


def previous_version(output, room: bool) -> tuple[bytes, str] | None:
    """The image a redo replaces, prepared like every other input: something to compare against, never to edit."""
    if not (settings.feedback_send_previous and room and output.redo_count and output.image_key):
        return None
    try:
        return imaging.provider_image(
            storage.get_bytes(output.image_key), settings.provider_input_max_side, settings.provider_reference_format
        )
    except Exception:  # the correction still works without it
        log.warning("previous version of %s not available", output.id, exc_info=True)
        return None


MAX_INPUT_IMAGES = 8  # product + brand model photos + style reference sent to the provider
MAX_BRAND_MODEL_REFS = 3  # upper bound; settings.max_brand_model_refs picks how many are sent


def garment_input_key(apparel, entry: dict | None) -> str:
    """Only a back-view generation receives the back image; fronts keep the original product input."""
    from app.locked.preflight import view
    meta = apparel.Apparel_json or {}
    return meta.get("back_source_key", apparel.clean_key) if entry and view(entry) == "back" else apparel.clean_key


@lru_cache(maxsize=64)
def brand_model_ref(key: str) -> bytes:
    """A brand-model photo as PNG, cached per worker process (every image and redo of a shoot sends the same ones)."""
    return imaging.to_png(imaging.load(storage.get_bytes(key)))


@lru_cache(maxsize=64)
def sent_image(data: bytes, max_side: int, fmt: str) -> tuple[bytes, str]:
    """imaging.provider_image, cached: the product, library and brand-model bytes are cached objects themselves,
    so one shoot converts each input once."""
    return imaging.provider_image(data, max_side, fmt)


def quality_for(shoot: Shoot) -> str:
    """Final-route quality per priority (realtime: IMAGE_QUALITY, batch / exports: IMAGE_QUALITY_BATCH)."""
    return settings.image_quality if shoot.priority == "realtime" else settings.image_quality_batch


def style_seed(shoot_id: uuid.UUID, position: int) -> int:
    """Stable per image: neighbouring images of one shoot walk through different library entries."""
    return shoot_id.int % 2**31 + position


def choose_style(
    shoot: Shoot, output: Output, preset: dict, garment_meta: dict | None, gender: str | None = None
) -> dict | None:
    """The library entry for this image. A redo reuses the entry stored in the output's generation_meta.
    gender (the resolved look's) only biases a free pick: a reference whose subject already matches needs no
    pose adaptation. An entry the customer chose, or one a redo inherits, is used whatever its subject."""
    entry = style_library.get_entry((output.generation_meta or {}).get("style_reference"))
    if entry:
        return entry
    chosen = (shoot.params or {}).get("style_id")
    if chosen == "none":  # the customer picked a plain preset scene (e.g. white studio): no library photo
        return None
    return style_library.get_entry(chosen) or style_library.pick_reference(
        preset, garment_meta, style_seed(shoot.id, output.position), gender=gender
    )


def provider_inputs(brand_model_pngs: list[bytes], style_entry: dict | None):
    """Fixed order after the product: brand model photos, then the style library photo, capped so the product
    plus these is at most MAX_INPUT_IMAGES. Returns (pngs, labels incl. PRODUCT)."""
    labels = [prompts.PRODUCT]
    pngs: list[bytes] = []
    for png in brand_model_pngs[: min(settings.max_brand_model_refs, MAX_BRAND_MODEL_REFS, MAX_INPUT_IMAGES - 2)]:
        pngs.append(png)
        labels.append(prompts.BRAND_MODEL)
    if style_entry and len(labels) < MAX_INPUT_IMAGES:
        pngs.append(style_library.library_png(style_entry))
        labels.append(prompts.STYLE_REFERENCE)
    return pngs, labels


def image_size(png: bytes) -> list[int] | None:
    """[width, height] from the image header (no full decode); None if unreadable."""
    import io

    from PIL import Image

    try:
        with Image.open(io.BytesIO(png)) as im:
            return list(im.size)
    except Exception:
        return None


def record_attempt(
    db: Session, output_id: uuid.UUID, *, redo_count: int, redo_reasons: list, **fields
) -> OutputAttempt:
    """Append this generation to output_attempts. The attempt it replaces (if any) becomes 'replaced_by_redo' with
    the reason of the latest redo. Call inside the transaction that wrote outputs.image_key: that UPDATE holds the
    output's row lock, so attempt numbers cannot race."""
    last = redo_reasons[-1] if redo_count and redo_reasons else None
    reason = last.get("reason") if isinstance(last, dict) else None
    db.execute(
        update(OutputAttempt)
        .where(OutputAttempt.output_id == output_id, OutputAttempt.outcome == "current")
        .values(outcome="replaced_by_redo", redo_reason=reason)
        .execution_options(synchronize_session=False)
    )
    last_no = db.scalar(
        select(func.coalesce(func.max(OutputAttempt.attempt_no), 0)).where(OutputAttempt.output_id == output_id)
    )
    attempt = OutputAttempt(output_id=output_id, attempt_no=last_no + 1, outcome="current", **fields)
    db.add(attempt)
    db.flush()
    return attempt


def generate_output(shoot_id: uuid.UUID, output_id: uuid.UUID, lease_owner: uuid.UUID | None = None) -> str:
    """Generate one image, QA it, retry once (new nonce) if it scores below QA_RETRY_THRESHOLD. Returns the final
    output status.
    Caller must already have claimed the output (status 'generating'). With lease_owner, every write is fenced on
    it: a worker whose lease was reclaimed (it looked dead) cannot overwrite the new owner's result.
    Redo goes through here too, so it reuses the shoot's mode and the same style library entry."""
    task_started = time.perf_counter()
    style_entry = None
    style_png = None  # the STYLE REFERENCE bytes sent, for qa.style_match
    style_pose_mode = None  # "exact" / "adapted" once a library photo is used (prompts.pose_mode)
    resolved_look = None  # photoshoots: the look used for this image (dataset bias report)
    copy_look = False
    subject_source = None  # photoshoots under match: who set each subject field (prompts.subject_source)
    locked_plan = None  # reference-locked photoshoots (app.locked): the edit of the chosen library photograph
    locked_meta: dict[int, dict] = {}  # per try: the composite's hashes and changed-pixel report
    identity_plan = None  # Shoot Option 2 (app.identity): the selected model placed in the chosen photograph
    outfit_plan = None
    prompt_strategy_version = prompts.PROMPT_VERSION
    with sync_session() as db:
        shoot = db.get(Shoot, shoot_id)
        if shoot.Apparel_id:
            garment = db.get(Apparel, shoot.Apparel_id)
            try:
                proof = require_verified(garment)
                if shoot.preset_snapshot.get("garment_verification") != proof:
                    raise ValueError("Garment verification changed; create a new shoot")
            except Exception as exc:
                raise PermanentProviderError("garment_not_verified: scan the source image again") from exc
        from app.ai.tools import registry

        engine = registry[shoot.tool]() if shoot.tool != "photoshoot" else None
        if engine:
            import io

            from PIL import Image

            output = db.get(Output, output_id)
            model = db.get(BrandModel, shoot.brand_model_id) if shoot.brand_model_id else None
            if not engine.local and _spend_today(db) >= settings.daily_ai_spend_cap_usd:
                raise PermanentProviderError("daily AI spend cap reached")
            release_connection(db)
            params = engine.Params.model_validate(shoot.params)
            engine.position = output.position
            engine.category = shoot.preset_snapshot.get("category")
            engine.png = storage.get_bytes(shoot.source_keys[0])
            engine.refs = [storage.get_bytes(k) for k in shoot.source_keys[1:]]
            if model:
                engine.refs.extend(imaging.reencode(storage.get_bytes(k))[0] for k in model.reference_keys[:3])
                engine.attributes = model.attributes
            engine.style = None
            if not engine.local and engine.wants_style(params):
                style_entry = choose_style(shoot, output, {}, None)
                style_png = style_library.library_png(style_entry)
                engine.refs.append(style_png)
                engine.style = {"guide": style_library.style_guide(), "entry": style_entry,
                                "image": len(engine.refs) + 1}  # fmt: skip
            image_labels, refs_used = ["source"], shoot.source_keys[1:]
            input_sizes = [image_size(engine.png), *(image_size(r) for r in engine.refs)]
            input_bytes = len(engine.png) + sum(len(r) for r in engine.refs)
            input_prep_ms = None  # tools fetch their inputs in the block above, mixed with other work
            previous_preview = output.preview_key
            style_strength = None
        elif identity.is_identity(shoot.params):
            apparel = db.get(Apparel, shoot.Apparel_id)
            if _spend_today(db) >= settings.daily_ai_spend_cap_usd:
                raise PermanentProviderError("daily AI spend cap reached")
            output = db.get(Output, output_id)
            chosen = identity_store.selection(db, shoot_id)
            if chosen is None:  # never generate somebody else instead
                raise PermanentProviderError("identity_missing: this shoot has no selected model")
            if chosen.authorization_status != "authorized":
                raise PermanentProviderError("This model is no longer available")
            head_rows = identity_store.heads(db, chosen.model_id, chosen.version)
            collection = db.scalar(select(ModelIdentity.collection).where(ModelIdentity.id == chosen.model_id))
            release_connection(db)
            prep_started = time.perf_counter()
            previous_preview = output.preview_key
            style_entry = style_library.get_entry(chosen.reference_image_id)
            Apparel_png, g_sig = apparel_inputs(garment_input_key(apparel, style_entry))
            model_images = [
                identity_engine.ModelImage(h.viewing_angle, h.quality, h.sha256, storage.get_bytes(h.storage_key))
                for h in head_rows
            ]
            try:
                identity_plan = identity_engine.plan(
                    style_entry, collection, apparel.category, apparel.Apparel_json, Apparel_png, model_images
                )
            except identity_engine.IdentityRefused as exc:
                raise PermanentProviderError(str(exc)) from exc
            identity_expected = {
                "expected_master_png": style_library.library_png((shoot.params or {}).get("style_id")),
                "expected_garment_png": apparel_inputs(shoot.source_keys[0])[0] if shoot.source_keys else b"",
                "expected_model_shas": {h.sha256 for h in head_rows},
            }
            sent_product, _ = sent_image(Apparel_png, settings.provider_product_max_side, "png")
            sent_refs = [(m.png, "image/png") for m in identity_plan.model_images]
            image_labels = identity_plan.labels
            input_sizes = [image_size(b) for b in (identity_plan.base_png, sent_product, *(b for b, _ in sent_refs))]
            input_bytes = len(identity_plan.base_png) + len(sent_product) + sum(len(b) for b, _ in sent_refs)
            input_prep_ms = int((time.perf_counter() - prep_started) * 1000)
            prompt = identity_plan.prompt
            refs_used = []
            style_strength = None
            g_json, g_category = apparel.Apparel_json, apparel.category
            preset_kind = shoot.preset_snapshot.get("kind", "studio")
        elif locked.is_locked(shoot.params):
            # Reference-locked: the chosen library photograph itself is edited and only the garment changes. The
            # look, camera, light, copy_look, brand model and custom text stored on the shoot are never read here,
            # so no legacy default can override the photograph.
            apparel = db.get(Apparel, shoot.Apparel_id)
            try:  # top + bottom (app.locked.outfit): None for a single garment
                bottom = locked_outfit.bottom_for(db, shoot)
            except locked_engine.LockedRefused as exc:
                raise PermanentProviderError(str(exc)) from exc
            if _spend_today(db) >= settings.daily_ai_spend_cap_usd:
                raise PermanentProviderError("daily AI spend cap reached")
            output = db.get(Output, output_id)
            release_connection(db)
            prep_started = time.perf_counter()
            previous_preview = output.preview_key
            chosen_id = (shoot.params or {}).get("style_id")
            # a redo keeps the photo stored with the output; a new image uses the customer's choice, never a pick
            style_entry = style_library.get_entry((output.generation_meta or {}).get("style_reference"))
            style_entry = style_entry or style_library.get_entry(chosen_id)
            Apparel_png, g_sig = apparel_inputs(garment_input_key(apparel, style_entry))
            bottom_png = apparel_inputs(garment_input_key(bottom, style_entry))[0] if bottom else None
            try:
                locked_plan = (
                    locked_outfit.plan_pair(style_entry, apparel.category, apparel.Apparel_json, Apparel_png,
                                            bottom.category, bottom.Apparel_json, bottom_png)  # fmt: skip
                    if bottom else
                    locked_engine.plan(style_entry, apparel.category, apparel.Apparel_json, Apparel_png)
                )
            except locked_engine.LockedRefused as exc:
                raise PermanentProviderError(str(exc)) from exc
            # what the shoot was created with, read independently of the plan (QA: correct photo and garment)
            locked_expected = (
                style_library.library_png(chosen_id) if style_library.get_entry(chosen_id) else b"",
                apparel_inputs(shoot.source_keys[0])[0] if shoot.source_keys else b"",
            )
            sent_product, _ = sent_image(Apparel_png, settings.provider_product_max_side, "png")
            # the bottom, if any, is image 3 (the provider sends the library photo, the product, then references)
            sent_refs = [sent_image(bottom_png, settings.provider_product_max_side, "png")] if bottom else []
            image_labels = [locked_prompt.LIBRARY, locked_prompt.PRODUCT, *([locked_outfit.BOTTOM] if bottom else [])]
            input_sizes = [image_size(locked_plan.base_png), image_size(sent_product),
                           *(image_size(b) for b, _ in sent_refs)]  # fmt: skip
            input_bytes = len(locked_plan.base_png) + len(sent_product) + sum(len(b) for b, _ in sent_refs)
            input_prep_ms = int((time.perf_counter() - prep_started) * 1000)
            prompt = locked_plan.prompt
            refs_used = []
            style_strength = None  # no style directives: the photo itself is the image
            g_json, g_category = apparel.Apparel_json, apparel.category
            preset_kind = shoot.preset_snapshot.get("kind", "studio")
        else:
            apparel = db.get(Apparel, shoot.Apparel_id)
            bm = db.get(BrandModel, shoot.brand_model_id) if shoot.brand_model_id else None
            if _spend_today(db) >= settings.daily_ai_spend_cap_usd:
                raise PermanentProviderError("daily AI spend cap reached")
            output = db.get(Output, output_id)
            release_connection(db)
            prep_started = time.perf_counter()
            bm_pngs = [
                brand_model_ref(k)
                for k in (bm.reference_keys if bm else [])[: min(settings.max_brand_model_refs, MAX_BRAND_MODEL_REFS)]
            ]
            previous_preview = output.preview_key  # restored if a streamed partial replaced it and the try fails
            # Every on-model shoot is styled from one library photo; flat lays have no model, so none
            if shoot.preset_snapshot.get("kind") != "flatlay":
                # a brand model's own photos set the person, so their gender never steers the pick
                look_gender = None if bm else prompts.resolve_look(shoot.look, output.position)["gender"]
                style_entry = choose_style(
                    shoot, output, shoot.preset_snapshot, apparel.Apparel_json, gender=look_gender
                )
                if style_entry:
                    style_pose_mode = prompts.pose_mode(style_entry, look_gender)
            Apparel_png, g_sig = apparel_inputs(garment_input_key(apparel, style_entry))
            refs, image_labels = provider_inputs(bm_pngs, style_entry)
            style_png = refs[image_labels.index(prompts.STYLE_REFERENCE) - 1] if style_entry else None  # for QA
            # What is actually sent: product PNG and references at the configured sizes / format
            sent_product, _ = sent_image(Apparel_png, settings.provider_product_max_side, "png")
            sent_refs = [
                sent_image(r, settings.provider_input_max_side, settings.provider_reference_format) for r in refs
            ]
            input_sizes = [image_size(sent_product), *(image_size(b) for b, _ in sent_refs)]
            input_bytes = len(sent_product) + sum(len(b) for b, _ in sent_refs)
            input_prep_ms = int((time.perf_counter() - prep_started) * 1000)
            # Shoots made in the removed reference mode regenerate as realistic (their photos are no longer sent)
            mode = "custom" if shoot.prompt_mode == "custom" else "realistic"
            # missing (shoots made before style_strength) = loose: exactly the prompt those shoots had
            style_strength = prompts.style_strength_of(shoot.params)
            copy_look = bool((shoot.params or {}).get("copy_look"))  # missing (older shoots) = off
            prompt = prompts.build_prompt(
                shoot.preset_snapshot,
                apparel.Apparel_json,
                {"attributes": bm.attributes} if bm else None,
                mode=mode,
                custom_prompt=shoot.custom_prompt,
                position=output.position,
                look=shoot.look,
                image_labels=image_labels,
                style={"guide": style_library.style_guide(), "entry": style_entry} if style_entry else None,
                style_strength=style_strength,
                copy_look=copy_look,
            )
            # which subject field the reference drove and which the customer's pick (match only; dataset report)
            if style_entry and prompts.effective_style_strength(style_strength, mode) == "match":
                subject_source = prompts.subject_source(
                    style_entry,
                    prompts.resolve_look(shoot.look, output.position),
                    copy_look=copy_look,
                    brand_model=bm is not None,
                )
            resolved_look = prompts.resolve_look(
                shoot.look,
                output.position,
                brand_model=bm is not None,
                flat=shoot.preset_snapshot.get("kind") == "flatlay",
            )
            refs_used = []
            direction = prompts.direction_lines_for(
                prompts.effective_style_strength(style_strength, mode),
                shoot.params.get("camera"),
                shoot.params.get("light"),
                styled=style_entry is not None,
            )
            if direction:
                prompt += "\n" + "\n".join(direction)
            # flat lays in realistic mode get the realism rules here (build_prompt leaves them out)
            if style_strength == "loose":
                if prompts.LEGACY_REALISM_RULES not in prompt:
                    prompt += "\n" + prompts.LEGACY_REALISM_RULES
            elif prompts.ANATOMY_RULES not in prompt:
                prompt += "\n" + "\n".join(prompts.realism_rules(styled=style_entry is not None))
            prompt += "\nPRESERVE: " + registry["ai_model_tryon"].preserve
            g_json, g_category = apparel.Apparel_json, apparel.category
            preset_kind = shoot.preset_snapshot.get("kind", "studio")

    if shoot.tool == 'photoshoot' and settings.intelligence_enabled and (shoot.params or {}).get('auto_styling'):
        try:
            from app.intelligence.styling import build_for_shoot, prompt_lines
            with sync_session() as db:
                outfit_plan = build_for_shoot(db, shoot, garment)
            addition = prompt_lines(outfit_plan or {})
            if addition:
                prompt += '\n' + addition
        except Exception:
            log.warning('Optional styling unavailable; existing generation plan retained', exc_info=True)
            outfit_plan = {'status': 'unavailable'}

    if identity_plan:
        prompt_strategy_version = identity_plan.meta.get('prompt_version') or prompt_strategy_version
    elif locked_plan:
        prompt_strategy_version = locked_plan.meta.get('prompt_version') or prompt_strategy_version
    if outfit_plan and outfit_plan.get('status') == 'planned':
        prompt_strategy_version += '+' + outfit_plan['version']

    with sync_session() as db:
        position = db.scalar(select(Output.position).where(Output.id == output_id))
        ws_name, ws_owner = previews.workspace_identity(db, shoot.workspace_id)

    partial_keys: list[str] = []  # watermarked previews of streamed partial frames, deleted once the image lands
    first_visible_ms: int | None = None  # ms from `started` to the first partial frame the browser can show

    def on_partial(index: int, png: bytes) -> None:
        """Store one streamed frame as the output's watermarked preview, so the browser watches the image resolve."""
        nonlocal first_visible_ms
        key = storage.preview_key(shoot.workspace_id, shoot.id, position)
        storage.put_bytes(
            key, protection.render_preview(png, mark=protection.payload(output_id, ws_owner)), "image/jpeg"
        )
        with sync_session() as db:
            res = db.execute(
                update(Output)
                .where(Output.id == output_id, Output.status == "generating", *_fence(lease_owner))
                .values(preview_key=key, updated_at=func.now())
            )
        if res.rowcount != 1:  # swept or finished meanwhile: never point the row at a stale frame
            storage.delete_key(key)
            return
        partial_keys.append(key)
        if first_visible_ms is None:
            first_visible_ms = int((time.perf_counter() - started) * 1000)
        emit(shoot_id, type="output", output_id=str(output_id), status="generating", partial=index)

    def drop_partials(restore: bool) -> None:
        if restore and partial_keys:
            with sync_session() as db:
                db.execute(
                    update(Output)
                    .where(Output.id == output_id, Output.preview_key.in_(partial_keys))
                    .values(preview_key=previous_preview)
                )
        for key in partial_keys:
            try:
                storage.delete_key(key)
            except Exception:
                log.warning("could not delete partial preview %s", key)
        partial_keys.clear()

    edit = locked_plan or identity_plan  # both edit the library photograph itself
    best = None
    best_rank: tuple | None = None
    base_prompt = None if engine else prompt  # image tools build their own text
    corrected: dict[int, corrections.Applied] = {}  # per try: the prompt sent and the problems it addresses
    previous = None if engine else previous_version(output, 2 + len(sent_refs) < MAX_INPUT_IMAGES)
    tries: list[dict] = []
    provider_ms = qa_ms = 0
    started = time.perf_counter()
    emit(shoot_id, type="output", output_id=str(output_id), status="generating")
    try:
        # first try + one retry, only when the first scores below QA_RETRY_THRESHOLD
        for attempt in range(1 if engine and engine.local else 2):
            heartbeat(shoot_id)
            nonce = random.randint(1, 2**31 - 1)  # not a seed: nothing is sent to OpenAI (see Output.attempt_nonce)
            if engine:
                output.attempt_nonce = nonce
                png, result = engine.run(shoot, output, params)
                prompt = engine.text
                if engine.local:
                    with sync_session() as db:
                        _record_call(db, shoot, "generate", "local", engine.name, result)
                qa_started = time.perf_counter()
                with Image.open(io.BytesIO(png)) as image:
                    report = engine.qa(shoot, image, params)
            else:
                # locked: no streamed partials (a raw frame is padded and not composited yet)
                partials = 0 if edit else settings.provider_partial_images
                # images before it: the library photograph (locked only), the product, the references
                position_of_previous = (1 if edit else 0) + 1 + len(sent_refs) + 1
                fix = corrected[attempt] = corrections.apply(
                    base_prompt, workspace_id=shoot.workspace_id, output_id=output_id, category=g_category,
                    redo_reason=(output.redo_reasons[-1] or {}).get("reason") if output.redo_reasons else None,
                    previous_image=position_of_previous if previous else None, legacy=edit is None,
                )  # fmt: skip
                prompt = fix.prompt
                refs_now = [*sent_refs, previous] if fix.shows_previous else sent_refs
                req = GenerationRequest(
                    prompt=prompt,
                    Apparel_png=sent_product,
                    reference_pngs=[b for b, _ in refs_now],
                    reference_mimes=[m for _, m in refs_now],
                    size=edit.placement.size_str if edit else settings.image_size,
                    quality=quality_for(shoot),
                    nonce=nonce,
                    preset_kind=shoot.preset_snapshot.get("kind", "studio"),
                    partial_images=partials,
                    base_png=edit.base_png if edit else None,
                    mask_png=edit.mask_png if edit else None,
                )
                result = _generate_with_fallback(shoot, req, on_partial if partials > 0 else None)
                if locked_plan:
                    # the canonical composite replaces the raw provider image everywhere from here on
                    comp = locked_engine.finish(locked_plan, result.image_png)
                    result.image_png = comp.png
                    locked_meta[attempt] = locked_engine.composite_meta(comp)
                elif identity_plan:
                    finished = identity_engine.finish(identity_plan, result.image_png)
                    result.image_png = finished.png
                    locked_meta[attempt] = identity_engine.finish_meta(finished)
                qa_started = time.perf_counter()
                report = qa.score(
                    g_json,
                    g_sig,
                    imaging.load(result.image_png),
                    preset_kind=preset_kind,
                    category=g_category,
                    style_reference_png=style_png,
                )
                if locked_plan:
                    qrep = locked_engine.quality_report(
                        locked_plan, comp, expected_master_png=locked_expected[0],
                        expected_garment_png=locked_expected[1], colour_score=report["score"],
                    )  # fmt: skip
                    report[REPORT_KEY] = qrep.to_dict()
                elif identity_plan:
                    report[REPORT_KEY] = identity_engine.report(
                        identity_plan, finished, colour_score=report["score"], **identity_expected
                    ).to_dict()
            try_qa_ms = int((time.perf_counter() - qa_started) * 1000)
            qa_ms += try_qa_ms
            provider_ms += getattr(result, "latency_ms", 0) or 0
            # Every try's scores, so the garment-vs-style trade-off of the retry is visible in the dataset. With
            # QA_STYLE_WEIGHT > 0, report["score"] already blends both, so keeping the best score weighs both.
            sm = report.get("style_match") or {}
            tries.append(
                {
                    "try": attempt + 1,
                    "score": report["score"],
                    "garment_score": report.get("garment_score", report["score"]),
                    "style_score": sm.get("style_score"),
                    "provider_ms": getattr(result, "latency_ms", None),
                    "qa_ms": try_qa_ms,
                }
            )
            candidate = (report["score"], result, report, nonce, attempt)
            # Option 2: an image of the wrong person never beats one of the right person, and gets the one retry too
            wrong = identity_plan is not None and identity_engine.wrong_person(report[REPORT_KEY])
            rank = (not wrong, report["score"])
            if best_rank is None or rank > best_rank:
                best, best_rank = candidate, rank
            if report["score"] >= settings.qa_retry_threshold and not wrong:
                break

    except BaseException:
        drop_partials(restore=True)  # a failed try never leaves a half-rendered frame as the image
        raise

    if not best_rank[0]:
        raise PermanentProviderError(identity_engine.WRONG_PERSON)  # fails this image and returns its credit
    score, result, report, nonce, attempt = best
    fix = corrected.get(attempt)
    addressed: list[str] = []
    if fix:
        prompt, addressed = fix.prompt, fix.problems
    if fix and fix.shows_previous:
        image_labels, input_sizes = [*image_labels, "PREVIOUS VERSION"], [*input_sizes, image_size(previous[0])]
        input_bytes += len(previous[0])
    status = qa_status(score)
    if edit and not gate_for_output(report).accepted:
        status = "needs_review"  # a mandatory check is FAIL or UNKNOWN: shown, but keep and download refuse it
    generate_ms = int((time.perf_counter() - started) * 1000)

    # The browser only ever gets these: a watermarked preview while unkept, a clean display copy once kept
    t = time.perf_counter()
    shown = previews.build(
        result.image_png, workspace_id=shoot.workspace_id, shoot_id=shoot.id, position=position,
        output_id=output_id, name=ws_name, owner=ws_owner,
    )  # fmt: skip
    preview_ms = int((time.perf_counter() - t) * 1000)  # render + upload of preview and display copy

    t = time.perf_counter()
    try:  # dataset dedup hashes; a failure here never fails the image (the backfill script fills NULLs later)
        image_sha256, image_phash = fingerprint.fingerprint(result.image_png)
    except Exception:
        log.exception("fingerprint of output %s failed", output_id)
        image_sha256, image_phash = None, None
    fingerprint_ms = int((time.perf_counter() - t) * 1000)

    # Uploaded before the transaction opens: the key is new every time, so nothing points at it until the write below
    key = storage.output_key(shoot.workspace_id, shoot.id, position)
    t = time.perf_counter()
    storage.put_bytes(key, result.image_png)
    upload_ms = int((time.perf_counter() - t) * 1000)  # the full-resolution image
    with sync_session() as db:
        # compare-and-set: if the sweeper already failed this output, discard our result
        res = db.execute(
            update(Output)
            .where(Output.id == output_id, Output.status == "generating", *_fence(lease_owner))
            .values(
                status=status,
                image_key=key,
                image_sha256=image_sha256,
                image_phash=image_phash,
                preview_key=shown["preview_key"],
                display_key=shown["display_key"],
                qa_score=score,
                qa_details=qa_details(report, attempts=attempt + 1, tries=tries),
                signature=report.get("signature"),
                model=result.model,
                provider=result.provider,
                prompt=prompt,
                attempt_nonce=nonce,
                generation_meta={
                    **({'outfit_plan': outfit_plan} if outfit_plan else {}),
                    "prompt_version": prompt_strategy_version,
                    "preset": shoot.preset_snapshot.get("slug"),
                    "preset_version": shoot.preset_snapshot.get("version"),
                    "prompt_mode": shoot.prompt_mode,
                    "look": shoot.look,
                    **({"resolved_look": resolved_look} if resolved_look is not None else {}),
                    "references": refs_used,
                    "style_reference": style_entry["id"] if style_entry else None,
                    # who the reference shows, and whether its pose was copied or restaged for the chosen gender,
                    # so the dataset measure whether adapted poses score worse than exact ones
                    "style_subject_gender": style_entry["subject_gender"] if style_entry else None,
                    "style_pose_mode": style_pose_mode,
                    "copy_look": copy_look,
                    **({"subject_source": subject_source} if subject_source is not None else {}),
                    "input_images": image_labels,
                    "input_image_sizes": input_sizes,  # [w, h] per input image, same order as input_images
                    **({"style_strength": style_strength} if style_strength else {}),
                    **(
                        {"reference_locked": True, "locked": {**locked_plan.meta, **locked_meta.get(attempt, {})}}
                        if locked_plan
                        else {}
                    ),
                    **(
                        {"identity": {**identity_plan.meta, **locked_meta.get(attempt, {}),
                                      "model_id": str(chosen.model_id), "model_version": chosen.version}}
                        if identity_plan
                        else {}
                    ),
                    **({"corrections": addressed, "corrections_version": corrections.VERSION} if addressed else {}),
                    **({"correction_issues": fix.issues} if fix and fix.issues else {}),
                    "preview": shown["meta"],
                    **result.meta,
                },
                cost_usd=Output.cost_usd + Decimal(str(result.cost_usd)),
                updated_at=func.now(),
            )
            .returning(Output.redo_count, Output.redo_reasons)
            .execution_options(synchronize_session=False)
        )
        row = res.first()
        if row is None:
            release_connection(db)  # nothing was written; drop_partials opens its own session
            # These keys belong exclusively to this attempt. Never delete by prefix: a new owner may
            # already have uploaded its winning result alongside ours.
            for orphan in (key, shown["preview_key"], shown["display_key"]):
                storage.delete_key(orphan)
            drop_partials(restore=True)  # swept or reclaimed meanwhile: it keeps its previous preview
            return "discarded"
        db.execute(text(f"UPDATE outputs SET {_CLEAR_LEASE} WHERE id = :id"), {"id": output_id})
        total_ms = int((time.perf_counter() - started) * 1000)
        # Same transaction as image_key: the attempt history can never disagree with the output
        stored = record_attempt(
            db,
            output_id,
            redo_count=row.redo_count,
            redo_reasons=row.redo_reasons,
            image_key=key,
            image_sha256=image_sha256,
            image_phash=image_phash,
            qa_score=score,
            qa_details=qa_details(report, attempts=attempt + 1, tries=tries),
            prompt=prompt,
            prompt_version=prompt_strategy_version,
            attempt_nonce=nonce,
            model=result.model,
            provider=result.provider,
            cost_usd=Decimal(str(result.cost_usd)),
            timings={
                "generate_ms": generate_ms,  # all tries incl. the QA retry
                "provider_latency_ms": getattr(result, "latency_ms", None),  # the kept try only (as before)
                "provider_ms": provider_ms,  # every try
                "qa_ms": qa_ms,  # every try
                "qa_tries": len(tries),
                "preview_ms": preview_ms,
                "fingerprint_ms": fingerprint_ms,
                "upload_ms": upload_ms,
                "total_ms": total_ms,  # from the first provider call, as before
                "input_prep_ms": input_prep_ms,  # fetch + encode the inputs (before total_ms starts)
                "input_bytes": input_bytes,  # bytes sent to the provider per call
                "input_image_count": len(input_sizes),
                "input_image_sizes": input_sizes,
                "partials": len(partial_keys),
                # time to first visible pixel: the first streamed partial, else the finished image
                "first_visible_ms": first_visible_ms if first_visible_ms is not None else total_ms,
                "task_ms": int((time.perf_counter() - task_started) * 1000),  # whole generate_output incl. prep
            },
        )
        if identity_plan:
            identity_store.update_validation(db, shoot.id)
        judge_job = None
        if fix and fix.feedback_id:
            judge_job = outcomes.open_outcome(
                db, workspace_id=shoot.workspace_id, output_id=output_id, feedback_id=fix.feedback_id,
                issues=fix.issues, after=stored,
            )  # fmt: skip
        capture_output(db, output_id, "generation_completed")
        if not gate_for_output(stored.qa_details).accepted:
            capture_output(db, output_id, "generation_rejected")
        if row.redo_count:
            capture_output(db, output_id, "generation_regenerated")
        if len(tries) > 1:
            capture_output(db, output_id, "automatic_repair_completed")
    if judge_job:
        from app.workers import outbox

        outbox.nudge(judge_job)
    drop_partials(restore=False)  # the final preview replaced them
    emit(shoot_id, type="output", output_id=str(output_id), status=status, qa_score=score)
    return status


def rescore_output(output_id: uuid.UUID) -> str | None:
    """Recompute QA for an existing image without regenerating it (no AI cost).
    Only ready / needs_review outputs and failed outputs whose failure was QA (an image and no error) are
    touched; provider/timeout failures, kept_at and credits never change. Returns the new status, or None
    when skipped. Compare-and-set on status, so an output a user is regenerating right now is left alone."""
    with sync_session() as db:
        out = db.get(Output, output_id)
        if not out or not out.image_key:
            return None
        if out.status not in ("ready", "needs_review", "failed"):
            return None
        if out.status == "failed" and (out.qa_details or {}).get("error"):
            return None  # generation/provider failure: the stored image is from an earlier attempt
        shoot = db.get(Shoot, out.shoot_id)
        if shoot.tool != "photoshoot":
            return None
        apparel = db.get(Apparel, shoot.Apparel_id)
        old_status, old_details, image_key = out.status, dict(out.qa_details or {}), out.image_key
        g_json, g_category, clean_key = apparel.Apparel_json, apparel.category, apparel.clean_key
        preset_kind = shoot.preset_snapshot.get("kind", "studio")
        shoot_id = shoot.id
        release_connection(db)
        style_entry = style_library.get_entry((out.generation_meta or {}).get("style_reference"))
        if (out.generation_meta or {}).get("reference_locked") or (out.generation_meta or {}).get("identity"):
            style_entry = None  # the library photo is the base image, not a style to score against

    g_sig = Apparel_reference_signature(storage.get_bytes(clean_key))
    report = qa.score(
        g_json,
        g_sig,
        imaging.load(storage.get_bytes(image_key)),
        preset_kind=preset_kind,
        category=g_category,
        style_reference_png=style_library.library_png(style_entry) if style_entry else None,
    )
    status = qa_status(report["score"])
    # the locked path's QualityReport is not recomputed here: it stays as written (keep and download read it)
    keep = {k: old_details[k] for k in ("attempts", "tries", REPORT_KEY) if k in old_details}
    if REPORT_KEY in keep and not gate_for_output(keep).accepted:
        status = "needs_review"

    with sync_session() as db:
        res = db.execute(
            update(Output)
            .where(Output.id == output_id, Output.status == old_status, Output.image_key == image_key)
            .values(
                status=status,
                qa_score=report["score"],
                qa_details=qa_details(report, **keep, rescored_at=datetime.now(UTC).isoformat()),
                signature=report["signature"],
                updated_at=func.now(),
            )
            .execution_options(synchronize_session=False)
        )
        if res.rowcount == 0:
            return None
        # A shoot marked failed only because QA rejected every image now has usable images again.
        # It stays finalised (credits were already returned), so nothing can be kept or charged.
        if old_status == "failed" and status != "failed":
            db.execute(
                update(Shoot)
                .where(Shoot.id == shoot_id, Shoot.status == "failed", Shoot.error == "No image could be generated")
                .values(status="done", error=None, updated_at=func.now())
            )
    return status


def _fence(lease_owner: uuid.UUID | None) -> list:
    return [_claim_owner == lease_owner] if lease_owner else []


def fail_output(output_id: uuid.UUID, reason: str, lease_owner: uuid.UUID | None = None) -> None:
    """generating -> failed, and its reservation goes back in the same transaction (exactly once)."""
    with sync_session() as db:
        res = db.execute(
            update(Output)
            .where(Output.id == output_id, Output.status == "generating", *_fence(lease_owner))
            .values(status="failed", qa_details={"error": reason[:500]}, updated_at=func.now())
        )
        if res.rowcount:
            db.execute(text(f"UPDATE outputs SET {_CLEAR_LEASE} WHERE id = :id"), {"id": output_id})
            output_credits.release_failed(db, output_id)
            capture_output(db, output_id, "generation_failed", extra={"failure_code": "GENERATION_FAILED"})


def finish_shoot(shoot_id: uuid.UUID) -> str:
    """processing -> done if any image succeeded, else failed (and every held credit goes back)."""
    with sync_session() as db:
        statuses = db.scalars(select(Output.status).where(Output.shoot_id == shoot_id)).all()
        if any(s in ("pending", "generating") for s in statuses):
            return "processing"
        ok = any(s in ("ready", "needs_review") for s in statuses)
        new_status = "done" if ok else "failed"
        error = None if ok else "No image could be generated"
        if not ok and db.scalar(select(Output.id).where(
            Output.shoot_id == shoot_id, Output.qa_details["error"].astext == identity_engine.WRONG_PERSON
        ).limit(1)):  # fmt: skip
            error = f"{identity_engine.WRONG_PERSON}. Your credits were returned."
        res = db.execute(
            update(Shoot)
            .where(Shoot.id == shoot_id, Shoot.status == "processing")
            .values(status=new_status, error=error, updated_at=func.now())
        )
        if res.rowcount and not ok:
            shoot = db.get(Shoot, shoot_id)
            output_credits.release_unkept(db, shoot.workspace_id, shoot_id, note="shoot failed")
            shoot.finalized_at = datetime.now(UTC)
    emit(shoot_id, type="shoot", status=new_status)
    return new_status


def fail_shoot(shoot_id: uuid.UUID, reason: str) -> None:
    with sync_session() as db:
        failed_ids = db.execute(
            text(
                f"UPDATE outputs SET status='failed', {_CLEAR_LEASE} "
                "WHERE shoot_id=:id AND status IN ('pending','generating') RETURNING id"
            ),
            {"id": shoot_id},
        ).scalars().all()
        output_credits.release_failed_in_shoot(db, shoot_id)
        for failed_id in failed_ids:
            capture_output(db, failed_id, "generation_failed", extra={"failure_code": "SHOOT_FAILED"})
        shoot = db.get(Shoot, shoot_id)
        if shoot and shoot.status in ("queued", "processing"):
            ok = db.scalar(
                select(func.count())
                .select_from(Output)
                .where(Output.shoot_id == shoot_id, Output.status.in_(("ready", "needs_review")))
            )
            shoot.status = "done" if ok else "failed"
            shoot.error = reason[:500]
            if not ok and shoot.finalized_at is None:
                output_credits.release_unkept(db, shoot.workspace_id, shoot_id, note=f"failed: {reason[:80]}")
                shoot.finalized_at = datetime.now(UTC)
    emit(shoot_id, type="shoot", status="failed", error=reason)
