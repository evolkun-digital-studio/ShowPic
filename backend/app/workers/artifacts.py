"""Versioned deterministic artifact cache (Phase 1) and Phase 2 ML artifact identity.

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


ENTITY_TYPES = ("garment", "generation_attempt", "output")


def _identity_filter(*, entity_type, entity_id, kind, input_hash, algorithm_version, preprocessing_version,
                     mask_version, workspace_id=None):
    if entity_type not in ENTITY_TYPES:
        raise ValueError(f"unknown artifact entity type {entity_type!r}")
    clauses = [
        VersionedArtifact.entity_type == entity_type,
        VersionedArtifact.entity_id == entity_id,
        VersionedArtifact.kind == kind,
        VersionedArtifact.input_hash == input_hash,
        VersionedArtifact.algorithm_version == algorithm_version,
        VersionedArtifact.preprocessing_version == preprocessing_version,
        VersionedArtifact.mask_version == mask_version,
    ]
    if workspace_id is not None:
        clauses.append(VersionedArtifact.workspace_id == workspace_id)
    return clauses


def find_entity(
    *,
    workspace_id,
    entity_type: str,
    entity_id,
    kind: str,
    input_hash: str,
    algorithm_version: str,
    preprocessing_version: str = PREPROCESSING_VERSION,
    mask_version: str = MASK_VERSION,
):
    """Exact-identity lookup. Every identity column must match, so an embedding made with another model revision,
    preprocessing or mask is never silently reused. Always workspace-scoped."""
    if workspace_id is None:
        raise ValueError("workspace_id is required")
    with sync_session() as db:
        return db.scalar(select(VersionedArtifact).where(*_identity_filter(
            workspace_id=workspace_id, entity_type=entity_type, entity_id=entity_id, kind=kind,
            input_hash=input_hash, algorithm_version=algorithm_version,
            preprocessing_version=preprocessing_version, mask_version=mask_version)))


def put_entity(
    *,
    workspace_id,
    entity_type: str,
    entity_id,
    kind: str,
    input_hash: str,
    algorithm_version: str,
    payload: dict,
    object_key=None,
    preprocessing_version: str = PREPROCESSING_VERSION,
    mask_version: str = MASK_VERSION,
):
    """Insert once per identity; a concurrent or repeated put returns the existing row (first writer wins)."""
    if workspace_id is None:
        raise ValueError("workspace_id is required")
    identity = dict(workspace_id=workspace_id, entity_type=entity_type, entity_id=entity_id, kind=kind,
                    input_hash=input_hash, algorithm_version=algorithm_version,
                    preprocessing_version=preprocessing_version, mask_version=mask_version)
    with sync_session() as db:
        existing = db.scalar(select(VersionedArtifact).where(*_identity_filter(**identity)))
        if existing:
            return existing
        row = VersionedArtifact(**identity, object_key=object_key, payload=payload)
        db.add(row)
        return row


def find(garment_id: uuid.UUID, kind: str, input_hash: str, algorithm_version: str):
    """Phase 1 garment lookup (garment ids are globally unique, so no workspace filter here)."""
    with sync_session() as db:
        return db.scalar(select(VersionedArtifact).where(*_identity_filter(
            entity_type="garment", entity_id=garment_id, kind=kind, input_hash=input_hash,
            algorithm_version=algorithm_version, preprocessing_version=PREPROCESSING_VERSION,
            mask_version=MASK_VERSION)))


def put(
    *, garment_id, workspace_id, kind: str, input_hash: str, algorithm_version: str, payload: dict, object_key=None
):
    return put_entity(workspace_id=workspace_id, entity_type="garment", entity_id=garment_id, kind=kind,
                      input_hash=input_hash, algorithm_version=algorithm_version, payload=payload,
                      object_key=object_key)


# ---------------------------------------------------------------- Phase 2 ML artifacts
def ml_identity(model_meta: dict, feature_type: str, *, mask_version: str = "none") -> dict:
    """versioned_artifacts identity columns for a model output. Raises UnpinnedModel for unresolved revisions."""
    from app.vision.base import artifact_version

    return {
        "algorithm_version": artifact_version(model_meta, feature_type),
        "preprocessing_version": model_meta["preprocessing_version"],
        "mask_version": mask_version,
    }


def vector_key(workspace_id, entity_type: str, entity_id, kind: str, algorithm_version: str, sha: str) -> str:
    return (f"ws/{workspace_id}/ml/{entity_type}/{entity_id}/{kind}/"
            f"{algorithm_version.replace(':', '_')}-{sha[:12]}.npy")


def encode_vector(array) -> tuple[bytes, str]:
    import io

    import numpy as np

    buf = io.BytesIO()
    np.save(buf, np.ascontiguousarray(array, dtype=np.float32), allow_pickle=False)
    data = buf.getvalue()
    return data, digest(data)


def decode_vector(data: bytes, expected_sha: str | None = None):
    import io

    import numpy as np

    if expected_sha is not None and digest(data) != expected_sha:
        raise ValueError("vector artifact bytes do not match their recorded sha256")
    return np.load(io.BytesIO(data), allow_pickle=False)


def put_vector(
    *,
    workspace_id,
    entity_type: str,
    entity_id,
    kind: str,
    input_hash: str,
    identity: dict,
    array,
    model_meta: dict,
    extra: dict | None = None,
):
    """Store an embedding/feature tensor in object storage (never a fixed-width DB column) plus its identity row."""
    data, sha = encode_vector(array)
    key = vector_key(workspace_id, entity_type, entity_id, kind, identity["algorithm_version"], sha)
    storage.put_bytes(key, data, content_type="application/octet-stream")
    return put_entity(
        workspace_id=workspace_id, entity_type=entity_type, entity_id=entity_id, kind=kind, input_hash=input_hash,
        object_key=key, payload={"shape": list(array.shape), "dtype": "float32", "sha256": sha,
                                 "model": model_meta, **(extra or {})},
        **identity,
    )


def load_vector(row):
    return decode_vector(storage.get_bytes(row.object_key), row.payload.get("sha256"))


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
