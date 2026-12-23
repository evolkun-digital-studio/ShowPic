import logging
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select, text

from app.ai.providers.base import PermanentProviderError, ProviderError
from app.core import storage
from app.core.cleaner import CleanerError
from app.core.config import settings
from app.db.models import Apparel, Output, Shoot
from app.db.session import sync_session
from app.modules.credits import ledger
from app.modules.shoots import cleaning
from app.workers import pipeline, previews
from app.workers.celery_app import app

log = logging.getLogger("tasks")
MAX_RETRIES = 3


def _analyse_garment(task, garment_id: str) -> str:
    """Always ends in a terminal garment state: ready/rejected from the analysis, or rejected+analysis_failed once
    temporary errors exhausted their retries or anything unexpected happened (see workers/garment_analysis.py)."""
    from app.workers import garment_analysis

    gid = uuid.UUID(garment_id)
    if not garment_analysis.start(gid):
        return "not-analysing"  # finished already (duplicate delivery) or re-uploaded
    try:
        pipeline.analyse_Apparel(gid)
    except ProviderError as exc:
        if task.request.retries < MAX_RETRIES:
            raise task.retry(exc=exc, countdown=2**task.request.retries * 5) from exc
        garment_analysis.mark_failed(gid, garment_analysis.failure_code(exc))
        return "failed"
    except Exception as exc:  # incl. PermanentProviderError (expired key, bad request): retrying will not help
        log.exception("garment %s analysis crashed", gid)
        garment_analysis.mark_failed(gid, garment_analysis.failure_code(exc))
        return "failed"
    return "analysed"


@app.task(name="garments.analyse", bind=True, max_retries=MAX_RETRIES)
def analyse_Apparel(self, garment_id: str):
    return _analyse_garment(self, garment_id)


@app.task(name="Apparels.analyse", bind=True, max_retries=MAX_RETRIES)
def analyse_Apparel_legacy(self, Apparel_id: str):
    """Name used by older builds: messages already queued under it run the same lifecycle."""
    return _analyse_garment(self, Apparel_id)


@app.task(name="shoots.run", bind=True, max_retries=MAX_RETRIES)
def run_shoot(self, shoot_id: str):
    sid = uuid.UUID(shoot_id)
    if not pipeline.claim_shoot(sid):
        log.info("shoot %s not claimable (already running or finished)", sid)
        return
    pipeline.emit(sid, type="shoot", status="processing")

    from app.workers import outbox

    keys = []
    with sync_session() as db:
        shoot = db.get(Shoot, sid)
        pending = db.scalars(
            select(Output).where(Output.shoot_id == sid, Output.status == "pending").order_by(Output.position)
        ).all()
        for output in pending:
            key = f"shoots.generate_output:{output.id}:{output.redo_count}:shoot{shoot.attempts}"
            outbox.add(
                db,
                workspace_id=shoot.workspace_id,
                job_type="shoots.generate_output",
                payload={"output_id": str(output.id)},
                queue="postprocess-exports" if shoot.priority == "exports" else "realtime-generation",
                logical_key=key,
            )
            keys.append(key)
    for key in keys:
        outbox.nudge(key)
    if not keys:
        pipeline.finish_shoot(sid)


def _run_generation_task(task, output_id: str):
    oid = uuid.UUID(output_id)
    owner = uuid.UUID(task.request.id)
    with sync_session() as db:
        out = db.get(Output, oid)
        if not out:
            return "missing"
        shoot_id = out.shoot_id
        claim = pipeline.claim_output(db, oid, owner)
    if not claim:
        with sync_session() as db:
            state = db.get(Output, oid)
            if not state or state.status not in ("pending", "generating"):
                return "already-finished"
        raise task.retry(countdown=min(60, 5 + task.request.retries * 5))
    try:
        # The keeper renews the lease while this process is alive (including during a long provider call). If the
        # process dies the renewals stop, the lease expires, and maintenance.sweep hands the output to a new owner.
        with pipeline.lease_keeper(oid, owner, shoot_id):
            result = pipeline.generate_output(shoot_id, oid, lease_owner=owner, request=task.request)
    except ProviderError as exc:
        pipeline.requeue_output(oid, owner)
        if task.request.retries < MAX_RETRIES:
            raise task.retry(exc=exc, countdown=2**task.request.retries * 10) from exc
        with sync_session() as db:
            claim = pipeline.claim_output(db, oid, owner)
        pipeline.fail_output(oid, f"provider error: {exc}", lease_owner=owner)
        result = "failed"
    except PermanentProviderError as exc:
        pipeline.fail_output(oid, str(exc), lease_owner=owner)
        result = "failed"
    except Exception as exc:
        log.exception("output %s crashed", oid)
        pipeline.fail_output(oid, f"internal error: {type(exc).__name__}: {str(exc)[:200]}", lease_owner=owner)
        result = "failed"
    pipeline.finish_shoot(shoot_id)
    return result


@app.task(name="shoots.generate_output", bind=True, max_retries=MAX_RETRIES + 8)
def generate_output_task(self, output_id: str):
    return _run_generation_task(self, output_id)


@app.task(name="shoots.regenerate_output", bind=True, max_retries=MAX_RETRIES)
def regenerate_output(self, output_id: str):
    # Compatibility task name for already-published jobs; all work uses the same lease-aware consumer.
    return _run_generation_task(self, output_id)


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


@app.task(name="exports.build_display", bind=True, max_retries=MAX_RETRIES)
def build_display(self, output_id: str):
    oid = uuid.UUID(output_id)
    display_ready = False
    try:
        made = previews.ensure(oid)
    except Exception as exc:
        if self.request.retries < MAX_RETRIES:
            raise self.retry(exc=exc, countdown=2**self.request.retries * 5) from exc
        raise
    with sync_session() as db:
        out = db.get(Output, oid)
        if out:
            display_ready = bool(out.display_key)
    pipeline.emit_output(oid, display_ready=display_ready)
    return made


# ---------------------------------------------------------------- Phase 2 (flag-gated, failure-isolated)
@app.task(name="visual.finish_output")
def finish_output_task(output_id: str, attempt_id: str):
    from app.workers import visual

    try:
        return visual.finish_output(uuid.UUID(output_id), uuid.UUID(attempt_id))
    except Exception:  # the raw candidate is untouched; finishing is an optional derived artifact
        log.exception("EXCLUSIVE finishing failed for output %s", output_id)
        return "failed"


@app.task(name="visual.fidelity_shadow")
def fidelity_shadow_task(output_id: str, attempt_id: str):
    from app.workers import visual

    try:
        return visual.fidelity_shadow(uuid.UUID(output_id), uuid.UUID(attempt_id))
    except Exception:  # shadow mode: never affects the output
        log.exception("shadow fidelity failed for output %s", output_id)
        return "failed"


def enqueue_clean(output_id, *, recovery: bool = False) -> None:
    """recovery=True re-publishes after an earlier job was lost: the original logical key is already published."""
    from app.workers import outbox

    oid = uuid.UUID(str(output_id))
    with sync_session() as db:
        row = db.get(Output, oid)
        key = outbox.recovery_key(f"exports.clean_output:{oid}") if recovery else f"exports.clean_output:{oid}"
        outbox.add(
            db,
            workspace_id=row.workspace_id if row else None,
            job_type="exports.clean_output",
            payload={"output_id": str(oid)},
            queue="postprocess-exports",
            logical_key=key,
        )
    outbox.nudge(key)


# ---------------------------------------------------------------- maintenance (Celery beat)
@app.task(name="maintenance.dispatch_outbox")
def dispatch_outbox():
    from app.workers.outbox import dispatch_ready

    return dispatch_ready()


MAX_LEASE_RECLAIMS = 3  # an output whose worker keeps dying (e.g. OOM on this input) fails instead of looping


def _generation_queue(shoot: Shoot | None) -> str:
    return "postprocess-exports" if shoot and shoot.priority == "exports" else "realtime-generation"


@app.task(name="maintenance.sweep")
def sweep():
    """Recover durable work left behind by dead workers or lost broker messages. Everything re-published here uses a
    fresh outbox key; duplicates are harmless because every consumer claims with compare-and-set."""
    from app.workers import outbox

    stale = datetime.now(UTC) - timedelta(minutes=settings.heartbeat_timeout_minutes)
    keys: list[str] = []
    to_fail: list[uuid.UUID] = []
    failed_shoots: set[uuid.UUID] = set()
    with sync_session() as db:
        # 1. expired generation leases: the owner stopped renewing (dead worker) -> back to pending, new job
        expired = db.scalars(
            select(Output)
            .where(Output.status == "generating", Output.lease_expires_at < func.now())
            .with_for_update(skip_locked=True)
        ).all()
        for output in expired:
            # The dead owner's attempts can never be selected: in-flight ones are abandoned, finished ones discarded.
            db.execute(
                text(
                    "UPDATE generation_attempts SET provider_status='abandoned', completed_at=now(), "
                    "error=COALESCE(error, 'worker lease expired') "
                    "WHERE output_id=:oid AND provider_status='started'"
                ),
                {"oid": output.id},
            )
            db.execute(
                text(
                    "UPDATE generation_attempts SET discarded=true "
                    "WHERE output_id=:oid AND worker_owner IS NOT DISTINCT FROM :owner AND NOT selected"
                ),
                {"oid": output.id, "owner": output.claim_owner},
            )
            reclaims = int((output.generation_meta or {}).get("lease_reclaims", 0)) + 1
            shoot = db.get(Shoot, output.shoot_id)
            # A finalised shoot already returned its credits and nothing in it can be kept: never pay to regenerate.
            if reclaims > MAX_LEASE_RECLAIMS or (shoot and shoot.finalized_at is not None):
                to_fail.append(output.id)
                failed_shoots.add(output.shoot_id)
                continue
            output.generation_meta = {**(output.generation_meta or {}), "lease_reclaims": reclaims}
            output.status = "pending"
            output.claim_owner = output.claimed_at = output.heartbeat_at = output.lease_expires_at = None
            if shoot and shoot.status in ("done", "failed"):
                shoot.status = "processing"
            key = outbox.recovery_key(f"shoots.generate_output:{output.id}")
            outbox.add(
                db,
                workspace_id=output.workspace_id,
                job_type="shoots.generate_output",
                payload={"output_id": str(output.id)},
                queue=_generation_queue(shoot),
                logical_key=key,
            )
            keys.append(key)

        # 2. pending outputs nobody is working on (job lost from the broker, or retries exhausted while the
        #    workspace/global capacity was full)
        orphan_pending = db.scalars(
            select(Output)
            .join(Shoot, Output.shoot_id == Shoot.id)
            .where(Output.status == "pending", Output.updated_at < stale, Shoot.status == "processing")
            .with_for_update(of=Output, skip_locked=True)
        ).all()
        for output in orphan_pending:
            shoot = db.get(Shoot, output.shoot_id)
            output.updated_at = datetime.now(UTC)  # one recovery per stale window
            key = outbox.recovery_key(f"shoots.generate_output:{output.id}")
            outbox.add(
                db,
                workspace_id=output.workspace_id,
                job_type="shoots.generate_output",
                payload={"output_id": str(output.id)},
                queue=_generation_queue(shoot),
                logical_key=key,
            )
            keys.append(key)

        # 3. shoots whose run job never started (lost message) or whose worker heartbeat went stale
        n_expired, n_orphans = len(expired), len(orphan_pending)
        stuck = db.scalars(
            select(Shoot).where(
                ((Shoot.status == "processing") & (Shoot.heartbeat_at < stale))
                | ((Shoot.status == "queued") & (Shoot.created_at < stale))
            )
        ).all()
        for shoot in stuck:
            key = outbox.recovery_key(f"shoots.run:{shoot.id}")
            outbox.add(
                db,
                workspace_id=shoot.workspace_id,
                job_type="shoots.run",
                payload={"shoot_id": str(shoot.id)},
                queue=_generation_queue(shoot),
                logical_key=key,
            )
            keys.append(key)
        n_stuck = len(stuck)
    for oid in to_fail:
        pipeline.fail_output(oid, "worker lost repeatedly while generating this image")
    outbox.nudge(*keys)
    for sid in failed_shoots:
        pipeline.finish_shoot(sid)
    for oid in cleaning.stuck_outputs():
        enqueue_clean(oid, recovery=True)
    from app.workers import garment_analysis

    garments = garment_analysis.recover_stale()
    return {
        "garments_redispatched": garments["redispatched"],
        "garments_failed": garments["failed"],
        "stuck_shoots": n_stuck,
        "reclaimed_outputs": n_expired - len(to_fail),
        "failed_after_reclaims": len(to_fail),
        "orphan_pending": n_orphans,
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
            ledger.release_remaining(db, s.workspace_id, s.id, note="auto-finalised")
            db.execute(
                text("UPDATE outputs SET credit_state='released' WHERE shoot_id=:sid AND credit_state='held'"),
                {"sid": s.id},
            )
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


@app.task(name="maintenance.cleanup_candidates")
def cleanup_candidates(days: int | None = None, limit: int = 1000):
    """Delete discarded provider candidates after CANDIDATE_RETENTION_DAYS. The lineage row stays; its candidate_key
    is cleared. A candidate that is some output's image_key is never deleted."""
    from app.db.models import GenerationAttempt

    cutoff = datetime.now(UTC) - timedelta(days=settings.candidate_retention_days if days is None else days)
    with sync_session() as db:
        rows = db.execute(
            select(GenerationAttempt.id, GenerationAttempt.candidate_key)
            .where(
                GenerationAttempt.discarded.is_(True),
                GenerationAttempt.candidate_key.is_not(None),
                GenerationAttempt.started_at < cutoff,
                ~select(Output.id).where(Output.image_key == GenerationAttempt.candidate_key).exists(),
            )
            .limit(limit)
        ).all()
    deleted = []
    for attempt_id, key in rows:
        try:
            storage.delete_key(key)
            deleted.append(attempt_id)
        except Exception:
            log.warning("could not delete candidate %s", key, exc_info=True)
    if deleted:
        with sync_session() as db:
            db.execute(
                text("UPDATE generation_attempts SET candidate_key = NULL WHERE id = ANY(:ids)"), {"ids": deleted}
            )
    return {"deleted": len(deleted)}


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
