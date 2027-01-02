"""Transactional job outbox (R2), on table job_outbox (migration 0014).

A request inserts the job row in the SAME transaction as the business change (shoot + credit hold, a redo), so a
committed change can never lose its job: if the broker is down or the process dies right after the commit, the row
is still there and the dispatcher publishes it later. After the commit the request "nudges" the dispatcher for low
latency; the beat task maintenance.dispatch_outbox is the backstop.

At-least-once: a crash between publishing and recording published_at publishes the job again, so every consumer
keeps its compare-and-set claim (claim_shoot / claim_output) and stays idempotent.

Raw SQL on purpose: job_outbox is not mapped in app.db.models yet (owner P1). Adapted from b793750 (backup-1224).
"""

import json
import logging
import uuid

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.db.session import sync_session
from app.workers.celery_app import app

log = logging.getLogger("outbox")

# Fail fast on a dead broker: the row is retried later instead of hanging an API request or the beat tick.
PUBLISH_RETRY_POLICY = {"max_retries": 1, "interval_start": 0, "interval_step": 0.2, "interval_max": 0.5}
MAX_BACKOFF_SECONDS = 300


def recovery_key(prefix: str) -> str:
    """A fresh logical key for re-publishing work whose earlier job was published and then lost. Reusing the original
    key would be deduplicated against the already-published row and never reach the broker."""
    return f"{prefix}:recovery:{uuid.uuid4().hex}"


def add(db: Session, *, job_type: str, kwargs: dict, queue: str, logical_key: str, workspace_id=None) -> bool:
    """Queue a job inside the caller's transaction. Idempotent per logical_key; True when this call inserted it."""
    row = db.execute(
        text(
            "INSERT INTO job_outbox (id, workspace_id, job_type, queue, payload, logical_key) "
            "VALUES (gen_random_uuid(), :ws, :job_type, :queue, CAST(:payload AS jsonb), :key) "
            "ON CONFLICT (logical_key) DO NOTHING RETURNING id"
        ),
        {
            "ws": workspace_id,
            "job_type": job_type,
            "queue": queue,
            "payload": json.dumps(kwargs),
            "key": logical_key,
        },
    ).first()
    return row is not None


def dispatch_ready(limit: int = 50, *, logical_key: str | None = None) -> dict:
    """Publish committed, due rows. FOR UPDATE SKIP LOCKED: several dispatchers never publish the same row at once."""
    from app.workers import learning as _learning  # noqa: F401 - these register the named tasks in API processes
    from app.workers import tasks as _tasks  # noqa: F401
    from app.workers import intelligence as _intelligence  # noqa: F401

    owner = uuid.uuid4()
    published = failed = 0
    with sync_session() as db:
        rows = db.execute(
            text(
                "SELECT id, job_type, queue, payload, created_at, attempt_count FROM job_outbox "
                "WHERE published_at IS NULL AND available_at <= now() "
                + ("AND logical_key = :key " if logical_key else "")
                + "ORDER BY created_at LIMIT :limit FOR UPDATE SKIP LOCKED"
            ),
            {"limit": limit, **({"key": logical_key} if logical_key else {})},
        ).all()
        for row in rows:
            db.execute(
                text(
                    "UPDATE job_outbox SET lock_owner = :owner, locked_at = now(), attempt_count = attempt_count + 1 "
                    "WHERE id = :id"
                ),
                {"id": row.id, "owner": owner},
            )
            try:
                app.tasks[row.job_type].apply_async(
                    kwargs=dict(row.payload),
                    queue=row.queue,
                    task_id=str(row.id),
                    headers={"outbox_id": str(row.id), "enqueued_at": row.created_at.isoformat()},
                    retry=True,
                    retry_policy=PUBLISH_RETRY_POLICY,
                )
            except Exception as exc:
                failed += 1
                backoff = min(MAX_BACKOFF_SECONDS, 2 ** min(row.attempt_count + 1, 8))
                db.execute(
                    text(
                        "UPDATE job_outbox SET last_error = :err, lock_owner = NULL, locked_at = NULL, "
                        "available_at = now() + make_interval(secs => :backoff) WHERE id = :id"
                    ),
                    {"id": row.id, "err": f"{type(exc).__name__}: {str(exc)[:500]}", "backoff": backoff},
                )
                log.warning("outbox publish failed id=%s job=%s: %s", row.id, row.job_type, exc)
            else:
                published += 1
                db.execute(
                    text(
                        "UPDATE job_outbox SET published_at = now(), last_error = NULL, lock_owner = NULL, "
                        "locked_at = NULL WHERE id = :id"
                    ),
                    {"id": row.id},
                )
    return {"published": published, "failed": failed}


def nudge(*logical_keys: str) -> None:
    """Low-latency best effort right after a commit. Failures are swallowed: the committed row is the guarantee."""
    for key in logical_keys:
        try:
            dispatch_ready(limit=1, logical_key=key)
        except Exception:
            log.warning("outbox nudge failed for %s", key, exc_info=True)


def pending_count() -> int:
    with sync_session() as db:
        return int(db.execute(text("SELECT count(*) FROM job_outbox WHERE published_at IS NULL")).scalar_one())
