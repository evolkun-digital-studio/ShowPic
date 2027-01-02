"""Short DB transactions around asynchronous worker stages; fenced by analysis run ID."""
import json
import logging
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

from sqlalchemy import update

from app.ai import garment_analysis as vision, imaging
from app.core import storage
from app.core.config import settings
from app.core.redis import sync_redis
from app.db.models import Apparel
from app.db.session import sync_session

log = logging.getLogger(__name__)


def _write(gid, run, stage, data, **fields):
    data = {**data, "stage_changed_at": datetime.now(UTC).isoformat()}
    if stage in vision.TERMINAL and "timings" not in data:
        data["timings"] = {"total_ms": round((datetime.now(UTC) - datetime.fromisoformat(
            data["scan_started_at"])).total_seconds() * 1000)}
    with sync_session() as db:
        result = db.execute(update(Apparel).where(
            Apparel.id == gid, Apparel.status.in_(vision.ACTIVE),
            Apparel.Apparel_json["analysis_run"].astext == run,
        ).values(status=stage, Apparel_json=data, **fields))
        if result.rowcount and stage == "VERIFIED" and settings.intelligence_enabled:
            try:
                with db.begin_nested():
                    from app.workers.outbox import add
                    add(db, job_type="intelligence.embed_garment", kwargs={"garment_id": str(gid)},
                        queue="intelligence", logical_key=f"intelligence.embed:{gid}:{run}")
            except Exception:
                log.warning("Optional embedding dispatch unavailable; garment remains verified", exc_info=True)
    if not result.rowcount:
        raise RuntimeError("Analysis superseded")
    return data


def _infer_cached(images, workspace, details=False):
    key = "garment-analysis:" + vision.digest(json.dumps([
        str(workspace), settings.garment_vision_model, vision.POLICY_VERSION, "garment-profile-v1",
        "scan-prompt-2027-01-02",
        details, *[vision.digest(raw) for raw in images],
    ]).encode())
    schema = vision.Verification if details else vision.Observation
    try:
        cached = sync_redis.get(key)
        if cached:
            return schema.model_validate_json(cached)
    except Exception:
        pass  # Cache availability must never decide eligibility.
    result = vision.infer(images, details=details)
    try:
        sync_redis.setex(key, 3600, result.model_dump_json())
    except Exception:
        pass
    return result


def analyse(gid):
    started = time.perf_counter()
    run = str(uuid.uuid4())
    with sync_session() as db:
        # Atomic claim prevents duplicate Celery deliveries from running inference twice.
        row = db.execute(update(Apparel).where(Apparel.id == gid, Apparel.status == "UPLOADED")
                         .values(status="SCANNING").returning(Apparel)).scalar_one_or_none()
        if row is None:
            return
        data = {**row.Apparel_json, "analysis_run": run, "scan_started_at": datetime.now(UTC).isoformat()}
        row.Apparel_json = data
        keys, workspace = list(row.source_keys), row.workspace_id
        version = data["asset_version"]
    try:
        raws = [storage.get_bytes(key) for key in keys]
        hashes = [vision.digest(raw) for raw in raws]
        # Decode the full original once. Only the classification copies are reduced.
        images = [imaging.load(raw) for raw in raws]
        data = _write(gid, run, "CLASSIFYING", data)
        with ThreadPoolExecutor(max_workers=1) as pool:
            quality_future = pool.submit(lambda: [imaging.input_quality(img) for img in images])
            first = _infer_cached([raws[0]], workspace)
            classification_ms = round((time.perf_counter() - started) * 1000)
            initial = vision.decide(first)
            if initial.rejection_reason != "VERIFICATION_REQUIRED":
                data["analysis"] = initial.model_dump()
                data["timings"] = {"classification_ms": classification_ms,
                                   "total_ms": round((time.perf_counter() - started) * 1000)}
                _write(gid, run, initial.status, data, input_quality={"ok": False,
                       "issues": [initial.rejection_reason], "warnings": []})
                return
            data = _write(gid, run, "ANALYSING", data)
            second = _infer_cached(raws, workspace, details=True)
            decision = vision.decide(first, second.observation, view_count=len(raws))
            data["analysis"] = {**decision.model_dump(), **second.details.model_dump(), "can_proceed": False}
            # Publish QUALITY_CHECK only once visual identity and detail reading have completed.
            data = _write(gid, run, "QUALITY_CHECK", data)
            qualities = quality_future.result()
        # A recognizable low-resolution product can carry a warning. Tiny images remain unusable.
        for img, view_quality in zip(images, qualities):
            if ("too_small" in view_quality["issues"] and min(img.size) >= settings.garment_min_recognizable_side
                    and second.observation.usable is True):
                view_quality["issues"].remove("too_small")
                view_quality["warnings"].append("low_resolution")
                view_quality["ok"] = not view_quality["issues"]
        quality = {**qualities[0], "views": qualities,
                   "visual": second.observation.model_dump(include={
                       "background_interference", "cropped", "occluded", "compression_artifacts", "logo_visible"})}
        quality["issues"] = sorted({i for q in qualities for i in q["issues"]})
        quality["warnings"] = sorted({i for q in qualities for i in q["warnings"]}
                                     | {name for name, present in quality["visual"].items()
                                        if present is True and name != "logo_visible"})
        quality["ok"] = not quality["issues"]
        stage = "VERIFIED" if decision.can_proceed and quality["ok"] else (
            "REJECTED" if quality["issues"] else decision.status)
        if stage != "VERIFIED":
            data["analysis"]["can_proceed"] = False
            if quality["issues"]:
                data["analysis"].update(status="REJECTED", rejection_reason="IMAGE_QUALITY")
            else:
                quality["issues"] = [decision.rejection_reason]
            _write(gid, run, stage, data, input_quality=quality)
            return
        if not settings.use_mock_ai:
            from app.ai.providers.openai_provider import moderate_image
            if any(moderate_image(imaging.provider_image(raw, 1024)[0])["flagged"] for raw in raws):
                data["analysis"].update(status="REJECTED", can_proceed=False, rejection_reason="MODERATION")
                _write(gid, run, "REJECTED", data, input_quality={**quality, "ok": False, "issues": ["moderation"]})
                return
        # Client upload URLs can overwrite their original key. Masters have new, server-only write keys.
        masters = [imaging.to_png(img) for img in images]
        master_keys = [f"ws/{workspace}/garment-assets/{gid}/{version}/{i}.png" for i in range(len(images))]
        for key, master in zip(master_keys, masters):
            storage.put_bytes(key, master)
        if hashes != [vision.digest(storage.get_bytes(k)) for k in keys]:
            raise RuntimeError("Source image changed during analysis")
        category = vision.GENERATION_CATEGORY[first.subcategory]
        data.update(category=category, colours=imaging.dominant_colours(images[0]),
                    analysed_at=datetime.now(UTC).isoformat())
        if len(master_keys) > 1:
            data.update(view="back", back_source_key=master_keys[1])
        data["verification"] = {
            "garment_id": str(gid), "workspace_id": str(workspace), "user_id": data["uploaded_by"],
            "asset_version": version, "source_keys": keys, "source_hashes": hashes,
            "model_version": settings.garment_vision_model, "policy_version": vision.POLICY_VERSION,
            "generation_category": category, "clean_key": master_keys[0], "clean_hash": vision.digest(masters[0]),
            "back_key": master_keys[1] if len(masters) > 1 else None,
            "back_hash": vision.digest(masters[1]) if len(masters) > 1 else None,
        }
        data["timings"] = {"classification_ms": classification_ms,
                           "total_ms": round((time.perf_counter() - started) * 1000)}
        data["analysis"]["can_proceed"] = True
        from app.intelligence.garment import profile
        data["intelligence_profile"] = profile(data["analysis"], quality)
        _write(gid, run, "VERIFIED", data, input_quality=quality,
               clean_key=master_keys[0], category=category, signature=imaging.signature(images[0]))
        log.info("garment_scan garment=%s timings=%s", gid, data["timings"])
    except Exception:
        # Fence failure too: a stale worker cannot fail a newer scan.
        data["analysis"] = {**data.get("analysis", {}), "status": "NEEDS_REVIEW", "can_proceed": False,
                            "rejection_reason": "ANALYSIS_UNAVAILABLE"}
        data["timings"] = {"total_ms": round((time.perf_counter() - started) * 1000)}
        with sync_session() as db:
            db.execute(update(Apparel).where(Apparel.id == gid, Apparel.status.in_(vision.ACTIVE),
                       Apparel.Apparel_json["analysis_run"].astext == run).values(
                           status="FAILED", Apparel_json=data,
                           input_quality={"ok": False, "issues": ["analysis_unavailable"]}))
        log.exception("Garment scan failed for %s", gid)
