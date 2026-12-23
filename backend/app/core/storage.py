"""S3-compatible storage: MinIO locally, Cloudflare R2 in production.

Two clients: the internal one talks to the storage service from inside Docker; the public one signs URLs
with the hostname the browser can reach (the host is part of the signature).

FILES_MODE=proxy (default): the browser never talks to storage. presign_get/presign_put return same-origin API URLs
({PUBLIC_API_BASE}/v1/files/{token}) served by app.modules.files. FILES_MODE=presigned: direct pre-signed S3 URLs.
Keys: ws/{workspace}/uploads/..., ws/{workspace}/outputs/..., ws/{workspace}/exports/...,
ws/{workspace}/previews/... (watermarked, unkept), ws/{workspace}/display/... (clean on-screen copy, kept)

Raw generated files (ws/*/outputs/...) are never signed for the browser: presign_get refuses them, and the /v1/files
proxy refuses them too. The browser sees previews/display copies; full resolution only via the download endpoint.
"""

import io
import logging
import uuid

import boto3
from botocore.config import Config

from app.core.config import settings
from app.core.filetokens import make_file_token

# Two retries plus the initial try cap a dead endpoint at roughly 3 * (5 + 60) seconds plus bounded backoff,
# leaving ample room below the broker's 3600-second visibility timeout for the task to fail and be redelivered.
_cfg = Config(
    signature_version="s3v4",
    s3={"addressing_style": "path"},
    connect_timeout=5,
    read_timeout=60,
    retries={"max_attempts": 2, "mode": "standard"},
)


def _client(endpoint: str):
    return boto3.client(
        "s3",
        endpoint_url=endpoint,
        aws_access_key_id=settings.s3_access_key,
        aws_secret_access_key=settings.s3_secret_key,
        region_name=settings.s3_region,
        config=_cfg,
    )


log = logging.getLogger("storage")
internal = _client(settings.s3_endpoint_internal)
public = _client(settings.s3_endpoint_public)

ALLOWED_TYPES = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}


def upload_key(workspace_id, content_type: str) -> str:
    return f"ws/{workspace_id}/uploads/{uuid.uuid4()}.{ALLOWED_TYPES[content_type]}"


def output_key(workspace_id, shoot_id, position: int) -> str:
    return f"ws/{workspace_id}/outputs/{shoot_id}/{position}-{uuid.uuid4().hex[:8]}.png"


def candidate_key(workspace_id, shoot_id, output_id, attempt_id) -> str:
    return f"ws/{workspace_id}/candidates/{shoot_id}/{output_id}/{attempt_id}.png"


def preview_key(workspace_id, shoot_id, position: int) -> str:
    return f"ws/{workspace_id}/previews/{shoot_id}/{position}-{uuid.uuid4().hex[:8]}.jpg"


def display_key(workspace_id, shoot_id, position: int, ext: str = ".jpg") -> str:
    return f"ws/{workspace_id}/display/{shoot_id}/{position}-{uuid.uuid4().hex[:8]}{ext}"


RAW_PREFIXES = ("outputs", "candidates")


def is_raw_output(key: str | None) -> bool:
    """A full-resolution generated file (final output or provider candidate): never served to the browser."""
    parts = (key or "").split("/")
    return len(parts) > 3 and parts[0] == "ws" and parts[2] in RAW_PREFIXES


def _proxy_url(token: str) -> str:
    return f"{settings.public_api_base.rstrip('/')}/v1/files/{token}"


def presign_put(key: str, content_type: str) -> str:
    if settings.files_mode == "proxy":
        return _proxy_url(make_file_token(key, "put", settings.presign_expiry_seconds, content_type=content_type))
    return public.generate_presigned_url(
        "put_object",
        Params={"Bucket": settings.s3_bucket, "Key": key, "ContentType": content_type},
        ExpiresIn=settings.presign_expiry_seconds,
    )


def presign_get(key: str | None) -> str | None:
    if not key:
        return None
    if is_raw_output(key):  # fail closed: a code path that forgot the preview gets no image, never the raw file
        log.error("refused to sign a raw output for the browser: %s", key)
        return None
    if settings.files_mode == "proxy":
        return _proxy_url(make_file_token(key, "get", settings.presign_expiry_seconds))
    return public.generate_presigned_url(
        "get_object", Params={"Bucket": settings.s3_bucket, "Key": key}, ExpiresIn=settings.presign_expiry_seconds
    )


def head(key: str) -> dict | None:
    try:
        return internal.head_object(Bucket=settings.s3_bucket, Key=key)
    except internal.exceptions.ClientError:
        return None


def get_bytes(key: str) -> bytes:
    return internal.get_object(Bucket=settings.s3_bucket, Key=key)["Body"].read()


def put_bytes(key: str, data: bytes, content_type: str = "image/png") -> None:
    internal.upload_fileobj(io.BytesIO(data), settings.s3_bucket, key, ExtraArgs={"ContentType": content_type})


def delete_prefix(prefix: str) -> None:
    paginator = internal.get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=settings.s3_bucket, Prefix=prefix):
        objs = [{"Key": o["Key"]} for o in page.get("Contents", [])]
        if objs:
            internal.delete_objects(Bucket=settings.s3_bucket, Delete={"Objects": objs})


def list_keys(prefix: str) -> list[tuple[str, float]]:
    """(key, last-modified timestamp) for every object under prefix."""
    out: list[tuple[str, float]] = []
    paginator = internal.get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=settings.s3_bucket, Prefix=prefix):
        out += [(o["Key"], o["LastModified"].timestamp()) for o in page.get("Contents", [])]
    return out


def delete_key(key: str) -> None:
    internal.delete_object(Bucket=settings.s3_bucket, Key=key)
