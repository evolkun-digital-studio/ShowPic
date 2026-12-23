"""Client for the internal metadata cleaner (services/metadata-cleaner).

clean_image() sends one image to POST /api/clean and returns the metadata-free bytes. The result is checked
here too (opens with Pillow, same size as the input), so a broken or truncated response is never stored.
"""

import io
import logging
import os
import time

import httpx
from PIL import Image

from app.core.config import settings

log = logging.getLogger("cleaner")

TIMEOUT_SECONDS = 60.0
RETRIES = 2  # extra attempts on connection errors and 5xx
_TYPES = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp"}


class CleanerError(Exception):
    """The cleaner is unreachable, refused the image, or returned something unusable."""


def _size(data: bytes) -> tuple[int, int]:
    with Image.open(io.BytesIO(data)) as im:
        im.verify()  # structural check; size is read from the header
        return im.size


def clean_image(data: bytes, filename: str, *, transport: httpx.BaseTransport | None = None) -> bytes:
    ext = os.path.splitext(filename)[1].lower()
    if ext not in _TYPES:
        raise CleanerError(f"unsupported image type {ext or '(none)'}")
    try:
        expected = _size(data)
    except Exception as exc:
        raise CleanerError("input is not a readable image") from exc

    url = settings.metadata_cleaner_url.rstrip("/") + "/api/clean"
    headers = {"X-Cleaner-Token": settings.cleaner_token}
    last: str = ""
    with httpx.Client(timeout=TIMEOUT_SECONDS, transport=transport) as client:
        for attempt in range(RETRIES + 1):
            if attempt:
                time.sleep(0.5 * 2 ** (attempt - 1))
            try:
                r = client.post(
                    url,
                    headers=headers,
                    files={"file": (f"image{ext}", data, _TYPES[ext])},
                    data={"ai_label": settings.ai_label},
                )
            except httpx.TransportError as exc:  # connection refused, DNS, timeouts
                last = f"cleaner unreachable: {type(exc).__name__}"
                continue
            if r.status_code >= 500:
                last = f"cleaner error {r.status_code}"
                continue
            if r.status_code != 200:  # 4xx: retrying will not help (bad token, type, size)
                raise CleanerError(f"cleaner refused the image ({r.status_code})")
            break
        else:
            raise CleanerError(last or "cleaner failed")

    cleaned = r.content
    try:
        got = _size(cleaned)
    except Exception as exc:
        raise CleanerError("cleaner returned an unreadable image") from exc
    if got != expected:
        raise CleanerError(f"cleaner changed the image size {expected} -> {got}")
    log.info(
        "cleaned %s: %sx%s tags %s -> %s",
        ext, got[0], got[1], r.headers.get("X-Tags-Before"), r.headers.get("X-Tags-After"),
    )
    return cleaned
