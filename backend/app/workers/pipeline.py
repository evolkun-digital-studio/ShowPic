"""The shoot pipeline. Every state change is a compare-and-set, so a sweeper, a retry and a redelivered
task can never overwrite each other's work or charge twice."""

import logging
import random
import time
import uuid
from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import func, select, text, update
from sqlalchemy.orm import Session

from app.ai import imaging, prompts, qa
from app.ai.providers.base import GenerationRequest, PermanentProviderError, ProviderError
from app.ai.router import route
from app.core import storage
from app.core.config import settings
from app.core.redis import publish_shoot_event
from app.db.models import Apparel, BrandModel, Output, ProviderCall, Shoot
from app.db.session import sync_session
from app.modules.credits import ledger

log = logging.getLogger("pipeline")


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


def claim_output(db: Session, output_id: uuid.UUID) -> bool:
    res = db.execute(
        update(Output)
        .where(Output.id == output_id, Output.status == "pending")
        .values(status="generating", updated_at=func.now())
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


# ---------------------------------------------------------------- Apparel analysis
def analyse_Apparel(Apparel_id: uuid.UUID) -> None:
    with sync_session() as db:
        g = db.get(Apparel, Apparel_id)
        if not g or g.status not in ("analysing", "uploaded"):
            return
        raw = storage.get_bytes(g.source_keys[0])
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
        # Only hard issues reject; warnings are stored in input_quality and shown to the user
        g.status = "rejected" if quality["issues"] else "ready"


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


def _generate_with_fallback(shoot: Shoot, req: GenerationRequest):
    """Try each (provider, model) on the route. Temporary errors move to the next; the last one is raised."""
    last_exc: Exception | None = None
    for provider, model in route(shoot.preset_snapshot.get("model_route", "final")):
        req.model = model
        try:
            result = provider.generate(req)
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


REF_ROLE_ORDER = ("model", "outfit", "pose")
MAX_INPUT_IMAGES = 8  # product + brand model / reference images sent to the provider
MAX_BRAND_MODEL_REFS = 3


def clean_reference_key(key: str) -> str:
    return key.rsplit(".", 1)[0] + "-clean.png"


def prepare_references(shoot_id: uuid.UUID) -> list[dict]:
    """Re-encode each shoot reference once (strips metadata, max 2048 px) and store "<key>-clean.png".
    Idempotent: references that already have a clean_key are skipped. Returns the updated list."""
    with sync_session() as db:
        shoot = db.get(Shoot, shoot_id)
        refs = [dict(r) for r in (shoot.references or [])]
        todo = [r for r in refs if not r.get("clean_key")]
        if not todo:
            return refs
        for r in todo:
            try:
                clean_png, _ = imaging.reencode(storage.get_bytes(r["key"]))
            except Exception as exc:
                raise PermanentProviderError(f"{r['role']} reference image could not be read") from exc
            r["clean_key"] = clean_reference_key(r["key"])
            storage.put_bytes(r["clean_key"], clean_png)
        shoot.references = refs  # new list, so the JSONB change is saved
    return refs


def provider_inputs(brand_model_pngs: list[bytes], refs: list[dict]):
    """Fixed order after the product: brand model photos, then model, outfit and pose references, capped so
    the product plus these is at most MAX_INPUT_IMAGES. Returns (pngs, labels incl. PRODUCT, references used)."""
    labels = [prompts.PRODUCT]
    pngs: list[bytes] = []
    for png in brand_model_pngs[:MAX_BRAND_MODEL_REFS]:
        pngs.append(png)
        labels.append(prompts.BRAND_MODEL)
    used = []
    for role in REF_ROLE_ORDER:
        for r in refs:
            if r["role"] != role or len(labels) >= MAX_INPUT_IMAGES:
                continue
            pngs.append(storage.get_bytes(r["clean_key"]))
            labels.append(prompts.REF_LABELS[role])
            used.append({"key": r["key"], "role": role})
    return pngs, labels, used


def generate_output(shoot_id: uuid.UUID, output_id: uuid.UUID) -> str:
    """Generate one image, QA it, retry once with a new seed if it fails QA. Returns final output status.
    Caller must already have claimed the output (status 'generating').
    Redo goes through here too, so it reuses the shoot's mode and stored (already cleaned) references."""
    with sync_session() as db:
        reference_mode = db.get(Shoot, shoot_id).prompt_mode == "reference"
    # Only reference mode sends reference images; the other modes never load them
    references = prepare_references(shoot_id) if reference_mode else []
    with sync_session() as db:
        shoot = db.get(Shoot, shoot_id)
        from app.ai.tools import registry

        engine = registry[shoot.tool]() if shoot.tool != "photoshoot" else None
        if engine:
            import io

            from PIL import Image

            params = engine.Params.model_validate(shoot.params)
            output = db.get(Output, output_id)
            if not engine.local and _spend_today(db) >= settings.daily_ai_spend_cap_usd:
                raise PermanentProviderError("daily AI spend cap reached")
            engine.position = output.position
            engine.category = shoot.preset_snapshot.get("category")
            engine.png = storage.get_bytes(shoot.source_keys[0])
            engine.refs = [storage.get_bytes(k) for k in shoot.source_keys[1:]]
            if shoot.brand_model_id:
                model = db.get(BrandModel, shoot.brand_model_id)
                engine.refs.extend(imaging.reencode(storage.get_bytes(k))[0] for k in model.reference_keys[:3])
                engine.attributes = model.attributes
            if hasattr(engine, "prepare"):  # tools that choose extra inputs per image (scenario shoot)
                engine.prepare(db, shoot, output)
            image_labels, refs_used = ["source"], shoot.source_keys[1:]
        else:
            apparel = db.get(Apparel, shoot.Apparel_id)
            bm = db.get(BrandModel, shoot.brand_model_id) if shoot.brand_model_id else None
            if _spend_today(db) >= settings.daily_ai_spend_cap_usd:
                raise PermanentProviderError("daily AI spend cap reached")
            Apparel_png = storage.get_bytes(apparel.clean_key)
            bm_pngs = [
                imaging.to_png(imaging.load(storage.get_bytes(k)))
                for k in (bm.reference_keys if bm else [])[:MAX_BRAND_MODEL_REFS]
            ]
            refs, image_labels, refs_used = provider_inputs(bm_pngs, references)
            position = db.get(Output, output_id).position
            prompt = prompts.build_prompt(
                shoot.preset_snapshot,
                apparel.Apparel_json,
                {"attributes": bm.attributes} if bm else None,
                mode=shoot.prompt_mode,
                custom_prompt=shoot.custom_prompt,
                position=position,
                look=shoot.look,
                image_labels=image_labels,
                model_ref_mode=shoot.model_ref_mode,
                reference_note=shoot.custom_prompt if reference_mode else None,
            )
            if prompts.REALISM_RULES not in prompt:
                prompt += "\n" + prompts.REALISM_RULES
            prompt += "\nPRESERVE: " + registry["ai_model_tryon"].preserve
            g_json, g_category = apparel.Apparel_json, apparel.category
            g_sig = Apparel_reference_signature(Apparel_png)
            preset_kind = shoot.preset_snapshot.get("kind", "studio")

    best = None
    qa_attempts = []
    total_generation_cost = Decimal("0")
    for attempt in range(1 if engine and engine.local else 2):  # first try + one QA retry with a new seed
        heartbeat(shoot_id)
        seed = random.randint(1, 2**31 - 1)
        if engine:
            output.seed = seed
            png, result = engine.run(shoot, output, params)
            prompt = engine.text
            if engine.local:
                with sync_session() as db:
                    _record_call(db, shoot, "generate", "local", engine.name, result)
            qa_started = time.perf_counter()
            with Image.open(io.BytesIO(png)) as image:
                report = engine.qa(shoot, image, params)
        else:
            req = GenerationRequest(
                prompt=prompt,
                Apparel_png=Apparel_png,
                reference_pngs=refs,
                size=settings.image_size,
                quality=settings.image_quality,
                seed=seed,
                preset_kind=shoot.preset_snapshot.get("kind", "studio"),
            )
            result = _generate_with_fallback(shoot, req)
            qa_started = time.perf_counter()
            report = qa.score(
                g_json, g_sig, imaging.load(result.image_png), preset_kind=preset_kind, category=g_category
            )
        qa_attempts.append({
            "index": attempt + 1,
            "score": report["score"],
            "qa_latency_ms": round((time.perf_counter() - qa_started) * 1000),
            "generation_latency_ms": result.latency_ms,
            "provider": result.provider,
            "model": result.model,
            "cost_usd": str(result.cost_usd),
            "mask_source": report.get("mask_source"),
            "mask_coverage": report.get("mask_coverage"),
        })
        total_generation_cost += Decimal(str(result.cost_usd))
        candidate = (report["score"], result, report, seed, attempt)
        if best is None or candidate[0] > best[0]:
            best = candidate
        if report["score"] >= settings.qa_pass_threshold:
            break

    score, result, report, seed, attempt = best
    status = qa_status(score)

    with sync_session() as db:
        out = db.get(Output, output_id)
        key = storage.output_key(shoot.workspace_id, shoot.id, out.position)
        storage.put_bytes(key, result.image_png)
        # compare-and-set: if the sweeper already failed this output, discard our result
        res = db.execute(
            update(Output)
            .where(Output.id == output_id, Output.status == "generating")
            .values(
                status=status,
                image_key=key,
                qa_score=score,
                qa_details=qa_details(
                    report,
                    qa_version="colour-palette-v1",
                    attempts=len(qa_attempts),
                    selected_attempt=attempt + 1,
                    candidate_attempts=qa_attempts,
                ),
                signature=report.get("signature"),
                model=result.model,
                provider=result.provider,
                prompt=prompt,
                seed=seed,
                generation_meta={
                    "prompt_version": prompts.PROMPT_VERSION,
                    "preset": shoot.preset_snapshot.get("slug"),
                    "preset_version": shoot.preset_snapshot.get("version"),
                    "prompt_mode": shoot.prompt_mode,
                    "look": shoot.look,
                    "model_ref_mode": shoot.model_ref_mode,
                    "references": refs_used,
                    "input_images": image_labels,
                    **result.meta,
                    **(getattr(engine, "extra_meta", None) or {}),
                },
                cost_usd=Output.cost_usd + total_generation_cost,
                updated_at=func.now(),
            )
            .execution_options(synchronize_session=False)
        )
        if res.rowcount == 0:
            return "discarded"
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

    g_sig = Apparel_reference_signature(storage.get_bytes(clean_key))
    report = qa.score(
        g_json, g_sig, imaging.load(storage.get_bytes(image_key)), preset_kind=preset_kind, category=g_category
    )
    status = qa_status(report["score"])
    keep = {
        k: old_details[k]
        for k in ("attempts", "selected_attempt", "candidate_attempts")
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


def fail_output(output_id: uuid.UUID, reason: str) -> None:
    with sync_session() as db:
        db.execute(
            update(Output)
            .where(Output.id == output_id, Output.status == "generating")
            .values(status="failed", qa_details={"error": reason[:500]}, updated_at=func.now())
        )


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
            shoot.finalized_at = datetime.now(UTC)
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
            ok = db.scalar(
                select(func.count())
                .select_from(Output)
                .where(Output.shoot_id == shoot_id, Output.status.in_(("ready", "needs_review")))
            )
            shoot.status = "done" if ok else "failed"
            shoot.error = reason[:500]
            if not ok and shoot.finalized_at is None:
                ledger.release_remaining(db, shoot.workspace_id, shoot_id, note=f"failed: {reason[:80]}")
                shoot.finalized_at = datetime.now(UTC)
    emit(shoot_id, type="shoot", status="failed", error=reason)
