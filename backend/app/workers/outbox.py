"""Transactional outbox helpers.

Business transactions only insert rows here. The dispatcher is the sole Celery publisher. A crash after publish but
before ``published_at`` can publish twice, so every consumer must retain its compare-and-set/idempotency guard.
"""

import logging
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import JobOutbox
from app.db.session import sync_session
from app.workers.celery_app import app

log = logging.getLogger("outbox")

PUBLISH_RETRY_POLICY = {"max_retries": 1, "interval_start": 0, "interval_step": 0.2, "interval_max": 0.5}


def recovery_key(prefix: str) -> str:
    """A fresh logical key for re-publishing work whose earlier job was already published (and then lost).
    Reusing the original key would be deduplicated against the published row and never reach the broker."""
    return f"{prefix}:recovery:{uuid.uuid4().hex}"


def add(
    db: Session,
    *,
    job_type: str,
    payload: dict,
    queue: str,
    logical_key: str,
    workspace_id=None,
    available_at: datetime | None = None,
) -> JobOutbox:
    existing = db.scalar(select(JobOutbox).where(JobOutbox.logical_key == logical_key))
    if existing:
        return existing
    row = JobOutbox(
        workspace_id=workspace_id,
        job_type=job_type,
        queue=queue,
        payload=payload,
        logical_key=logical_key,
        available_at=available_at or datetime.now(UTC),
    )
    db.add(row)
    return row


def dispatch_ready(limit: int = 50, *, logical_key: str | None = None) -> dict:
    """Publish committed rows. SKIP LOCKED lets multiple dispatchers run without blocking each other."""
    from app.workers import tasks as _tasks  # noqa: F401 - ensure named tasks are registered in API/eager processes

    owner = uuid.uuid4()
    published = failed = 0
    with sync_session() as db:
        q = (
            select(JobOutbox)
            .where(
                JobOutbox.published_at.is_(None),
                JobOutbox.available_at <= datetime.now(UTC),
            )
            .order_by(JobOutbox.created_at)
            .with_for_update(skip_locked=True)
            .limit(limit)
        )
        if logical_key:
            q = q.where(JobOutbox.logical_key == logical_key)
        rows = list(db.scalars(q))
        for row in rows:
            row.lock_owner = owner
            row.locked_at = datetime.now(UTC)
            row.attempt_count += 1
            try:
                task = app.tasks[row.job_type]
                task.apply_async(
                    kwargs=dict(row.payload),
                    queue=row.queue,
                    task_id=str(row.id),
                    headers={"outbox_id": str(row.id), "enqueued_at": row.created_at.isoformat()},
                    # Bounded: a dead broker must fail fast so the row is retried later instead of hanging the
                    # caller (an API request nudge or the dispatcher tick).
                    retry=True,
                    retry_policy=PUBLISH_RETRY_POLICY,
                )
            except Exception as exc:
                failed += 1
                row.last_error = f"{type(exc).__name__}: {str(exc)[:500]}"
                row.available_at = datetime.now(UTC) + timedelta(seconds=min(300, 2 ** min(row.attempt_count, 8)))
                log.warning("outbox publish failed id=%s job=%s: %s", row.id, row.job_type, exc)
            else:
                published += 1
                row.published_at = datetime.now(UTC)
                row.last_error = None
            finally:
                row.lock_owner = None
                row.locked_at = None
    return {"published": published, "failed": failed}


def nudge(*logical_keys: str) -> None:
    """Low-latency best effort. Failure is deliberately swallowed: the committed row is the recovery mechanism."""
    for logical_key in logical_keys:
        try:
            dispatch_ready(limit=1, logical_key=logical_key)
        except Exception:
            log.warning("outbox nudge failed for %s", logical_key, exc_info=True)


async def nudge_async(*logical_keys: str) -> None:
    """For async endpoints: the dispatcher uses a sync DB session and a blocking broker client, so it must not run
    on the event loop."""
    from starlette.concurrency import run_in_threadpool

    await run_in_threadpool(nudge, *logical_keys)


def run_forever(interval: float = 0.5) -> None:  # pragma: no cover - process entry point
    """Dedicated dispatcher process (python -m app.workers.outbox). Several may run: rows are claimed with
    SKIP LOCKED. The beat-scheduled maintenance.dispatch_outbox remains as a backstop."""
    import time

    logging.basicConfig(level=logging.INFO)
    while True:
        try:
            result = dispatch_ready()
            if result["published"] or result["failed"]:
                log.info("outbox dispatch %s", result)
        except Exception:
            log.warning("outbox dispatch tick failed", exc_info=True)
        time.sleep(interval)


if __name__ == "__main__":  # pragma: no cover
    run_forever()
