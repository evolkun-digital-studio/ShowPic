"""Post-upload verification for browser uploads (direct presigned or proxied).

A presigned PUT signs the key and Content-Type but cannot cap the size (R2 has no POST policy), so every key a
client registers is checked here before it is used:

- the key is under this workspace's uploads/ prefix and was issued to this workspace by /v1/uploads/sign
  (an UploadIntent row), and the intent has not expired;
- the stored object exists, its Content-Type equals the signed one and its size is within the declared size and the
  global limit.

An object that fails the checks is deleted, so an oversized or mistyped upload cannot sit in the bucket.
"""

import logging
import uuid
from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.core import storage
from app.core.config import settings
from app.core.errors import AppError
from app.db.models import UploadIntent

log = logging.getLogger("uploads")


def _owned_upload_key(key: str, workspace_id: uuid.UUID) -> bool:
    prefix = f"ws/{workspace_id}/uploads/"
    rest = key[len(prefix) :] if key.startswith(prefix) else ""
    return bool(rest) and "/" not in rest and ".." not in key


async def _discard(key: str) -> None:
    try:
        await run_in_threadpool(storage.delete_key, key)
    except Exception:
        log.warning("could not delete rejected upload %s", key, exc_info=True)


async def verify_upload(db: AsyncSession, workspace_id: uuid.UUID, key: str) -> dict:
    """Raise AppError unless `key` is a completed, authorised upload of this workspace. Returns the object metadata."""
    if not _owned_upload_key(key, workspace_id):
        raise AppError("forbidden_key", "Upload key does not belong to this workspace", 403)
    intent = await db.get(UploadIntent, key)
    if not intent or intent.workspace_id != workspace_id:
        raise AppError("invalid_upload_intent", "Upload authorization is missing or expired", 403)
    meta = await run_in_threadpool(storage.head, key)
    if meta is None:
        if intent.expires_at < datetime.now(UTC):
            raise AppError("invalid_upload_intent", "Upload authorization is missing or expired", 403)
        raise AppError("upload_missing", f"Upload {key} not found; upload the file first", 400)
    if intent.verified_at is None and intent.expires_at < datetime.now(UTC):
        # The object exists but was registered too late: treat as abandoned.
        await _discard(key)
        raise AppError("invalid_upload_intent", "Upload authorization is missing or expired", 403)
    size = int(meta.get("ContentLength") or 0)
    if size > settings.max_upload_bytes:
        await _discard(key)
        raise AppError("file_too_large", "File exceeds the upload limit", 413, {"max": settings.max_upload_bytes})
    actual_type = (meta.get("ContentType") or "").split(";")[0].strip().lower()
    if actual_type != intent.content_type or size > intent.max_size:
        await _discard(key)
        raise AppError("upload_mismatch", "Uploaded object does not match its authorization", 422)
    intent.verified_at = intent.verified_at or datetime.now(UTC)
    return meta
