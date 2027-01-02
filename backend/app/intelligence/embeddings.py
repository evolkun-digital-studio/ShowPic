"""Local-only visual encoders. No automatic downloads or substitution between model spaces."""
import hashlib
import io
import json
import threading
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image


class EmbeddingUnavailable(RuntimeError):
    pass


@dataclass(frozen=True)
class ModelSpec:
    """A reviewed encoder: where app.scripts.fetch_embedding_models gets it and how its vector size is read."""
    family: str
    label: str
    model_id: str
    license: str
    model_type: str          # transformers config.model_type the weights must declare
    purpose: str


# The four encoder families, each in its own embedding space (vectors are never compared across them).
MODELS = {
    "dinov2": ModelSpec("dinov2", "DINOv2", "facebook/dinov2-base", "apache-2.0", "dinov2",
                        "Self-supervised visual features: texture, pattern and shape similarity."),
    "openclip": ModelSpec("openclip", "OpenCLIP", "laion/CLIP-ViT-B-32-laion2B-s34B-b79K", "mit", "clip",
                          "General image-text space trained on LAION-2B."),
    # Fixed-resolution SigLIP 2 checkpoints use the SigLIP architecture (model_type "siglip"); only the NaFlex
    # variants declare "siglip2". The weights are SigLIP 2's either way.
    "siglip2": ModelSpec("siglip2", "SigLIP 2", "google/siglip2-base-patch16-224", "apache-2.0", "siglip",
                         "Sigmoid-loss image-text space; strong zero-shot retrieval."),
    "fashionclip": ModelSpec("fashionclip", "FashionCLIP", "patrickjohncyh/fashion-clip", "mit", "clip",
                             "CLIP fine-tuned on fashion products: category, style and attribute similarity."),
}


def read_manifest(directory) -> dict | None:
    """The manifest of one model directory, or None. Cheap: no checksums, no model load."""
    path = Path(directory) / "manifest.json"
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text())
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def discover(root) -> dict[str, "LocalVisualEncoder"]:
    """Encoders under INTELLIGENCE_EMBEDDING_MODEL_DIR, keyed by family.

    The directory is either one model (it holds manifest.json) or a root with one sub-directory per model
    (dinov2/, openclip/, siglip2/, fashionclip/). Unknown or duplicate families are ignored; each encoder still
    verifies its own files before it loads."""
    if not root:
        return {}
    base = Path(root)
    manifest = read_manifest(base)
    candidates = [base] if manifest else sorted(p for p in base.iterdir() if p.is_dir()) if base.is_dir() else []
    found: dict[str, LocalVisualEncoder] = {}
    for directory in candidates:
        family = (read_manifest(directory) or {}).get("family")
        if family in LocalVisualEncoder.FAMILIES and family not in found:
            found[family] = LocalVisualEncoder(directory)
    return found


@dataclass(frozen=True)
class Embedding:
    space: str
    values: tuple[float, ...]

    @classmethod
    def validated(cls, space, values, dimension):
        vector = np.asarray(values, dtype=np.float32)
        if vector.shape != (dimension,) or not np.isfinite(vector).all():
            raise ValueError("Invalid embedding dimension or non-finite values")
        norm = float(np.linalg.norm(vector))
        if norm <= 0:
            raise ValueError("Zero embeddings cannot be compared")
        return cls(space, tuple(float(v) for v in vector / norm))

    def similarity(self, other):
        if self.space != other.space or len(self.values) != len(other.values):
            raise ValueError("Incompatible embedding spaces")
        return float(np.dot(self.values, other.values))


class LocalVisualEncoder:
    """A single lazily loaded CPU model per process with bounded inference concurrency.

    A reviewed directory must contain HF processor/config and safetensors weights plus
    manifest.json {family, model_id, revision, dimension, license, files:{name:sha256}}.
    No pickle weights, remote code, network resolution or arbitrary provider URLs.
    """
    FAMILIES = set(MODELS)

    def __init__(self, directory):
        self.directory = Path(directory).resolve() if directory else None
        self._lock = threading.Lock()
        self._model = self._processor = None
        self.manifest = None

    def _load(self):
        if self._model is not None:
            return
        if self.directory is None or not (self.directory / "manifest.json").is_file():
            raise EmbeddingUnavailable("LOCAL_MODEL_MANIFEST_MISSING")
        try:
            data = json.loads((self.directory / "manifest.json").read_text())
            if (data["family"] not in self.FAMILIES or not data["revision"] or not data["license"]
                    or len(data['model_id']) > 100 or len(data['revision']) > 60
                    or not 1 <= data["dimension"] <= 2048 or not data["files"]):
                raise ValueError("Invalid manifest")
            for name, digest in data["files"].items():
                path = (self.directory / name).resolve()
                if not path.is_relative_to(self.directory) or path.suffix not in {".json", ".txt", ".safetensors", ".model"}:
                    raise ValueError("Untrusted model artifact")
                with path.open("rb") as handle:
                    if hashlib.file_digest(handle, "sha256").hexdigest() != digest:
                        raise ValueError("Model checksum mismatch")
            artifacts = [p for p in self.directory.rglob("*") if p.is_file() and p.name != "manifest.json"]
            if not artifacts or any(p.relative_to(self.directory).as_posix() not in data["files"] for p in artifacts):
                raise ValueError("All model files must be listed in the reviewed manifest")
            if sum(p.stat().st_size for p in artifacts) > 1_800_000_000:
                raise ValueError('Model exceeds the bounded CPU artifact budget')
            # Restrict to safe tensor artifacts even if an unlisted pickle is present.
            import torch
            from transformers import AutoImageProcessor, AutoModel
            torch.set_num_threads(1)
            self._processor = AutoImageProcessor.from_pretrained(str(self.directory), local_files_only=True,
                                                                trust_remote_code=False)
            loaded = AutoModel.from_pretrained(str(self.directory), local_files_only=True,
                                               trust_remote_code=False, use_safetensors=True).eval().to("cpu")
            expected_type = MODELS[data['family']].model_type
            if loaded.config.model_type != expected_type:
                raise ValueError('Manifest family does not match the actual model architecture')
            self._model = loaded
            self.manifest = data
        except ImportError as exc:
            raise EmbeddingUnavailable("LOCAL_MODEL_DEPENDENCIES_MISSING") from exc
        except (KeyError, OSError, ValueError) as exc:
            raise EmbeddingUnavailable("LOCAL_MODEL_VALIDATION_FAILED") from exc

    def status(self):
        try:
            with self._lock:
                self._load()
            return {"status": "loaded", "family": self.manifest["family"], "model_id": self.manifest["model_id"],
                    "space": self.space, "dimension": self.manifest["dimension"],
                    "device": "cpu", "inference_verified": False}
        except EmbeddingUnavailable as exc:
            return {"status": "unavailable", "reason": str(exc), "inference_verified": False}

    @property
    def space(self):
        manifest_hash = hashlib.sha256(json.dumps(self.manifest, sort_keys=True).encode()).hexdigest()[:16]
        return f"{self.manifest['model_id']}@{self.manifest['revision']}:{manifest_hash}:image-v1"

    def extract(self, images: list[bytes]) -> list[Embedding]:
        if not 1 <= len(images) <= 8:
            raise ValueError("Embedding batch must contain 1 to 8 images")
        with self._lock:
            self._load()
            import torch
            decoded = [Image.open(io.BytesIO(raw)).convert("RGB") for raw in images]
            inputs = self._processor(images=decoded, return_tensors="pt")
            with torch.inference_mode():
                if self.manifest["family"] == "dinov2":
                    result = self._model(**inputs).last_hidden_state[:, 0]
                else:
                    result = self._model.get_image_features(**inputs)
                    if not isinstance(result, torch.Tensor):
                        result = result.pooler_output
            return [Embedding.validated(self.space, row, self.manifest["dimension"])
                    for row in result.detach().cpu().numpy()]
