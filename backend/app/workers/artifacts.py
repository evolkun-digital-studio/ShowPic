"""Versioned deterministic artifact cache (no semantic/learned embeddings in Phase 1).

Two layers:
- Durable: versioned_artifacts rows keyed by (entity, kind, input_hash, algorithm/preprocessing/mask versions).
  Garment analysis and the a*b* QA signature live here. A changed source (new hash) or a bumped version constant
  misses the cache and recomputes; old rows stay for lineage. Later ML artifacts (source mask, SigLIP/DINO
  embeddings, logo/detail regions) are new `kind`s with their own algorithm_version; vectors go in object storage
  or a per-model table, never a shared fixed-width column.
- Per-process: object bytes and their normalised renditions, keyed by (object key, ETag, transform version). A HEAD
  request validates the ETag, so an overwritten object is never served stale. Bounded by ARTIFACT_MEMORY_CACHE_MB.
"""

import hashlib
import threading
import uuid
from collections import OrderedDict
from collections.abc import Callable

from sqlalchemy import select

from app.core import storage
from app.core.config import settings
from app.db.models import VersionedArtifact
from app.db.session import sync_session

PREPROCESSING_VERSION = "pil-rgba-v1"
ANALYSIS_VERSION = "garment-analysis-v1"
AB_SIGNATURE_VERSION = "lab-ab-64-v1"
MASK_VERSION = "builtin-garment-mask-v1"
BRAND_REF_VERSION = "brand-ref-png-v1"  # imaging.load -> to_png
REENCODE_VERSION = "reencode-v1"  # imaging.reencode (metadata strip + MAX_SIDE cap)


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def find(garment_id: uuid.UUID, kind: str, input_hash: str, algorithm_version: str):
    with sync_session() as db:
        return db.scalar(
            select(VersionedArtifact).where(
                VersionedArtifact.entity_type == "garment",
                VersionedArtifact.entity_id == garment_id,
                VersionedArtifact.kind == kind,
                VersionedArtifact.input_hash == input_hash,
                VersionedArtifact.algorithm_version == algorithm_version,
                VersionedArtifact.preprocessing_version == PREPROCESSING_VERSION,
                VersionedArtifact.mask_version == MASK_VERSION,
            )
        )


def put(
    *, garment_id, workspace_id, kind: str, input_hash: str, algorithm_version: str, payload: dict, object_key=None
):
    with sync_session() as db:
        existing = db.scalar(
            select(VersionedArtifact).where(
                VersionedArtifact.workspace_id == workspace_id,
                VersionedArtifact.entity_type == "garment",
                VersionedArtifact.entity_id == garment_id,
                VersionedArtifact.kind == kind,
                VersionedArtifact.input_hash == input_hash,
                VersionedArtifact.algorithm_version == algorithm_version,
                VersionedArtifact.preprocessing_version == PREPROCESSING_VERSION,
                VersionedArtifact.mask_version == MASK_VERSION,
            )
        )
        if existing:
            return existing
        row = VersionedArtifact(
            workspace_id=workspace_id,
            entity_type="garment",
            entity_id=garment_id,
            kind=kind,
            input_hash=input_hash,
            algorithm_version=algorithm_version,
            preprocessing_version=PREPROCESSING_VERSION,
            mask_version=MASK_VERSION,
            object_key=object_key,
            payload=payload,
        )
        db.add(row)
        return row


def versions(input_hash: str) -> dict:
    return {
        "input_hash": input_hash,
        "preprocessing": PREPROCESSING_VERSION,
        "analysis": ANALYSIS_VERSION,
        "ab_signature": AB_SIGNATURE_VERSION,
        "mask": MASK_VERSION,
    }


# ---------------------------------------------------------------- per-process object/rendition cache
_lock = threading.Lock()
_entries: OrderedDict[tuple[str, str, str], bytes] = OrderedDict()
_size = 0
stats = {"hits": 0, "misses": 0}


def _budget() -> int:
    return settings.artifact_memory_cache_mb * 1024 * 1024


def object_bytes(key: str, *, transform_version: str = "raw", transform: Callable[[bytes], bytes] | None = None):
    """Bytes of `key` (optionally normalised by `transform`), reused across outputs while the object is unchanged.
    One HEAD (no body) on a hit instead of GET + decode + re-encode."""
    global _size
    meta = storage.head(key)
    etag = (meta or {}).get("ETag", "").strip('"')
    if not etag:  # cannot validate freshness: do not cache
        data = storage.get_bytes(key)
        return transform(data) if transform else data
    ck = (key, etag, transform_version)
    with _lock:
        hit = _entries.get(ck)
        if hit is not None:
            _entries.move_to_end(ck)
            stats["hits"] += 1
            return hit
    stats["misses"] += 1
    data = storage.get_bytes(key)
    value = transform(data) if transform else data
    if len(value) <= _budget() // 4:
        with _lock:
            if ck not in _entries:
                _entries[ck] = value
                _size += len(value)
            while _size > _budget() and _entries:
                _, old = _entries.popitem(last=False)
                _size -= len(old)
    return value


def clear_memory_cache() -> None:
    global _size
    with _lock:
        _entries.clear()
        _size = 0
        stats.update(hits=0, misses=0)
