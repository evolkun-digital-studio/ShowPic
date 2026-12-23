"""Metadata-free copies of kept outputs.

Keeping an image enqueues exports.clean_output, which sends the generated file through the metadata cleaner and
stores the result at ws/{workspace}/clean/{shoot}/{position}-{uuid8}.png. Downloads serve only that copy; when it
is missing they call clean_now() (same steps, synchronously) and never fall back to the raw file.

State machine on outputs.clean_status (compare-and-set at every step):
    none | failed --(task claims)--> cleaning --> clean
                                              \\-> failed (after the task's retries, or a failed download-time clean)
All functions here are synchronous (worker threads, or the API via asyncio.to_thread).
"""

import logging
import os
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import and_, or_, select, update

from app.core import storage
from app.core.cleaner import CleanerError, clean_image
from app.core.redis import publish_shoot_event
from app.db.models import Output
from app.db.session import sync_session

log = logging.getLogger("cleaning")

STALE_CLEANING = timedelta(minutes=10)  # a 'cleaning' row this old belongs to a crashed worker: take it over
_CONTENT_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}


def clean_object_key(workspace_id, shoot_id, position: int, ext: str = ".png") -> str:
    return f"ws/{workspace_id}/clean/{shoot_id}/{position}-{uuid.uuid4().hex[:8]}{ext}"


def _emit(shoot_id, output_id, status: str) -> None:
    publish_shoot_event(
        shoot_id, {"shoot_id": str(shoot_id), "type": "clean", "output_id": str(output_id), "clean_status": status}
    )


def claim(output_id: uuid.UUID, *, retrying: bool = False):
    """CAS none/failed -> cleaning (a retry of the same task may also resume its own 'cleaning').
    Returns (workspace_id, shoot_id, position, image_key) or None when there is nothing to do."""
    allowed = ("none", "failed", "cleaning") if retrying else ("none", "failed")
    stale = datetime.now(UTC) - STALE_CLEANING
    with sync_session() as db:
        row = db.execute(
            update(Output)
            .where(
                Output.id == output_id,
                Output.kept_at.is_not(None),
                Output.image_key.is_not(None),
                or_(
                    Output.clean_status.in_(allowed),
                    and_(Output.clean_status == "cleaning", Output.updated_at < stale),
                ),
            )
            .values(clean_status="cleaning", clean_error=None)
            .returning(Output.workspace_id, Output.shoot_id, Output.position, Output.image_key)
        ).first()
    if row:
        _emit(row.shoot_id, output_id, "cleaning")
    return row


def make_clean_copy(workspace_id, shoot_id, position: int, image_key: str) -> str:
    """Raw output -> metadata cleaner -> new storage object. Returns its key. Raises CleanerError."""
    ext = os.path.splitext(image_key)[1].lower() or ".png"
    cleaned = clean_image(storage.get_bytes(image_key), f"output{ext}")
    key = clean_object_key(workspace_id, shoot_id, position, ext)
    storage.put_bytes(key, cleaned, _CONTENT_TYPES.get(ext, "application/octet-stream"))
    return key


def finish(output_id: uuid.UUID, shoot_id, key: str) -> str:
    """CAS (anything but clean) -> clean. If another worker/download won the race, keep theirs and drop ours."""
    with sync_session() as db:
        won = db.execute(
            update(Output)
            .where(Output.id == output_id, Output.clean_status != "clean")
            .values(clean_key=key, cleaned_at=datetime.now(UTC), clean_status="clean", clean_error=None)
            .returning(Output.id)
        ).first()
        current = key if won else db.scalar(select(Output.clean_key).where(Output.id == output_id))
    if not won:
        try:
            storage.delete_key(key)
        except Exception:
            log.warning("could not delete duplicate clean copy %s", key)
    _emit(shoot_id, output_id, "clean")
    return current


def mark_failed(output_id: uuid.UUID, shoot_id, error: str) -> None:
    with sync_session() as db:
        db.execute(
            update(Output)
            .where(Output.id == output_id, Output.clean_status != "clean")
            .values(clean_status="failed", clean_error=error[:500])
        )
    _emit(shoot_id, output_id, "failed")


def clean_now(output_id: uuid.UUID) -> str:
    """Download path: return the clean copy's key, cleaning synchronously first if needed.
    Runs even while the worker is still busy with the same output (whichever finishes first wins).
    Raises CleanerError when the copy cannot be made; the caller must then refuse the download."""
    with sync_session() as db:
        out = db.get(Output, output_id)
        if out is None or out.kept_at is None or not out.image_key:
            raise CleanerError("output is not kept")
        if out.clean_status == "clean" and out.clean_key:
            return out.clean_key
        ws, sid, pos, raw = out.workspace_id, out.shoot_id, out.position, out.image_key
        db.execute(
            update(Output).where(Output.id == output_id, Output.clean_status != "clean").values(clean_status="cleaning")
        )
    try:
        key = make_clean_copy(ws, sid, pos, raw)
    except Exception as exc:
        log.warning("download-time clean of %s failed: %s", output_id, exc)
        mark_failed(output_id, sid, str(exc) if isinstance(exc, CleanerError) else f"{type(exc).__name__}")
        raise CleanerError(str(exc)) from exc
    return finish(output_id, sid, key)


def stuck_outputs(min_age: timedelta = timedelta(minutes=2)) -> list[uuid.UUID]:
    """Kept outputs whose clean copy was never started (lost enqueue, rows kept before this feature) or whose
    worker died mid-way. The maintenance sweep re-enqueues them."""
    now = datetime.now(UTC)
    with sync_session() as db:
        return list(
            db.scalars(
                select(Output.id).where(
                    Output.kept_at.is_not(None),
                    Output.image_key.is_not(None),
                    or_(
                        and_(Output.clean_status == "none", Output.kept_at < now - min_age),
                        and_(Output.clean_status == "cleaning", Output.updated_at < now - STALE_CLEANING),
                    ),
                )
            ).all()
        )
