import logging
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, text

from app.ai.providers.base import PermanentProviderError, ProviderError
from app.core import storage
from app.core.cleaner import CleanerError
from app.core.config import settings
from app.db.models import Apparel, AuditLog, BlogPost, Output, Shoot
from app.db.session import sync_session
from app.modules.credits import output_credits
from app.modules.shoots import cleaning
from app.security.accounts import may_generate
from app.workers import pipeline, previews
from app.workers.celery_app import app

log = logging.getLogger("tasks")
MAX_RETRIES = 3


@app.task(name="maintenance.publish_due_blogs")
def publish_due_blogs():
    """Publish due CMS articles atomically; Celery beat checks once a minute."""
    now = datetime.now(UTC)
    with sync_session() as db:
        posts = db.scalars(
            select(BlogPost)
            .where(BlogPost.scheduled_at <= now, BlogPost.deleted_at.is_(None), BlogPost.status == "draft")
            .order_by(BlogPost.scheduled_at)
            .limit(100)
            .with_for_update(skip_locked=True)
        ).all()
        for post in posts:
            post.status = "published"
            post.published_at = post.scheduled_at or now
            post.scheduled_at = None
            if "draft_publication_at" in post.editorial:
                post.editorial = {key: value for key, value in post.editorial.items() if key != "draft_publication_at"}
            db.add(AuditLog(action="blog_schedule_published", entity="blog_post", entity_id=str(post.id)))
        return len(posts)


@app.task(name="Apparels.analyse", bind=True, max_retries=MAX_RETRIES)
def analyse_Apparel(self, Apparel_id: str):
    """Classification failure is FAILED, never a verified garment. Retry is an explicit customer action."""
    gid = uuid.UUID(Apparel_id)
    try:
        pipeline.analyse_Apparel(gid)
    except PermanentProviderError as exc:  # expired API key, bad request: retrying will not help
        pipeline.fail_Apparel_analysis(gid, str(exc))
    except ProviderError as exc:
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
    with sync_session() as db:  # the account may have been blocked while the job waited in the queue
        eligible = may_generate(db, db.scalar(select(Shoot.workspace_id).where(Shoot.id == sid)))
    if not eligible:
        pipeline.fail_shoot(sid, "This account cannot generate images right now")  # gives the held credits back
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
            owner = pipeline.claim_output(db, output_id)
        if not owner:
            return None
        try:
            # The keeper renews the lease (and the shoot heartbeat) while this process lives, even during a long
            # provider call. If the process dies, the lease expires and maintenance.sweep recovers the image.
            with pipeline.lease_keeper(output_id, owner, sid):
                pipeline.generate_output(sid, output_id, lease_owner=owner)
        except ProviderError as exc:  # temporary: the output stays 'generating' until requeue or fail below
            return ("retry", output_id, exc)
        except PermanentProviderError as exc:
            pipeline.fail_output(output_id, str(exc), lease_owner=owner)
            return ("spend_cap", output_id, exc) if "spend cap" in str(exc) else None
        except Exception as exc:  # unexpected bug: fail this image, keep going, surface in logs/Sentry
            log.exception("output %s crashed", output_id)
            pipeline.fail_output(
                output_id, f"internal error: {type(exc).__name__}: {str(exc)[:200]}", lease_owner=owner
            )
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
        owner = pipeline.claim_output(db, oid) if out else None
        if not owner:
            return
        shoot_id = out.shoot_id
        eligible = may_generate(db, out.workspace_id)
    if not eligible:
        pipeline.fail_output(oid, "This account cannot generate images right now", lease_owner=owner)
        pipeline.emit(shoot_id, type="output", output_id=output_id)
        return
    try:
        with pipeline.lease_keeper(oid, owner):
            pipeline.generate_output(shoot_id, oid, lease_owner=owner)
    except ProviderError as exc:
        with sync_session() as db:
            db.execute(
                text(
                    "UPDATE outputs SET status='pending', claim_owner=NULL, claimed_at=NULL, heartbeat_at=NULL, "
                    "lease_expires_at=NULL WHERE id=:id AND status='generating' AND claim_owner=:owner"
                ),
                {"id": oid, "owner": owner},
            )
        if self.request.retries < MAX_RETRIES:
            raise self.retry(exc=exc, countdown=2**self.request.retries * 10) from exc
        with sync_session() as db:
            owner = pipeline.claim_output(db, oid)
        if owner:
            pipeline.fail_output(oid, f"provider error: {exc}", lease_owner=owner)
    except Exception as exc:
        log.exception("regenerate %s failed", oid)
        pipeline.fail_output(oid, str(exc), lease_owner=owner)
    pipeline.emit(shoot_id, type="output", output_id=output_id)


@app.task(name="identities.process")
def process_model_identity(model_id: str, version: int):
    """Cut the views out of the photos uploaded for a model identity (app.identity.store.process)."""
    from app.identity import store

    return store.process(uuid.UUID(model_id), version)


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
@app.task(name="maintenance.dispatch_outbox")
def dispatch_outbox():
    """Backstop for the post-commit nudge: publishes every committed job the request could not publish."""
    from app.workers.outbox import dispatch_ready

    return dispatch_ready(limit=200)


# A shoot whose run was recovered this many times (shoots.attempts counts every claim) is failed and refunded.
MAX_SHOOT_ATTEMPTS = MAX_RETRIES + 1 + pipeline.MAX_LEASE_RECLAIMS


@app.task(name="maintenance.sweep")
def sweep():
    """Crash recovery (R2). Work whose worker died is handed back, not failed:
    1. generating outputs whose lease expired -> pending again (generation_meta.lease_reclaims + 1); after
       MAX_LEASE_RECLAIMS, or on a finalised shoot, -> failed and its credit returned.
       Rows from before leases (lease_expires_at NULL) fall back to updated_at + HEARTBEAT_TIMEOUT_MINUTES.
    2. processing shoots with a stale heartbeat, and queued shoots whose job never started -> shoots.run published
       again (claim_shoot takes the stale shoot over); after MAX_SHOOT_ATTEMPTS the shoot is failed and refunded.
    3. pending outputs of a finished shoot (a redo whose job or worker was lost) -> shoots.regenerate_output again.
    Every re-dispatch goes through the outbox with a fresh key; duplicates are harmless (compare-and-set claims).
    Also fails garment analyses that never finished and re-enqueues lost metadata-cleaning jobs."""
    from app.workers import outbox

    cutoff_min = settings.heartbeat_timeout_minutes
    keys, to_fail_shoots = [], []
    with sync_session() as db:
        expired = db.execute(
            text(
                "SELECT o.id, o.shoot_id, COALESCE((o.generation_meta->>'lease_reclaims')::int, 0) AS reclaims, "
                "s.finalized_at IS NOT NULL AS finalised FROM outputs o JOIN shoots s ON s.id = o.shoot_id "
                "WHERE o.status = 'generating' AND (o.lease_expires_at < now() OR (o.lease_expires_at IS NULL "
                "AND o.updated_at < now() - make_interval(mins => :mins))) FOR UPDATE OF o SKIP LOCKED"
            ),
            {"mins": cutoff_min},
        ).all()
        reclaimed = failed = 0
        for row in expired:
            if row.reclaims >= pipeline.MAX_LEASE_RECLAIMS or row.finalised:
                db.execute(
                    text(
                        "UPDATE outputs SET status = 'failed', updated_at = now(), "
                        'qa_details = qa_details || \'{"error": "worker lost (lease expired)"}\', '
                        "claim_owner = NULL, claimed_at = NULL, heartbeat_at = NULL, lease_expires_at = NULL "
                        "WHERE id = :id"
                    ),
                    {"id": row.id},
                )
                output_credits.release_failed(db, row.id, note="worker lost")
                pipeline.capture_output(db, row.id, "generation_failed", extra={"failure_code": "WORKER_LOST"})
                failed += 1
            else:
                db.execute(
                    text(
                        "UPDATE outputs SET status = 'pending', updated_at = now(), "
                        "generation_meta = generation_meta || jsonb_build_object('lease_reclaims', CAST(:n AS int)), "
                        "claim_owner = NULL, claimed_at = NULL, heartbeat_at = NULL, lease_expires_at = NULL "
                        "WHERE id = :id"
                    ),
                    {"id": row.id, "n": row.reclaims + 1},
                )
                reclaimed += 1

        stale = db.execute(
            text(
                "SELECT id, workspace_id, attempts, priority FROM shoots WHERE "
                "(status = 'processing' AND heartbeat_at < now() - make_interval(mins => :mins)) OR "
                "(status = 'queued' AND created_at < now() - make_interval(mins => :mins) AND NOT EXISTS ("
                "  SELECT 1 FROM job_outbox j WHERE j.published_at IS NULL AND j.job_type = 'shoots.run' "
                "  AND j.payload->>'shoot_id' = CAST(shoots.id AS text)))"
            ),
            {"mins": cutoff_min},
        ).all()
        for shoot in stale:
            if shoot.attempts >= MAX_SHOOT_ATTEMPTS:
                to_fail_shoots.append(shoot.id)
                continue
            key = outbox.recovery_key(f"shoots.run:{shoot.id}")
            outbox.add(
                db,
                job_type="shoots.run",
                kwargs={"shoot_id": str(shoot.id)},
                queue=shoot.priority or "realtime",
                logical_key=key,
                workspace_id=shoot.workspace_id,
            )
            keys.append(key)

        lost_redos = db.execute(
            text(
                "SELECT o.id, o.workspace_id, s.priority FROM outputs o JOIN shoots s ON s.id = o.shoot_id "
                "WHERE o.status = 'pending' AND s.status IN ('done', 'failed') AND s.finalized_at IS NULL "
                "AND o.updated_at < now() - make_interval(mins => :mins)"
            ),
            {"mins": cutoff_min},
        ).all()
        for out in lost_redos:
            key = outbox.recovery_key(f"shoots.regenerate_output:{out.id}")
            outbox.add(
                db,
                job_type="shoots.regenerate_output",
                kwargs={"output_id": str(out.id)},
                queue="exports" if out.priority == "exports" else "realtime",
                logical_key=key,
                workspace_id=out.workspace_id,
            )
            keys.append(key)

    for sid in to_fail_shoots:
        pipeline.fail_shoot(sid, "worker lost repeatedly (no heartbeat)")
    outbox.nudge(*keys)
    for gid in pipeline.stuck_Apparels():
        pipeline.fail_Apparel_analysis(gid, "timed out (analysis task lost)")
    for oid in cleaning.stuck_outputs():
        enqueue_clean(oid)
    if settings.intelligence_enabled:
        try:
            from app.intelligence.events import recover_events
            recover_events()
        except Exception:
            log.warning("Optional intelligence recovery unavailable; generation recovery continues", exc_info=True)
    try:
        from app.identity import store as identity_store

        identity_store.requeue_stuck()
    except Exception:  # its own feature: never stops the recovery of shoots
        log.exception("could not requeue model identity processing")
    return {
        "reclaimed_outputs": reclaimed,
        "failed_outputs": failed,
        "recovered_shoots": len(stale) - len(to_fail_shoots),
        "failed_shoots": len(to_fail_shoots),
        "recovered_redos": len(lost_redos),
    }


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
        pipeline.release_connection(db)  # the deletes are storage calls; the new source_keys commit at the end
        for g in Apparels:
            if (g.Apparel_json or {}).get("verification"):
                # Retain the proof and immutable masters. Raw-upload retirement must not rewrite
                # source_keys or change the verification snapshot pinned to existing shoots.
                from app.ai.garment_analysis import require_verified
                try:
                    proof = require_verified(g)
                except Exception:
                    continue  # never bless a changed source as part of housekeeping
                g.Apparel_json = {**g.Apparel_json, "retired_source_hashes": proof["source_hashes"]}
                db.commit()  # durable retirement record before removing any raw bytes
                for key in g.source_keys:
                    try:
                        storage.internal.delete_object(Bucket=settings.s3_bucket, Key=key)
                    except Exception:
                        log.warning("could not delete %s", key)
                continue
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


@app.task(name="maintenance.security")
def security_maintenance():
    """Sends security mail, ends expired restrictions, records rate-limit signals and removes old security records."""
    from app.security.jobs import run

    return run()
