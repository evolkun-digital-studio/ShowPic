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
    FAMILIES = {"dinov2", "siglip2", "openclip", "fashionclip"}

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
            expected_type = {'dinov2': 'dinov2', 'siglip2': 'siglip2', 'openclip': 'clip', 'fashionclip': 'clip'}[data['family']]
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
            return {"status": "loaded", "space": self.space, "dimension": self.manifest["dimension"],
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
