import logging
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, text

from app.ai.providers.base import PermanentProviderError, ProviderError
from app.core import storage
from app.core.cleaner import CleanerError
from app.core.config import settings
from app.db.models import Apparel, Output, Shoot
from app.db.session import sync_session
from app.modules.credits import output_credits
from app.modules.shoots import cleaning
from app.workers import pipeline, previews
from app.workers.celery_app import app

log = logging.getLogger("tasks")
MAX_RETRIES = 3


@app.task(name="Apparels.analyse", bind=True, max_retries=MAX_RETRIES)
def analyse_Apparel(self, Apparel_id: str):
    """Every way out ends the analysis (ready, rejected, or rejected with analysis_unavailable). It is never
    left 'analysing', which would keep the upload screen waiting forever."""
    gid = uuid.UUID(Apparel_id)
    try:
        pipeline.analyse_Apparel(gid)
    except PermanentProviderError as exc:  # expired API key, bad request: retrying will not help
        pipeline.fail_Apparel_analysis(gid, str(exc))
    except ProviderError as exc:
        if self.request.retries < MAX_RETRIES:
            raise self.retry(exc=exc, countdown=2**self.request.retries * 5) from exc
        pipeline.fail_Apparel_analysis(gid, f"provider unavailable: {exc}")
    except Exception as exc:
        log.exception("analysis of %s failed", gid)
        pipeline.fail_Apparel_analysis(gid, f"{type(exc).__name__}: {exc}")


@app.task(name="shoots.run", bind=True, max_retries=MAX_RETRIES)
def run_shoot(self, shoot_id: str):
    sid = uuid.UUID(shoot_id)
    if not pipeline.claim_shoot(sid):
        log.info("shoot %s not claimable (already running or finished)", sid)
        return
    pipeline.emit(sid, type="shoot", status="processing")

    with sync_session() as db:
        pending = db.scalars(
            select(Output.id).where(Output.shoot_id == sid, Output.status == "pending").order_by(Output.position)
        ).all()
        priority = db.scalar(select(Shoot.priority).where(Shoot.id == sid)) or "realtime"

    # Per-image checkpoints: images already finished are never regenerated on retry.
    # Images are independent provider calls, so they run in parallel (SHOOT_PARALLEL_IMAGES at a time):
    # a shoot takes about as long as its slowest image instead of the sum of all of them.
    def run_one(output_id):
        with sync_session() as db:
            if not pipeline.claim_output(db, output_id):
                return None
        try:
            pipeline.generate_output(sid, output_id)
        except ProviderError as exc:  # temporary: the output stays 'generating' until requeue or fail below
            return ("retry", output_id, exc)
        except PermanentProviderError as exc:
            pipeline.fail_output(output_id, str(exc))
            return ("spend_cap", output_id, exc) if "spend cap" in str(exc) else None
        except Exception as exc:  # unexpected bug: fail this image, keep going, surface in logs/Sentry
            log.exception("output %s crashed", output_id)
            pipeline.fail_output(output_id, f"internal error: {type(exc).__name__}: {str(exc)[:200]}")
        return None

    # realtime: SHOOT_PARALLEL_IMAGES; batch / exports: SHOOT_PARALLEL_IMAGES_BATCH
    parallel = settings.shoot_parallel_images if priority == "realtime" else settings.shoot_parallel_images_batch
    workers = max(1, min(parallel, len(pending)))
    with ThreadPoolExecutor(max_workers=workers, thread_name_prefix=f"shoot-{sid.hex[:8]}") as pool:
        problems = [r for r in pool.map(run_one, pending) if r]

    if any(kind == "spend_cap" for kind, _, _ in problems):
        pipeline.fail_shoot(sid, str(next(exc for kind, _, exc in problems if kind == "spend_cap")))
        return
    retryable = [(oid, exc) for kind, oid, exc in problems if kind == "retry"]
    if retryable:
        if self.request.retries < MAX_RETRIES:
            pipeline.requeue_shoot(sid)  # only the failed images go back to pending; finished ones are kept
            exc = retryable[0][1]
            raise self.retry(exc=exc, countdown=2**self.request.retries * 10) from exc
        for oid, exc in retryable:
            pipeline.fail_output(oid, f"provider error: {exc}")

    pipeline.finish_shoot(sid)


@app.task(name="shoots.regenerate_output", bind=True, max_retries=MAX_RETRIES)
def regenerate_output(self, output_id: str):
    oid = uuid.UUID(output_id)
    with sync_session() as db:
        out = db.get(Output, oid)
        if not out or not pipeline.claim_output(db, oid):
            return
        shoot_id = out.shoot_id
    try:
        pipeline.generate_output(shoot_id, oid)
    except ProviderError as exc:
        with sync_session() as db:
            db.execute(text("UPDATE outputs SET status='pending' WHERE id=:id AND status='generating'"), {"id": oid})
        if self.request.retries < MAX_RETRIES:
            raise self.retry(exc=exc, countdown=2**self.request.retries * 10) from exc
        with sync_session() as db:
            pipeline.claim_output(db, oid)
        pipeline.fail_output(oid, f"provider error: {exc}")
    except Exception as exc:
        log.exception("regenerate %s failed", oid)
        pipeline.fail_output(oid, str(exc))
    pipeline.emit(shoot_id, type="output", output_id=output_id)


# ---------------------------------------------------------------- exports
@app.task(name="exports.clean_output", bind=True, max_retries=MAX_RETRIES)
def clean_output(self, output_id: str):
    """Kept image -> metadata cleaner -> ws/{workspace}/clean/... (clean_status none/failed -> cleaning -> clean).
    Retried 3x with backoff on any failure; then clean_status='failed' and a download retries synchronously."""
    oid = uuid.UUID(output_id)
    row = cleaning.claim(oid, retrying=self.request.retries > 0)
    if row is None:
        return "skipped"  # not kept, already clean, or another worker is on it
    try:
        key = cleaning.make_clean_copy(row.workspace_id, row.shoot_id, row.position, row.image_key)
    except Exception as exc:
        reason = str(exc) if isinstance(exc, CleanerError) else f"internal error: {type(exc).__name__}"
        if self.request.retries < MAX_RETRIES:
            log.warning("clean %s failed (attempt %s): %s", oid, self.request.retries + 1, reason)
            raise self.retry(exc=exc, countdown=2**self.request.retries * 5) from exc
        log.error("clean %s failed for good: %s", oid, reason)
        cleaning.mark_failed(oid, row.shoot_id, reason)
        return "failed"
    cleaning.finish(oid, row.shoot_id, key)
    return "clean"


def enqueue_clean(output_id) -> None:
    clean_output.apply_async(args=[str(output_id)], queue="exports")


# ---------------------------------------------------------------- maintenance (Celery beat)
@app.task(name="maintenance.sweep")
def sweep():
    """Any shoot with no heartbeat for HEARTBEAT_TIMEOUT_MINUTES is failed (keeping finished images) and refunded.
    Also re-enqueues kept images whose metadata-free copy was never made or whose cleaning worker died."""
    cutoff = datetime.now(UTC) - timedelta(minutes=settings.heartbeat_timeout_minutes)
    with sync_session() as db:
        stuck = db.scalars(select(Shoot.id).where(Shoot.status == "processing", Shoot.heartbeat_at < cutoff)).all()
        timed_out = (
            db.execute(
                text("""UPDATE outputs SET status='failed', qa_details = qa_details || '{"error":"timed out"}'
                           WHERE status='generating' AND updated_at < :cutoff RETURNING id"""),
                {"cutoff": cutoff},
            )
            .scalars()
            .all()
        )
        for oid in timed_out:  # same transaction: each timed-out image returns its credit exactly once
            output_credits.release_failed(db, oid, note="timed out")
    for sid in stuck:
        pipeline.fail_shoot(sid, "timed out (no worker heartbeat)")
    for gid in pipeline.stuck_Apparels():
        pipeline.fail_Apparel_analysis(gid, "timed out (analysis task lost)")
    for oid in cleaning.stuck_outputs():
        enqueue_clean(oid)
    return len(stuck)


@app.task(name="maintenance.auto_finalize")
def auto_finalize(days: int = 7):
    """Release unkept credits for shoots nobody finalised within `days`."""
    cutoff = datetime.now(UTC) - timedelta(days=days)
    n = 0
    with sync_session() as db:
        shoots = db.scalars(
            select(Shoot).where(
                Shoot.status.in_(("done", "failed")), Shoot.finalized_at.is_(None), Shoot.updated_at < cutoff
            )
        ).all()
        for s in shoots:
            output_credits.release_unkept(db, s.workspace_id, s.id, note="auto-finalised")
            s.finalized_at = datetime.now(UTC)
            n += 1
    return n


@app.task(name="maintenance.rescore_outputs")
def rescore_outputs():
    """Re-run QA on every stored image with the current QA (no regeneration, no AI cost).
    Manual: docker compose exec worker celery -A app.workers.celery_app call maintenance.rescore_outputs
    The summary goes to the worker log (there is no result backend)."""
    with sync_session() as db:
        rows = db.execute(
            select(Output.id, Output.status, Output.qa_score)
            .where(Output.image_key.is_not(None), Output.status.in_(("ready", "needs_review", "failed")))
            .order_by(Output.created_at)
        ).all()
    summary = {
        "candidates": len(rows),
        "rescored": 0,
        "skipped": 0,
        "errors": 0,
        "status_changed": 0,
        "transitions": {},
    }
    for oid, old_status, old_score in rows:
        try:
            new_status = pipeline.rescore_output(oid)
        except Exception:
            log.exception("rescore %s failed", oid)
            summary["errors"] += 1
            continue
        if new_status is None:
            summary["skipped"] += 1
            continue
        summary["rescored"] += 1
        if new_status != old_status:
            summary["status_changed"] += 1
            key = f"{old_status}->{new_status}"
            summary["transitions"][key] = summary["transitions"].get(key, 0) + 1
        log.info("rescored %s: %s %.2f -> %s", oid, old_status, float(old_score or 0), new_status)
    log.info("rescore_outputs summary: %s", summary)
    return summary


@app.task(name="maintenance.cleanup_uploads")
def cleanup_uploads(days: int = 30):
    """Raw uploads are deleted after 30 days; the re-encoded clean copy stays for redos and audits."""
    cutoff = datetime.now(UTC) - timedelta(days=days)
    with sync_session() as db:
        Apparels = db.scalars(select(Apparel).where(Apparel.created_at < cutoff, Apparel.clean_key.is_not(None))).all()
        for g in Apparels:
            raw = [k for k in g.source_keys if not k.endswith("-clean.png")]
            for key in raw:
                try:
                    storage.internal.delete_object(Bucket=settings.s3_bucket, Key=key)
                except Exception:
                    log.warning("could not delete %s", key)
            g.source_keys = [g.clean_key]


@app.task(name="maintenance.build_previews")
def build_previews(force: bool = False, limit: int | None = None):
    """Backfill protected renditions (watermarked preview + clean display copy) for outputs made before they existed.
    Run once after deploying migration 0008:
      docker compose exec worker celery -A app.workers.celery_app call maintenance.build_previews
    or synchronously:
      docker compose exec worker python -c "from app.workers.tasks import build_previews as b; print(b())"
    Without force it builds missing renditions and rebuilds previews of an older PREVIEW_VERSION;
    force=True rebuilds every output (e.g. after changing the watermark settings)."""
    with sync_session() as db:
        q = select(Output).where(Output.image_key.is_not(None)).order_by(Output.created_at)
        ids = [o.id for o in db.scalars(q).all() if force or previews.outdated(o)]
        ids = ids[:limit] if limit else ids
    summary = {"candidates": len(ids), "built": 0, "skipped": 0, "errors": 0}
    for oid in ids:
        try:
            summary["built" if previews.ensure(oid, force=force) else "skipped"] += 1
        except Exception:
            log.exception("preview for %s failed", oid)
            summary["errors"] += 1
    log.info("build_previews summary: %s", summary)
    return summary


@app.task(name="maintenance.refresh_preview")
def refresh_preview(output_id: str):
    """Rebuild one outdated preview (enqueued by the API when it serves a preview of an older PREVIEW_VERSION)."""
    return previews.ensure(uuid.UUID(output_id))
