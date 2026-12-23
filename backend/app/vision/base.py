"""Shared vision model layer: one place that knows how to load, identify and reuse every Phase 2 model.

Person 2 (embeddings/retrieval) and Person 3 (segmentation/fidelity QA) both call `registry.get(key)`; nobody loads a
Hugging Face / open_clip model anywhere else. Rules this module enforces:

- Opt-in: a model loads only when its settings flag (VISION_*_ENABLED) is on. With every flag off nothing here
  imports torch, and the production path is unchanged.
- Lazy + reused: the first get() in a process loads the model under a lock; every later call (any thread of the
  worker pool) reuses it. A multi-hundred-MB model is never reloaded per image.
- Identified: every loaded model reports exact metadata (family, model id, resolved revision, preprocessing version,
  dims, device, precision). `artifact_version` is derived from that metadata, so an embedding made with a different
  checkpoint or preprocessing never matches a cached one. A model whose revision cannot be resolved refuses to
  produce an artifact version (UnpinnedModel) - it can be explored, never cached.
- Isolated: try_get() returns None instead of raising, so a broken or missing model degrades the experimental
  signal and never the generation that already succeeded.
"""

from __future__ import annotations

import hashlib
import json
import logging
import resource
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Protocol, runtime_checkable

import numpy as np
from PIL import Image

log = logging.getLogger("vision")

CAPABILITIES = ("embed_image", "embed_text", "extract_features", "segment", "detect")


class ModelDisabled(RuntimeError):
    """The model's VISION_*_ENABLED flag is off."""


class UnknownModel(KeyError):
    pass


class UnpinnedModel(RuntimeError):
    """The loaded weights have no resolvable revision, so artifacts made with them would not be reproducible."""


class CapabilityMissing(NotImplementedError):
    pass


@dataclass(frozen=True)
class ModelSpec:
    key: str  # registry key, stable across code changes ("dinov2-small")
    family: str  # openclip | siglip2 | dinov2 | fashion | sam2 | grounding_dino
    model_id: str  # exact library identifier (open_clip arch/pretrained tag or HF repo id)
    revision: str  # requested revision: an HF commit sha, or "main" which is resolved and recorded at load time
    preprocessing_version: str  # bump when resize/crop/normalisation used before the model changes
    dims: int | None  # embedding width (None for segmenters/detectors)
    flag: str  # Settings attribute that enables the model
    capabilities: frozenset[str]
    precision: str = "fp32"
    licence: str = "unverified"  # code + weights licence as checked; "unverified" blocks shipping, not experiments
    loader: str = ""  # adapter name in app.vision.adapters
    notes: str = ""

    def __post_init__(self):
        unknown = set(self.capabilities) - set(CAPABILITIES)
        if unknown:
            raise ValueError(f"{self.key}: unknown capabilities {sorted(unknown)}")
        if len(self.key) > 24:  # artifact_version must fit versioned_artifacts.algorithm_version (60)
            raise ValueError(f"{self.key}: registry key longer than 24 characters")


@dataclass(frozen=True)
class Features:
    """Global + local features of one image. patches is (h*w, D) in row-major grid order, or None."""

    global_: np.ndarray  # (D,) L2-normalised
    patches: np.ndarray | None = None  # (h*w, D) L2-normalised per patch
    grid: tuple[int, int] | None = None  # (h, w) of the patch grid


@runtime_checkable
class VisionModel(Protocol):
    spec: ModelSpec

    def metadata(self) -> dict: ...

    def embed_image(self, images: list[Image.Image]) -> np.ndarray: ...  # (N, D) L2-normalised

    def embed_text(self, texts: list[str]) -> np.ndarray: ...  # (N, D) L2-normalised

    def extract_features(self, images: list[Image.Image]) -> list[Features]: ...

    def segment(self, image: Image.Image, prompt: dict) -> np.ndarray: ...  # bool mask (H, W)


class BaseModel:
    """Adapters subclass this; unsupported capabilities raise CapabilityMissing."""

    def __init__(self, spec: ModelSpec, *, device: str, resolved_revision: str | None):
        self.spec = spec
        self.device = device
        self.resolved_revision = resolved_revision

    def metadata(self) -> dict:
        return model_metadata(self.spec, device=self.device, resolved_revision=self.resolved_revision)

    def embed_image(self, images):
        raise CapabilityMissing(f"{self.spec.key} cannot embed images")

    def embed_text(self, texts):
        raise CapabilityMissing(f"{self.spec.key} cannot embed text")

    def extract_features(self, images):
        raise CapabilityMissing(f"{self.spec.key} has no feature extractor")

    def segment(self, image, prompt):
        raise CapabilityMissing(f"{self.spec.key} cannot segment")


def _revision_is_pinned(revision: str | None) -> bool:
    return bool(revision) and revision not in ("main", "latest", "unknown")


def model_metadata(spec: ModelSpec, *, device: str, resolved_revision: str | None) -> dict:
    return {
        "key": spec.key,
        "family": spec.family,
        "model_id": spec.model_id,
        "revision_requested": spec.revision,
        "revision": resolved_revision,
        "preprocessing_version": spec.preprocessing_version,
        "dims": spec.dims,
        "device": device,
        "precision": spec.precision,
        "licence": spec.licence,
    }


def artifact_version(meta: dict, feature_type: str) -> str:
    """Deterministic algorithm_version for versioned_artifacts: "<key>:<feature>:<12 hex>" (<= 60 chars).

    The hash covers everything that changes the numbers: model id, resolved revision, preprocessing, dims, precision
    and the feature type. Device is excluded on purpose (cpu vs cuda fp32 results are interchangeable for caching)."""
    if not _revision_is_pinned(meta.get("revision")):
        raise UnpinnedModel(f"{meta.get('key')}: revision {meta.get('revision')!r} is not a pinned commit/tag")
    identity = {k: meta[k] for k in ("model_id", "revision", "preprocessing_version", "dims", "precision")}
    identity["feature_type"] = feature_type
    digest = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()[:12]
    version = f"{meta['key']}:{feature_type}:{digest}"
    if len(version) > 60:
        raise ValueError(f"artifact version too long: {version}")
    return version


def resolve_device(requested: str) -> str:
    """cuda/mps only when torch is importable and the device exists; otherwise cpu (never an error)."""
    if requested == "cpu":
        return "cpu"
    try:
        import torch
    except ImportError:
        return "cpu"
    if requested == "cuda" and torch.cuda.is_available():
        return "cuda"
    if requested == "mps" and getattr(torch.backends, "mps", None) and torch.backends.mps.is_available():
        return "mps"
    log.warning("vision device %s unavailable, using cpu", requested)
    return "cpu"


def _peak_rss_mb() -> float:
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return peak / (1024 * 1024) if sys.platform == "darwin" else peak / 1024  # bytes on macOS, KiB on Linux


Loader = Callable[[ModelSpec, str], BaseModel]


@dataclass
class _Slot:
    spec: ModelSpec
    loader: Loader | None
    model: BaseModel | None = None
    lock: threading.Lock = field(default_factory=threading.Lock)
    stats: dict = field(default_factory=dict)
    failed: str | None = None


class Registry:
    def __init__(self, settings_getter: Callable[[], object] | None = None):
        self._slots: dict[str, _Slot] = {}
        self._settings_getter = settings_getter

    def _settings(self):
        if self._settings_getter is not None:
            return self._settings_getter()
        from app.core.config import settings

        return settings

    def register(self, spec: ModelSpec, loader: Loader | None = None, *, replace: bool = False) -> None:
        if spec.key in self._slots and not replace:
            raise ValueError(f"model {spec.key} already registered")
        self._slots[spec.key] = _Slot(spec=spec, loader=loader)

    def spec(self, key: str) -> ModelSpec:
        try:
            return self._slots[key].spec
        except KeyError:
            raise UnknownModel(key) from None

    def specs(self) -> list[ModelSpec]:
        return [slot.spec for slot in self._slots.values()]

    def enabled(self, key: str) -> bool:
        return bool(getattr(self._settings(), self.spec(key).flag, False))

    def get(self, key: str) -> BaseModel:
        slot = self._slots.get(key)
        if slot is None:
            raise UnknownModel(key)
        if not self.enabled(key):
            raise ModelDisabled(f"{key} is disabled ({slot.spec.flag.upper()}=false)")
        if slot.model is not None:
            return slot.model
        with slot.lock:
            if slot.model is None:
                loader = slot.loader or _default_loader(slot.spec)
                device = resolve_device(getattr(self._settings(), "vision_device", "cpu"))
                rss_before = _peak_rss_mb()
                started = time.perf_counter()
                try:
                    model = loader(slot.spec, device)
                except Exception as exc:
                    slot.failed = f"{type(exc).__name__}: {exc}"
                    raise
                slot.stats = {
                    "load_ms": int((time.perf_counter() - started) * 1000),
                    "peak_rss_mb_before": round(rss_before, 1),
                    "peak_rss_mb_after": round(_peak_rss_mb(), 1),
                }
                slot.failed = None
                slot.model = model
                log.info("loaded vision model %s on %s in %d ms", key, device, slot.stats["load_ms"])
        return slot.model

    def try_get(self, key: str) -> BaseModel | None:
        """get() that never raises: experimental callers degrade instead of failing the job."""
        try:
            return self.get(key)
        except ModelDisabled:
            return None
        except Exception:
            log.exception("vision model %s unavailable", key)
            return None

    def status(self) -> list[dict]:
        out = []
        for key, slot in self._slots.items():
            out.append({
                "key": key,
                "family": slot.spec.family,
                "model_id": slot.spec.model_id,
                "enabled": self.enabled(key),
                "loaded": slot.model is not None,
                "failed": slot.failed,
                "licence": slot.spec.licence,
                **({"metadata": slot.model.metadata()} if slot.model is not None else {}),
                **slot.stats,
            })
        return out

    def unload(self, key: str | None = None) -> None:
        for k, slot in self._slots.items():
            if key is None or k == key:
                with slot.lock:
                    slot.model = None
                    slot.stats = {}
                    slot.failed = None


def _default_loader(spec: ModelSpec) -> Loader:
    from app.vision import adapters

    loader = adapters.LOADERS.get(spec.loader)
    if loader is None:
        raise CapabilityMissing(f"{spec.key}: no adapter {spec.loader!r} (planned for a later Phase 2 step)")
    return loader
