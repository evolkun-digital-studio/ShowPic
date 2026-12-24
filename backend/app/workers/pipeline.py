"""The shoot pipeline. Every state change is a compare-and-set, so a sweeper, a retry and a redelivered
task can never overwrite each other's work or charge twice."""

import logging
import random
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from functools import lru_cache

from sqlalchemy import func, select, text, update
from sqlalchemy.orm import Session

from app.ai import fingerprint, imaging, prompts, protection, qa, style_library
from app.ai.providers.base import GenerationRequest, PermanentProviderError, ProviderError
from app.ai.router import route
from app.core import storage
from app.core.config import settings
from app.core.redis import publish_shoot_event
from app.db.models import Apparel, BrandModel, GenerationAttempt, Output, OutputAttempt, ProviderCall, Shoot
from app.db.session import sync_session
from app.modules.credits import ledger
from app.workers import artifacts, previews
from app.workers.telemetry import Timings

log = logging.getLogger("pipeline")


# ---------------------------------------------------------------- claims and heartbeats
GLOBAL_CLAIM_LOCK = 0x5348_4F57_5049_43  # arbitrary constant bigint advisory-lock id for generation claims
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
    owner = owner or uuid.uuid4()
    workspace_id = db.scalar(select(Output.workspace_id).where(Output.id == output_id))
    if workspace_id is None:
        return None
    # Serialise capacity checks + claims: one global lock (provider-wide ceiling, independent of how many worker
    # replicas/threads exist), then the per-workspace lock. Both are transaction-scoped and held for milliseconds.
    db.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": GLOBAL_CLAIM_LOCK})
    global_inflight = db.scalar(
        select(func.count())
        .select_from(Output)
        .where(Output.status == "generating", Output.lease_expires_at > func.now())
    )
    if int(global_inflight or 0) >= settings.max_global_inflight_generations:
        return None
    db.execute(text("SELECT pg_advisory_xact_lock(hashtext(CAST(:ws AS text)))"), {"ws": str(workspace_id)})
    inflight = db.scalar(
        select(func.count()).select_from(Output).where(
            Output.workspace_id == workspace_id,
            Output.status == "generating",
            Output.lease_expires_at > func.now(),
        )
    )
    if int(inflight or 0) >= settings.max_workspace_inflight_generations:
        return None
    res = db.execute(
        update(Output)
        .where(
            Output.id == output_id,
            (Output.status == "pending")
            | ((Output.status == "generating") & (Output.lease_expires_at < func.now())),
        )
        .values(
            status="generating",
            claim_owner=owner,
            claimed_at=func.now(),
            heartbeat_at=func.now(),
            lease_expires_at=func.now() + timedelta(seconds=settings.generation_lease_seconds),
            updated_at=func.now(),
        )
    )
    return owner if res.rowcount == 1 else None


def heartbeat_output(output_id: uuid.UUID, owner: uuid.UUID, shoot_id: uuid.UUID) -> bool:
    with sync_session() as db:
        res = db.execute(
            update(Output)
            .where(Output.id == output_id, Output.status == "generating", Output.claim_owner == owner)
            .values(
                heartbeat_at=func.now(),
                lease_expires_at=func.now() + timedelta(seconds=settings.generation_lease_seconds),
            )
        )
        db.execute(
            update(Shoot).where(Shoot.id == shoot_id, Shoot.status == "processing").values(heartbeat_at=func.now())
        )
        return res.rowcount == 1


@contextmanager
def lease_keeper(output_id: uuid.UUID, owner: uuid.UUID, shoot_id: uuid.UUID, interval: float | None = None):
    """Renew the output lease in a daemon thread while the block runs. Yields an Event that is set if the lease was
    lost (reclaimed by the sweep after a stall); the final compare-and-set on claim_owner is what actually prevents a
    stale owner from committing, this only lets it stop early."""
    lost = threading.Event()
    stop = threading.Event()
    period = interval if interval is not None else max(1.0, settings.generation_lease_seconds / 3)

    def renew():
        while not stop.wait(period):
            try:
                if not heartbeat_output(output_id, owner, shoot_id):
                    lost.set()
                    return
            except Exception:  # transient DB error: try again next period; expiry is the safety net
                log.warning("lease renewal failed for output %s", output_id, exc_info=True)

    thread = threading.Thread(target=renew, name=f"lease-{output_id.hex[:8]}", daemon=True)
    thread.start()
    try:
        yield lost
    finally:
        stop.set()
        thread.join(timeout=5)


def requeue_output(output_id: uuid.UUID, owner: uuid.UUID) -> bool:
    with sync_session() as db:
        res = db.execute(
            update(Output)
            .where(Output.id == output_id, Output.status == "generating", Output.claim_owner == owner)
            .values(
                status="pending",
                claim_owner=None,
                claimed_at=None,
                heartbeat_at=None,
                lease_expires_at=None,
                updated_at=func.now(),
            )
        )
        return res.rowcount == 1


def requeue_shoot(shoot_id: uuid.UUID) -> None:
    """Before a Celery retry: hand the shoot back so the retried task can claim it again."""
    with sync_session() as db:
        db.execute(
            text("UPDATE shoots SET status = 'queued' WHERE id = :id AND status = 'processing'"), {"id": shoot_id}
        )
        db.execute(
            text("UPDATE outputs SET status = 'pending' WHERE shoot_id = :id AND status = 'generating'"),
            {"id": shoot_id},
        )


def emit(shoot_id, **event) -> None:
    publish_shoot_event(shoot_id, {"shoot_id": str(shoot_id), **event})


def emit_output(output_id: uuid.UUID, **extra) -> None:
    with sync_session() as db:
        out = db.get(Output, output_id)
        if not out:
            return
        key = out.display_key if out.kept_at and out.display_key else out.preview_key
        event = {
            "type": "output",
            "shoot_id": str(out.shoot_id),
            "output_id": str(out.id),
            "output": {
                "id": str(out.id),
                "status": out.status,
                "image_url": storage.presign_get(key),
                "preview": not bool(out.kept_at and out.display_key),
                "qa_score": float(out.qa_score) if out.qa_score is not None else None,
                "qa_details": out.qa_details,
                "model": out.model,
                "kept": out.kept_at is not None,
                "clean_status": out.clean_status,
                "redo_count": out.redo_count,
                "redos_left": max(0, settings.max_free_redos_per_output - out.redo_count),
            },
            **extra,
        }
    shoot_id = event.pop("shoot_id")
    emit(shoot_id, **event)  # one choke point for every shoot event (SSE + tests watch emit)


# ---------------------------------------------------------------- Apparel analysis
def analyse_Apparel(Apparel_id: uuid.UUID) -> None:
    analysis_started = time.perf_counter()
    with sync_session() as db:
        # The row lock is the analysis lease: held while this worker lives (released if its connection dies), so a
        # duplicate delivery and the stale-analysis sweeper skip a garment that is being analysed right now.
        g = db.scalar(select(Apparel).where(Apparel.id == Apparel_id).with_for_update(skip_locked=True))
        if not g or g.status not in ("analysing", "uploaded"):
            return
        raw = storage.get_bytes(g.source_keys[0])
        input_hash = artifacts.digest(raw)
        cached = artifacts.find(g.id, "garment_analysis", input_hash, artifacts.ANALYSIS_VERSION)
        if cached and cached.object_key and storage.head(cached.object_key):
            g.clean_key = cached.object_key
            g.input_quality = cached.payload["input_quality"]
            g.Apparel_json = cached.payload["garment_json"]
            g.signature = cached.payload["signature"]
            g.status = "rejected" if g.input_quality["issues"] else "ready"
            log.info(
                "garment_analysis garment_id=%s workspace_id=%s garment_analysis_ms=%s cache_hit=true",
                g.id,
                g.workspace_id,
                int((time.perf_counter() - analysis_started) * 1000),
            )
            return
        try:
            clean_png, img = imaging.reencode(raw)
        except Exception:  # not a decodable image
            g.status, g.input_quality = "rejected", {"ok": False, "issues": ["unreadable_image"]}
            return
        quality = imaging.input_quality(img)

        if not settings.use_mock_ai:
            from app.ai.providers.openai_provider import moderate_image

            mod = moderate_image(clean_png)
            if mod["flagged"]:
                g.status = "rejected"
                g.input_quality = {**quality, "ok": False, "issues": ["moderation"], "moderation": mod}
                return

        clean_key = g.source_keys[0].rsplit(".", 1)[0] + "-clean.png"
        storage.put_bytes(clean_key, clean_png)
        g.clean_key = clean_key
        g.input_quality = quality
        g.Apparel_json = {
            "category": g.category,
            "colours": imaging.dominant_colours(img, k=3),
            "analysed_at": datetime.now(UTC).isoformat(),
        }
        g.signature = imaging.signature(img)
        artifacts.put(
            garment_id=g.id,
            workspace_id=g.workspace_id,
            kind="garment_analysis",
            input_hash=input_hash,
            algorithm_version=artifacts.ANALYSIS_VERSION,
            object_key=clean_key,
            payload={
                "input_quality": quality,
                "garment_json": g.Apparel_json,
                "signature": g.signature,
                "ab_signature": imaging.ab_signature(img),
            },
        )
        # Only hard issues reject; warnings are stored in input_quality and shown to the user
        g.status = "rejected" if quality["issues"] else "ready"
        log.info(
            "garment_analysis garment_id=%s workspace_id=%s garment_analysis_ms=%s cache_hit=false",
            g.id,
            g.workspace_id,
            int((time.perf_counter() - analysis_started) * 1000),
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


def _start_attempt(
    shoot: Shoot,
    output: Output,
    *,
    provider: str,
    model: str,
    prompt: str,
    provider_settings: dict,
    artifact_versions: dict,
    style_entry: dict | None,
    lease_owner: uuid.UUID | None,
    request,
    timings: dict,
) -> uuid.UUID:
    with sync_session() as db:
        number = int(
            db.scalar(
                select(func.coalesce(func.max(GenerationAttempt.attempt_number), 0)).where(
                    GenerationAttempt.output_id == output.id
                )
            )
            or 0
        ) + 1
        queue = ((getattr(request, "delivery_info", None) or {}).get("routing_key") or "unknown")
        worker = getattr(request, "hostname", None) or "unknown"
        row = GenerationAttempt(
            trace_id=output.trace_id,
            workspace_id=shoot.workspace_id,
            garment_id=shoot.Apparel_id,
            shoot_id=shoot.id,
            output_id=output.id,
            attempt_number=number,
            worker_owner=lease_owner,
            queue=queue,
            worker_type=worker,
            provider=provider,
            provider_model=model,
            prompt_version=prompts.PROMPT_VERSION,
            prompt=prompt,
            input_artifact_versions=artifact_versions,
            style_reference={"id": style_entry["id"], "version": style_entry.get("version")} if style_entry else None,
            provider_settings=provider_settings,
            timings=timings,
        )
        db.add(row)
        db.flush()
        return row.id


def _finish_attempt(attempt_id: uuid.UUID, *, result=None, error=None, report=None, candidate_key=None, timings=None):
    with sync_session() as db:
        attempt = db.get(GenerationAttempt, attempt_id)
        if not attempt:
            return
        attempt.completed_at = datetime.now(UTC)
        attempt.provider_status = "succeeded" if error is None else "failed"
        attempt.error = str(error)[:1000] if error else None
        attempt.provider_request_id = getattr(result, "request_id", None)
        attempt.latency_ms = getattr(result, "latency_ms", None)
        attempt.cost_usd = Decimal(str(getattr(result, "cost_usd", 0)))
        attempt.qa_result = {k: v for k, v in (report or {}).items() if k != "signature"} or None
        attempt.candidate_key = candidate_key
        attempt.timings = timings or attempt.timings


def _generate_with_fallback(shoot: Shoot, req: GenerationRequest, context: dict | None = None, on_partial=None):
    """Try each (provider, model) on the route; temporary errors move to the next, the last one is raised. Each real
    call gets a durable lineage row before network I/O. The preview route uses settings.image_quality_preview.
    With on_partial and req.partial_images > 0 the provider streams partial frames to it."""
    last_exc: Exception | None = None
    route_name = shoot.preset_snapshot.get("model_route") or "final"
    if route_name == "preview":
        req.quality = settings.image_quality_preview
    for provider, model in route(route_name):
        req.model = model
        attempt_id = None
        timings = dict((context or {}).get("timings") or {})
        if context:
            provider_settings = {"size": req.size, "quality": req.quality, "n": 1}
            if getattr(provider, "supports_seed", False):  # only a provider that really takes a seed gets one
                provider_settings["seed"] = req.nonce
            attempt_id = _start_attempt(
                shoot,
                context["output"],
                provider=provider.name,
                model=model,
                prompt=req.prompt,
                provider_settings=provider_settings,
                artifact_versions=context.get("artifact_versions", {}),
                style_entry=context.get("style_entry"),
                lease_owner=context.get("lease_owner"),
                request=context.get("request"),
                timings=timings,
            )
        started = time.perf_counter()
        try:
            result = provider.generate_stream(req, on_partial) if on_partial else provider.generate(req)
            timings["provider_generation_ms"] = int((time.perf_counter() - started) * 1000)
            if getattr(result, "first_partial_ms", None) is not None:
                timings["provider_first_partial_ms"] = result.first_partial_ms
            with sync_session() as db:
                _record_call(db, shoot, "generate", provider.name, model, result)
            if attempt_id:
                result.meta["generation_attempt_id"] = str(attempt_id)
                result.meta["attempt_timings"] = timings
                result.meta["provider_supports_seed"] = bool(getattr(provider, "supports_seed", False))
            return result
        except ProviderError as exc:
            last_exc = exc
            timings["provider_generation_ms"] = int((time.perf_counter() - started) * 1000)
            with sync_session() as db:
                _record_call(db, shoot, "generate", provider.name, model, error=str(exc)[:500])
            if attempt_id:
                _finish_attempt(attempt_id, error=exc, timings=timings)
            log.warning("provider %s/%s failed: %s", provider.name, model, exc)
        except Exception as exc:
            timings["provider_generation_ms"] = int((time.perf_counter() - started) * 1000)
            with sync_session() as db:
                _record_call(db, shoot, "generate", provider.name, model, error=str(exc)[:500])
            if attempt_id:
                _finish_attempt(attempt_id, error=exc, timings=timings)
            raise
    raise last_exc or ProviderError("no provider available")


def qa_status(score: float) -> str:
    """QA alone never discards an image: below the pass threshold it is shown as "needs_review" (check closely).
    "failed" is reserved for generation/provider errors."""
    return "ready" if score >= settings.qa_pass_threshold else "needs_review"


def qa_details(report: dict, **extra) -> dict:
    details = {k: v for k, v in report.items() if k != "signature"} | extra

    if "failure_reasons" not in details:
        from app.ai.fidelity.reasons import failure_reasons

        details["failure_reasons"] = failure_reasons(report, pass_threshold=settings.qa_pass_threshold)
    if report["score"] < settings.qa_review_threshold:
        details["low_confidence"] = True  # the UI warns: compare colour and logo before keeping
    return details


def Apparel_reference_signature(apparel: Apparel, Apparel_png: bytes) -> tuple[list[float], dict]:
    """Return the versioned a*b* signature, computing it once per source/version combination."""
    input_hash = artifacts.digest(Apparel_png)
    cached = artifacts.find(apparel.id, "ab_signature", input_hash, artifacts.AB_SIGNATURE_VERSION)
    if cached:
        return cached.payload["vector"], artifacts.versions(input_hash)
    vector = imaging.ab_signature(imaging.load(Apparel_png))
    artifacts.put(
        garment_id=apparel.id,
        workspace_id=apparel.workspace_id,
        kind="ab_signature",
        input_hash=input_hash,
        algorithm_version=artifacts.AB_SIGNATURE_VERSION,
        payload={"vector": vector},
        object_key=apparel.clean_key,
    )
    return vector, artifacts.versions(input_hash)


def _normalised_png(data: bytes) -> bytes:
    return imaging.to_png(imaging.load(data))


def _reencoded(data: bytes) -> bytes:
    return imaging.reencode(data)[0]


MAX_INPUT_IMAGES = 8  # product + brand model photos + style reference sent to the provider
MAX_BRAND_MODEL_REFS = 3  # upper bound; settings.max_brand_model_refs picks how many are sent


@lru_cache(maxsize=16)
def sent_image(data: bytes, max_side: int, fmt: str) -> tuple[bytes, str]:
    """imaging.provider_image, cached per process so one shoot converts each input once. Bounded small: with the
    default settings (PNG, 2048) the bytes pass through unchanged. Garment/brand-model bytes themselves come from
    the ETag-validated artifacts.object_bytes cache (Phase 1), not from here."""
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


def record_attempt(db: Session, output_id: uuid.UUID, *, redo_count: int, redo_reasons: list, **fields) -> None:
    """Append this generation to output_attempts (dataset history; generation_attempts is per provider call). The
    attempt it replaces (if any) becomes 'replaced_by_redo' with the reason of the latest redo. Call inside the
    transaction that wrote outputs.image_key: that UPDATE holds the output's row lock, so numbers cannot race."""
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
    db.add(OutputAttempt(output_id=output_id, attempt_no=last_no + 1, outcome="current", **fields))


def _timed_fingerprint(data: bytes) -> tuple[str | None, int | None, int]:
    started = time.perf_counter()
    sha, phash = _fingerprint(data)
    return sha, phash, int((time.perf_counter() - started) * 1000)


def _fingerprint(data: bytes) -> tuple[str | None, int | None]:
    """Dataset dedup hashes. A failure never fails the image (scripts/backfill_image_hashes fills NULLs later)."""
    try:
        return fingerprint.fingerprint(data)
    except Exception:
        log.exception("image fingerprint failed")
        return None, None


def generate_output(shoot_id: uuid.UUID, output_id: uuid.UUID, *, lease_owner=None, request=None) -> str:
    """Generate and QA one leased output; retry once (new nonce) only if it scores below QA_RETRY_THRESHOLD.
    Final state is committed only by the current lease owner. Redo goes through here too, so it reuses the shoot's
    mode and the same style library entry."""
    task_started = datetime.now(UTC)
    style_entry = None
    style_png = None  # the STYLE REFERENCE bytes sent, for qa.style_match
    style_pose_mode = None  # "exact" / "adapted" once a library photo is used (prompts.pose_mode)
    resolved_look = None  # photoshoots: the look used for this image (dataset bias report)
    telemetry = Timings(shoot_id=shoot_id, output_id=output_id, attempt_id=None, garment_id=None)
    telemetry.set("garment_analysis_ms", 0)  # reusable artifact work is outside the per-output critical path
    headers = getattr(request, "headers", None) or {}
    try:
        enqueued_at = datetime.fromisoformat(headers.get("enqueued_at"))
        telemetry.set("queue_wait_ms", (task_started - enqueued_at).total_seconds() * 1000)
    except (TypeError, ValueError):
        pass

    with sync_session() as db:
        shoot = db.get(Shoot, shoot_id)
        output = db.get(Output, output_id)
        position = output.position
        ws_name, ws_owner = previews.workspace_identity(db, shoot.workspace_id)
        telemetry.dimensions.update(trace_id=str(output.trace_id), garment_id=str(shoot.Apparel_id))
        from app.ai.tools import registry

        engine = registry[shoot.tool]() if shoot.tool != "photoshoot" else None
        if _spend_today(db) >= settings.daily_ai_spend_cap_usd and not (engine and engine.local):
            raise PermanentProviderError("daily AI spend cap reached")
        artifact_versions = {}
        if engine:
            import io

            from PIL import Image

            params = engine.Params.model_validate(shoot.params)
            engine.position = output.position
            engine.category = shoot.preset_snapshot.get("category")
            with telemetry.stage("storage_read_ms"):
                engine.png = artifacts.object_bytes(shoot.source_keys[0])
                engine.refs = [artifacts.object_bytes(k) for k in shoot.source_keys[1:]]
                if shoot.brand_model_id:
                    model = db.get(BrandModel, shoot.brand_model_id)
                    engine.refs.extend(
                        artifacts.object_bytes(k, transform_version=artifacts.REENCODE_VERSION, transform=_reencoded)
                        for k in model.reference_keys[:3]
                    )
                    engine.attributes = model.attributes
            if hasattr(engine, "prepare"):
                engine.prepare(db, shoot, output)
            artifact_versions = {
                "input_hash": artifacts.digest(engine.png),
                "preprocessing": artifacts.PREPROCESSING_VERSION,
            }
            if hasattr(engine, "prepare"):  # tools that choose extra inputs per image (scenario shoot)
                engine.prepare(db, shoot, output)
            engine.style = None
            if not engine.local and engine.wants_style(params):
                style_entry = choose_style(shoot, output, {}, None)
                style_png = style_library.library_png(style_entry)
                engine.refs.append(style_png)
                engine.style = {
                    "guide": style_library.style_guide(),
                    "entry": style_entry,
                    "image": len(engine.refs) + 1,
                }
            image_labels, refs_used = ["source"], shoot.source_keys[1:]
            prompt = engine.prompt(shoot, params) if not engine.local else engine.name
            input_sizes = [image_size(engine.png), *(image_size(r) for r in engine.refs)]
            input_bytes = len(engine.png) + sum(len(r) for r in engine.refs)
            input_prep_ms = None  # tools fetch their inputs in the block above, mixed with other work
            previous_preview = output.preview_key
            style_strength = None
        else:
            apparel = db.get(Apparel, shoot.Apparel_id)
            bm = db.get(BrandModel, shoot.brand_model_id) if shoot.brand_model_id else None
            prep_started = time.perf_counter()
            with telemetry.stage("storage_read_ms"):
                Apparel_png = artifacts.object_bytes(apparel.clean_key)
                bm_pngs = [
                    artifacts.object_bytes(k, transform_version=artifacts.BRAND_REF_VERSION, transform=_normalised_png)
                    for k in (bm.reference_keys if bm else [])[
                        : min(settings.max_brand_model_refs, MAX_BRAND_MODEL_REFS)
                    ]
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
            with telemetry.stage("prompt_build_ms"):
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
                )
                direction = prompts.direction_lines_for(
                    prompts.effective_style_strength(style_strength, mode),
                    shoot.params.get("camera"),
                    shoot.params.get("light"),
                    styled=style_entry is not None,
                )
                if direction:
                    prompt += "\n" + "\n".join(direction)
                # Realism rules describe a person (skin, face, hands): never for flat lays, which have no model and
                # could grow one from them ("Keep realism rules out of flat lays"). On-model prompts get them.
                if shoot.preset_snapshot.get("kind") != "flatlay":
                    if style_strength == "loose":
                        if prompts.LEGACY_REALISM_RULES not in prompt:
                            prompt += "\n" + prompts.LEGACY_REALISM_RULES
                    elif prompts.ANATOMY_RULES not in prompt:
                        prompt += "\n" + "\n".join(prompts.realism_rules(styled=style_entry is not None))
                prompt += "\nPRESERVE: " + registry["ai_model_tryon"].preserve
            resolved_look = prompts.resolve_look(
                shoot.look,
                output.position,
                brand_model=bm is not None,
                flat=shoot.preset_snapshot.get("kind") == "flatlay",
            )
            refs_used = []
            g_json, g_category = apparel.Apparel_json, apparel.category
            g_sig, artifact_versions = Apparel_reference_signature(apparel, Apparel_png)
            preset_kind = shoot.preset_snapshot.get("kind", "studio")

    partial_keys: list[str] = []  # watermarked previews of streamed partial frames, deleted once the image lands
    first_visible_ms: int | None = None  # ms from loop start to the first partial frame the browser can show
    loop_started = time.perf_counter()

    def on_partial(index: int, png: bytes) -> None:
        """Store one streamed frame as the output's watermarked preview, so the browser watches the image resolve.
        Only while this worker still owns the lease: a reclaimed output never shows another worker's frame."""
        nonlocal first_visible_ms
        key = storage.preview_key(shoot.workspace_id, shoot.id, position)
        storage.put_bytes(
            key, protection.render_preview(png, mark=protection.payload(output_id, ws_owner)), "image/jpeg"
        )
        predicate = [Output.id == output_id, Output.status == "generating"]
        if lease_owner:
            predicate.append(Output.claim_owner == lease_owner)
        with sync_session() as db:
            res = db.execute(update(Output).where(*predicate).values(preview_key=key, updated_at=func.now()))
        if res.rowcount != 1:  # swept, reclaimed or finished meanwhile: never point the row at a stale frame
            storage.delete_key(key)
            return
        partial_keys.append(key)
        if first_visible_ms is None:
            first_visible_ms = int((time.perf_counter() - loop_started) * 1000)
        emit_output(output_id, partial=index)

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

    tries: list[dict] = []  # every try's garment / style scores (qa_details.tries, rescore keeps it)
    candidates = []
    total_cost = Decimal("0")
    # Candidate uploads run in the background so the protected preview can be rendered while the full-resolution
    # PNG is still uploading. The selected candidate's object becomes the output's image_key (one upload, not two).
    uploads = ThreadPoolExecutor(max_workers=2, thread_name_prefix=f"cand-{output_id.hex[:8]}")
    try:
        for qa_retry in range(1 if engine and engine.local else 2):
            if lease_owner and not heartbeat_output(output_id, lease_owner, shoot_id):
                return "discarded"
            nonce = random.randint(1, 2**31 - 1)  # not a seed: never sent to OpenAI (see Output.attempt_nonce)
            attempt_timings = dict(telemetry.values)
            context = {
                "output": output,
                "artifact_versions": artifact_versions,
                "style_entry": style_entry,
                "lease_owner": lease_owner,
                "request": request,
                "timings": attempt_timings,
            }
            if engine:
                output.attempt_nonce = nonce
                if engine.local:
                    attempt_id = _start_attempt(
                        shoot,
                        output,
                        provider="local",
                        model=engine.name,
                        prompt=prompt,
                        provider_settings={},
                        artifact_versions=artifact_versions,
                        style_entry=style_entry,
                        lease_owner=lease_owner,
                        request=request,
                        timings=attempt_timings,
                    )
                    started = time.perf_counter()
                    png, result = engine.run(shoot, output, params)
                    attempt_timings["provider_generation_ms"] = int((time.perf_counter() - started) * 1000)
                    with sync_session() as db:
                        _record_call(db, shoot, "generate", "local", engine.name, result)
                else:
                    engine.lineage_context = context
                    png, result = engine.run(shoot, output, params)
                    attempt_id = uuid.UUID(result.meta["generation_attempt_id"])
                    attempt_timings = result.meta["attempt_timings"]
                result_at = time.perf_counter()
                prompt = engine.text or prompt
                qa_started = time.perf_counter()
                with Image.open(io.BytesIO(png)) as image:
                    report = engine.qa(shoot, image, params)
                attempt_timings["qa_ms"] = int((time.perf_counter() - qa_started) * 1000)
            else:
                req = GenerationRequest(
                    prompt=prompt,
                    Apparel_png=sent_product,
                    reference_pngs=[b for b, _ in sent_refs],
                    reference_mimes=[m for _, m in sent_refs],
                    size=settings.image_size,
                    quality=quality_for(shoot),
                    nonce=nonce,
                    preset_kind=shoot.preset_snapshot.get("kind", "studio"),
                    partial_images=settings.provider_partial_images,
                )
                result = _generate_with_fallback(
                    shoot, req, context, on_partial if settings.provider_partial_images > 0 else None
                )
                result_at = time.perf_counter()
                attempt_id = uuid.UUID(result.meta["generation_attempt_id"])
                attempt_timings = result.meta["attempt_timings"]
                decode_started = time.perf_counter()
                image = imaging.load(result.image_png)
                attempt_timings["image_decode_ms"] = int((time.perf_counter() - decode_started) * 1000)
                report = qa.score(
                    g_json,
                    g_sig,
                    image,
                    preset_kind=preset_kind,
                    category=g_category,
                    timings=attempt_timings,
                    style_reference_png=style_png,
                )
            from app.ai.fidelity.reasons import failure_reasons

            report["failure_reasons"] = failure_reasons(report, pass_threshold=settings.qa_pass_threshold)
            candidate_key = storage.candidate_key(shoot.workspace_id, shoot.id, output.id, attempt_id)
            upload = uploads.submit(_timed_put, candidate_key, result.image_png)
            _finish_attempt(
                attempt_id, result=result, report=report, candidate_key=candidate_key, timings=attempt_timings
            )
            total_cost += Decimal(str(result.cost_usd))
            # With QA_STYLE_WEIGHT > 0, report["score"] already blends garment and style, so the best try weighs both.
            sm = report.get("style_match") or {}
            tries.append(
                {
                    "try": qa_retry + 1,
                    "score": report["score"],
                    "garment_score": report.get("garment_score", report["score"]),
                    "style_score": sm.get("style_score"),
                    "provider_ms": getattr(result, "latency_ms", None),
                    "qa_ms": attempt_timings.get("qa_ms"),
                }
            )
            candidates.append(
                (report["score"], result, report, nonce, qa_retry, attempt_id, attempt_timings, candidate_key, upload,
                 result_at)
            )
            # A second provider call only below QA_RETRY_THRESHOLD (it still needs review below the pass bar).
            if report["score"] >= settings.qa_retry_threshold:
                break

        (score, result, report, nonce, qa_retry, selected_attempt_id, attempt_timings, key, selected_upload,
         result_at) = max(candidates, key=lambda x: x[0])  # fmt: skip
        generate_ms = int((time.perf_counter() - loop_started) * 1000)  # every try incl. its QA (dataset meaning)
        status = qa_status(score)
        candidate_summaries = [  # every QA try, for the dataset (qa_details.candidate_attempts)
            {
                "index": c[4] + 1,
                "score": c[0],
                "qa_latency_ms": c[6].get("qa_ms"),
                "generation_latency_ms": c[1].latency_ms,
                "provider": c[1].provider,
                "model": c[1].model,
                "cost_usd": str(c[1].cost_usd),
                "mask_source": c[2].get("mask_source"),
                "mask_coverage": c[2].get("mask_coverage"),
                "failure_reasons": c[2].get("failure_reasons", []),
                "garment_score": c[2].get("garment_score", c[0]),
                "style_score": (c[2].get("style_match") or {}).get("style_score"),
            }
            for c in candidates
        ]
        hashes = uploads.submit(_timed_fingerprint, result.image_png)  # off the preview path, like the upload

        post_started = time.perf_counter()
        shown = previews.build_preview(
            result.image_png,
            workspace_id=shoot.workspace_id,
            shoot_id=shoot.id,
            position=position,
            output_id=output_id,
            name=ws_name,
            owner=ws_owner,
            timings=attempt_timings,
        )
        attempt_timings["postprocess_ms"] = int((time.perf_counter() - post_started) * 1000)
        # image_key must exist before it is committed; this normally finished while the preview was rendering.
        wait_started = time.perf_counter()
        upload_ms = selected_upload.result()  # the full-resolution candidate (it becomes image_key)
        attempt_timings["storage_write_ms"] = attempt_timings.get("storage_write_ms", 0) + upload_ms
        attempt_timings["candidate_upload_wait_ms"] = int((time.perf_counter() - wait_started) * 1000)
        image_sha256, image_phash, fingerprint_ms = hashes.result()
    except BaseException:
        drop_partials(restore=True)  # a failed try never leaves a half-rendered frame as the image
        raise
    finally:
        uploads.shutdown(wait=True)

    with sync_session() as db:
        predicate = [Output.id == output_id, Output.status == "generating"]
        if lease_owner:
            predicate.append(Output.claim_owner == lease_owner)
        clean_meta = {k: v for k, v in result.meta.items() if k not in {"attempt_timings", "seed"}}
        res = db.execute(
            update(Output)
            .where(*predicate)
            .values(
                status=status,
                image_key=key,
                image_sha256=image_sha256,
                image_phash=image_phash,
                preview_key=shown["preview_key"],
                display_key=None,
                qa_score=score,
                qa_details=qa_details(
                    report,
                    qa_version="colour-palette-v1",
                    attempts=len(candidates),
                    selected_attempt=qa_retry + 1,
                    candidate_attempts=candidate_summaries,
                    tries=tries,
                ),
                signature=report.get("signature"),
                model=result.model,
                provider=result.provider,
                prompt=prompt,
                attempt_nonce=nonce,
                generation_meta={
                    "prompt_version": prompts.PROMPT_VERSION,
                    "preset": shoot.preset_snapshot.get("slug"),
                    "preset_version": shoot.preset_snapshot.get("version"),
                    "prompt_mode": shoot.prompt_mode,
                    "look": shoot.look,
                    **({"resolved_look": resolved_look} if resolved_look is not None else {}),
                    "references": refs_used,
                    "style_reference": style_entry["id"] if style_entry else None,
                    # who the reference shows, and whether its pose was copied or restaged for the chosen gender,
                    # so the dataset can measure whether adapted poses score worse than exact ones
                    "style_subject_gender": style_entry["subject_gender"] if style_entry else None,
                    "style_pose_mode": style_pose_mode,
                    "input_images": image_labels,
                    "input_artifact_versions": artifact_versions,
                    "generation_attempt_id": str(selected_attempt_id),
                    "input_image_sizes": input_sizes,  # [w, h] per input image, same order as input_images
                    **({"style_strength": style_strength} if style_strength else {}),
                    "preview": shown["meta"],
                    **clean_meta,
                    **(getattr(engine, "extra_meta", None) or {}),
                },
                cost_usd=Output.cost_usd + total_cost,
                claim_owner=None,
                claimed_at=None,
                heartbeat_at=None,
                lease_expires_at=None,
                updated_at=func.now(),
            )
            .returning(Output.redo_count, Output.redo_reasons)
            .execution_options(synchronize_session=False)
        )
        row = res.first()
        if row is None:
            # Another owner finished (or the lease was reclaimed). Our preview is unreachable; candidates stay as
            # discarded lineage and are removed by the candidate retention sweep. Streamed frames go too, and the
            # row keeps whatever preview it has (restore only touches rows still pointing at one of our frames).
            drop_partials(restore=True)
            try:
                storage.delete_key(shown["preview_key"])
            except Exception:
                log.warning("could not delete discarded preview %s", shown["preview_key"], exc_info=True)
            db.execute(
                update(GenerationAttempt)
                .where(GenerationAttempt.id.in_([c[5] for c in candidates]))
                .values(discarded=True, selected=False)
            )
            telemetry.values = attempt_timings
            telemetry.emit(success=False, outcome="discarded_late_result", attempt=len(candidates))
            return "discarded"
        attempt_timings["provider_to_preview_ms"] = int((time.perf_counter() - result_at) * 1000)
        attempt_timings["first_preview_ms"] = int((datetime.now(UTC) - task_started).total_seconds() * 1000) + int(
            attempt_timings.get("queue_wait_ms", 0)
        )
        total_ms = int((time.perf_counter() - loop_started) * 1000)
        # Same transaction as image_key: the dataset attempt history can never disagree with the output
        record_attempt(
            db,
            output_id,
            redo_count=row.redo_count,
            redo_reasons=row.redo_reasons,
            image_key=key,
            image_sha256=image_sha256,
            image_phash=image_phash,
            qa_score=score,
            qa_details=qa_details(report, attempts=qa_retry + 1, tries=tries),
            prompt=prompt,
            prompt_version=prompts.PROMPT_VERSION,
            attempt_nonce=nonce,
            model=result.model,
            provider=result.provider,
            cost_usd=Decimal(str(result.cost_usd)),
            timings={
                "generate_ms": generate_ms,  # all tries incl. QA and the retry (provider_ms: provider only)
                "provider_latency_ms": getattr(result, "latency_ms", None),  # the kept try only
                "provider_ms": sum(int(getattr(c[1], "latency_ms", 0) or 0) for c in candidates),  # every try
                "qa_ms": sum(int(c[6].get("qa_ms") or 0) for c in candidates),  # every try
                "qa_tries": len(candidates),
                "total_ms": total_ms,  # from the first provider call
                "preview_ms": attempt_timings.get("postprocess_ms"),  # render + upload of the protected preview
                "fingerprint_ms": fingerprint_ms,  # runs beside the preview, off the critical path
                "upload_ms": upload_ms,  # the full-resolution image
                "input_prep_ms": input_prep_ms,  # fetch + encode the inputs (before total_ms starts)
                "input_bytes": input_bytes,  # bytes sent to the provider per call
                "input_image_count": len(input_sizes),
                "input_image_sizes": input_sizes,
                "partials": len(partial_keys),
                # time to first visible pixel: the first streamed partial, else the finished image
                "first_visible_ms": first_visible_ms if first_visible_ms is not None else total_ms,
                "task_ms": int((datetime.now(UTC) - task_started).total_seconds() * 1000),  # incl. input prep
                "generation_attempt_id": str(selected_attempt_id),
            },
        )
        for candidate in candidates:
            db.execute(
                update(GenerationAttempt)
                .where(GenerationAttempt.id == candidate[5])
                .values(
                    selected=candidate[5] == selected_attempt_id,
                    discarded=candidate[5] != selected_attempt_id,
                    **({"timings": attempt_timings} if candidate[5] == selected_attempt_id else {}),
                )
            )
        if settings.aesthetic_finishing_enabled or settings.fidelity_v2_enabled:
            from app.workers import visual

            visual.enqueue(db, output, selected_attempt_id)  # same transaction as the committed candidate
        shoot_row = db.get(Shoot, shoot_id)
        if "first_preview_ms" not in (shoot_row.performance or {}):  # first image of the shoot the user could see
            first = int((datetime.now(UTC) - shoot_row.created_at).total_seconds() * 1000)
            shoot_row.performance = {**(shoot_row.performance or {}), "first_preview_ms": first}

    drop_partials(restore=False)  # the final preview replaced them
    telemetry.values = attempt_timings
    telemetry.dimensions["attempt_id"] = str(selected_attempt_id)
    telemetry.emit(
        success=True,
        queue=((getattr(request, "delivery_info", None) or {}).get("routing_key")),
        worker=getattr(request, "hostname", None),
        provider=result.provider,
        model=result.model,
        attempt=len(candidates),
    )
    emit_output(
        output_id,
        attempt_id=str(selected_attempt_id),
        trace_id=str(output.trace_id),
        garment_id=str(shoot.Apparel_id),
        preview_available=True,
    )
    return status


def _timed_put(key: str, data: bytes) -> int:
    started = time.perf_counter()
    storage.put_bytes(key, data)
    return int((time.perf_counter() - started) * 1000)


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
        style_entry = style_library.get_entry((out.generation_meta or {}).get("style_reference"))

    g_sig, _ = Apparel_reference_signature(apparel, storage.get_bytes(clean_key))
    report = qa.score(
        g_json,
        g_sig,
        imaging.load(storage.get_bytes(image_key)),
        preset_kind=preset_kind,
        category=g_category,
        style_reference_png=style_library.library_png(style_entry) if style_entry else None,
    )
    status = qa_status(report["score"])
    keep = {
        k: old_details[k]
        for k in ("attempts", "selected_attempt", "candidate_attempts", "tries")
        if k in old_details
    }

    with sync_session() as db:
        res = db.execute(
            update(Output)
            .where(Output.id == output_id, Output.status == old_status, Output.image_key == image_key)
            .values(
                status=status,
                qa_score=report["score"],
                qa_details=qa_details(
                    report,
                    **keep,
                    qa_version="colour-palette-v1",
                    rescored_at=datetime.now(UTC).isoformat(),
                ),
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


def fail_output(output_id: uuid.UUID, reason: str, *, lease_owner: uuid.UUID | None = None) -> None:
    """generating -> failed. The output's own reservation (and only that) is returned, exactly once: the row lock +
    credit_state='held' check means a second failure, or an output whose credit was never re-reserved, releases
    nothing from the shoot's shared hold."""
    with sync_session() as db:
        predicate = [Output.id == output_id, Output.status == "generating"]
        if lease_owner:
            predicate.append(Output.claim_owner == lease_owner)
        out = db.scalar(select(Output).where(*predicate).with_for_update())
        if out is None:
            return
        had_hold = out.credit_state == "held"
        db.execute(
            update(Output)
            .where(Output.id == output_id)
            .values(
                status="failed",
                qa_details={"error": reason[:500]},
                credit_state="released" if had_hold else out.credit_state,
                claim_owner=None,
                claimed_at=None,
                heartbeat_at=None,
                lease_expires_at=None,
                updated_at=func.now(),
            )
            .execution_options(synchronize_session=False)
        )
        if had_hold:
            shoot = db.get(Shoot, out.shoot_id)
            cost = int(shoot.preset_snapshot.get("credits_per_image", 1))
            ledger.release_for_output(db, shoot.workspace_id, shoot.id, output_id, cost)


def finish_shoot(shoot_id: uuid.UUID) -> str:
    """processing -> done if any image succeeded, else failed (and every held credit goes back)."""
    with sync_session() as db:
        statuses = db.scalars(select(Output.status).where(Output.shoot_id == shoot_id)).all()
        if any(s in ("pending", "generating") for s in statuses):
            return "processing"
        ok = any(s in ("ready", "needs_review") for s in statuses)
        new_status = "done" if ok else "failed"
        res = db.execute(
            update(Shoot)
            .where(Shoot.id == shoot_id, Shoot.status == "processing")
            .values(status=new_status, error=None if ok else "No image could be generated", updated_at=func.now())
        )
        if res.rowcount and not ok:
            shoot = db.get(Shoot, shoot_id)
            ledger.release_remaining(db, shoot.workspace_id, shoot_id, note="shoot failed")
            db.execute(
                update(Output)
                .where(Output.shoot_id == shoot_id, Output.credit_state == "held")
                .values(credit_state="released")
            )
        if res.rowcount:
            shoot = db.get(Shoot, shoot_id)
            shoot_total_ms = int((datetime.now(UTC) - shoot.created_at).total_seconds() * 1000)
            shoot.performance = {**(shoot.performance or {}), "shoot_total_ms": shoot_total_ms}
            for attempt in db.scalars(
                select(GenerationAttempt).where(
                    GenerationAttempt.shoot_id == shoot_id, GenerationAttempt.selected.is_(True)
                )
            ):
                attempt.timings = {**(attempt.timings or {}), "shoot_total_ms": shoot_total_ms}
    emit(shoot_id, type="shoot", status=new_status)
    return new_status


def fail_shoot(shoot_id: uuid.UUID, reason: str) -> None:
    with sync_session() as db:
        db.execute(
            text("UPDATE outputs SET status='failed' WHERE shoot_id=:id AND status IN ('pending','generating')"),
            {"id": shoot_id},
        )
        shoot = db.get(Shoot, shoot_id)
        if shoot and shoot.status in ("queued", "processing"):
            cost = int(shoot.preset_snapshot.get("credits_per_image", 1))
            failed_held = db.scalars(
                select(Output).where(
                    Output.shoot_id == shoot_id,
                    Output.status == "failed",
                    Output.credit_state == "held",
                )
            ).all()
            for output in failed_held:
                ledger.release_for_output(db, shoot.workspace_id, shoot.id, output.id, cost)
                output.credit_state = "released"
            ok = db.scalar(
                select(func.count())
                .select_from(Output)
                .where(Output.shoot_id == shoot_id, Output.status.in_(("ready", "needs_review")))
            )
            shoot.status = "done" if ok else "failed"
            shoot.error = reason[:500]
            if not ok and shoot.finalized_at is None:
                ledger.release_remaining(db, shoot.workspace_id, shoot_id, note=f"failed: {reason[:80]}")
    emit(shoot_id, type="shoot", status="failed", error=reason)
