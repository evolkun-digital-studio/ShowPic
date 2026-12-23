"""Same-origin file access (FILES_MODE=proxy): the browser reads and uploads storage objects through the API.

No Authorization header: the signed token in the path is the permission (see app.core.filetokens), exactly like a
pre-signed S3 URL, but the URL is relative to the app's own origin so it survives tunnels and port forwarding.
"""

import asyncio
import tempfile
from collections.abc import AsyncIterator

from botocore.exceptions import ClientError
from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse
from starlette.concurrency import run_in_threadpool

from app.core import storage
from app.core.config import settings
from app.core.errors import AppError, not_found
from app.core.filetokens import read_file_claims
from app.core.redis import rate_limit

router = APIRouter(prefix="/v1/files", tags=["files"])

CHUNK = 64 * 1024
_SPOOL_IN_MEMORY = 1024 * 1024  # bodies larger than this spill to a temp file while streaming
# Before answering 413 we read and discard the rest of the body, up to this many bytes. Proxies (the Next.js /api
# rewrite included) wait for the upload to finish and never relay an early response; the cap bounds the work.
_DRAIN_CAP = 64 * 1024 * 1024
# A proxy that cuts a body at its own limit (Next.js: middlewareClientMaxBodySize) still announces the full
# Content-Length, so the rest never arrives: stop draining once the body has been idle this long.
_DRAIN_IDLE_SECONDS = 2.0


async def _drain(chunks: AsyncIterator[bytes], already: int = 0) -> None:
    """Read and discard the rest of a body. Takes the request's one stream (Starlette allows a single read)."""
    read = already
    it = aiter(chunks)
    while read <= _DRAIN_CAP:
        try:
            chunk = await asyncio.wait_for(anext(it), _DRAIN_IDLE_SECONDS)
        except (StopAsyncIteration, TimeoutError):
            return
        read += len(chunk)


def _workspace_of(key: str) -> str:
    parts = key.split("/")
    return parts[1] if len(parts) > 2 and parts[0] == "ws" else "unknown"


@router.get("/{token}")
async def get_file(token: str):
    key = read_file_claims(token, "get")["k"]
    if storage.is_raw_output(key):  # raw generated files are only reachable through the kept-image download
        raise not_found("File")
    try:
        obj = await run_in_threadpool(storage.internal.get_object, Bucket=settings.s3_bucket, Key=key)
    except ClientError as exc:
        if exc.response.get("Error", {}).get("Code") in ("NoSuchKey", "404", "NotFound"):
            raise not_found("File") from exc
        raise
    headers = {"Cache-Control": "private, max-age=600"}
    if obj.get("ContentLength") is not None:
        headers["Content-Length"] = str(obj["ContentLength"])
    # A sync iterator: Starlette pulls each chunk in a worker thread, so the event loop is never blocked
    return StreamingResponse(
        obj["Body"].iter_chunks(CHUNK),
        media_type=obj.get("ContentType") or "application/octet-stream",
        headers=headers,
    )


@router.put("/{token}")
async def put_file(token: str, request: Request):
    claims = read_file_claims(token, "put")
    key = claims["k"]

    content_type = (request.headers.get("content-type") or "").split(";")[0].strip().lower()
    if content_type not in storage.ALLOWED_TYPES:
        raise AppError("unsupported_type", f"Unsupported file type {content_type or '(none)'}", 415)
    if claims.get("ct") and content_type != claims["ct"]:
        raise AppError("unsupported_type", f"This upload link is for {claims['ct']}, not {content_type}", 415)

    await rate_limit(f"files_put:{_workspace_of(key)}", settings.file_put_rate_limit_per_minute)
    await rate_limit(f"files_put_token:{token[-32:]}", 10)  # retries of one upload link

    max_bytes = settings.max_upload_bytes
    too_large = AppError("file_too_large", "File exceeds the upload limit", 413, {"max": max_bytes})
    declared = request.headers.get("content-length")
    body = request.stream()
    if declared and declared.isdigit() and int(declared) > max_bytes:
        await _drain(body)
        raise too_large

    # Count bytes as they arrive: Content-Length can be absent (chunked) or lie
    with tempfile.SpooledTemporaryFile(max_size=_SPOOL_IN_MEMORY) as buf:
        size = 0
        async for chunk in body:
            size += len(chunk)
            if size > max_bytes:
                await _drain(body, size)  # continues the same stream
                raise too_large
            buf.write(chunk)
        if size == 0:
            raise AppError("empty_file", "The uploaded file is empty", 400)
        buf.seek(0)
        await run_in_threadpool(
            storage.internal.upload_fileobj, buf, settings.s3_bucket, key, ExtraArgs={"ContentType": content_type}
        )
    return {"key": key, "size": size}
