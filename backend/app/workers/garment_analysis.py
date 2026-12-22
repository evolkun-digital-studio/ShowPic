"""Garment analysis lifecycle.

    create / re-check      -> status='analysing', analysis_attempts=1, heartbeat=now, outbox job
    worker starts          -> heartbeat=now (compare-and-set on status='analysing'); the analysis itself runs with
                              the garment row locked (FOR UPDATE SKIP LOCKED), so a duplicate delivery skips it
    success                -> ready | rejected (input-quality issues, moderation, unreadable)
    retries exhausted /
    unexpected error       -> rejected, input_quality.issues=["analysis_failed"], analysis_error=<sanitised code>
    stale (no worker for
    GARMENT_ANALYSIS_STALE_MINUTES, row not locked)
                           -> re-dispatched with a fresh outbox key, up to GARMENT_ANALYSIS_MAX_DISPATCHES,
                              then failed as above with analysis_error="timed_out"

A rejected garment is retryable through POST /v1/Apparels/{id}/reanalyse. Internal error text never reaches the
client: only the codes below are stored in input_quality.
"""

import logging
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select, update

from app.core.config import settings
from app.db.models import Apparel
from app.db.session import sync_session

log = logging.getLogger("garment_analysis")

ANALYSIS_FAILED = "analysis_failed"
# sanitised codes stored for the client / support (never provider messages)
ERROR_CODES = {"provider_unavailable", "provider_rejected", "source_missing", "internal_error", "timed_out"}


def failure_code(exc: BaseException) -> str:
    from botocore.exceptions import ClientError

    from app.ai.providers.base import PermanentProviderError, ProviderError

    if isinstance(exc, ProviderError):
        return "provider_unavailable"
    if isinstance(exc, PermanentProviderError):
        return "provider_rejected"
    if isinstance(exc, ClientError) and exc.response.get("Error", {}).get("Code") in ("NoSuchKey", "404"):
        return "source_missing"
    try:
        import openai

        if isinstance(exc, openai.APIStatusError):
            return "provider_rejected"
        if isinstance(exc, openai.OpenAIError):
            return "provider_unavailable"
    except ImportError:  # pragma: no cover
        pass
    return "internal_error"


def start(garment_id: uuid.UUID) -> bool:
    """Record worker activity. False when the garment is no longer analysing (duplicate/late delivery)."""
    with sync_session() as db:
        res = db.execute(
            update(Apparel)
            .where(Apparel.id == garment_id, Apparel.status == "analysing")
            .values(analysis_heartbeat_at=func.now())
        )
        return res.rowcount == 1


def mark_failed(garment_id: uuid.UUID, code: str) -> bool:
    """analysing -> rejected with a retryable analysis_failed issue. Compare-and-set: never overwrites a result."""
    code = code if code in ERROR_CODES else "internal_error"
    with sync_session() as db:
        res = db.execute(
            update(Apparel)
            .where(Apparel.id == garment_id, Apparel.status == "analysing")
            .values(
                status="rejected",
                input_quality={"ok": False, "issues": [ANALYSIS_FAILED], "warnings": [], "analysis_error": code},
            )
        )
    if res.rowcount:
        log.warning("garment %s analysis failed: %s", garment_id, code)
    return res.rowcount == 1


def recover_stale(now: datetime | None = None) -> dict:
    """Sweeper step. Locked rows (a worker is analysing right now) are skipped, so a legitimately slow analysis is
    never re-dispatched or failed underneath its worker."""
    from app.workers import outbox

    cutoff = (now or datetime.now(UTC)) - timedelta(minutes=settings.garment_analysis_stale_minutes)
    keys, failed = [], []
    with sync_session() as db:
        stale = db.scalars(
            select(Apparel)
            .where(
                Apparel.status == "analysing",
                func.coalesce(Apparel.analysis_heartbeat_at, Apparel.created_at) < cutoff,
            )
            .with_for_update(skip_locked=True)
        ).all()
        for g in stale:
            if g.analysis_attempts >= settings.garment_analysis_max_dispatches:
                failed.append(g.id)
                continue
            g.analysis_attempts += 1
            g.analysis_heartbeat_at = datetime.now(UTC)
            key = outbox.recovery_key(f"garments.analyse:{g.id}")
            outbox.add(
                db,
                workspace_id=g.workspace_id,
                job_type="garments.analyse",
                payload={"garment_id": str(g.id)},
                queue="analysis-vision-qa",
                logical_key=key,
            )
            keys.append(key)
    outbox.nudge(*keys)
    for gid in failed:
        mark_failed(gid, "timed_out")
    return {"redispatched": len(keys), "failed": len(failed)}


def reset_for_dispatch(db, garment: Apparel) -> None:
    """Called in the same transaction that writes the outbox job (create / re-check)."""
    garment.status = "analysing"
    garment.analysis_attempts = 1
    garment.analysis_heartbeat_at = datetime.now(UTC)

