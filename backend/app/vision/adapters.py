"""Library adapters behind app.vision.base. Imported only when a flag-enabled model is first loaded.

Dependencies live in requirements-vision.txt (torch, open_clip_torch, transformers) and are NOT in the default
image: the generation/API workers never pay for them. The unit tests exercise the registry with fake loaders; these
adapters are exercised by the Phase 2B benchmark run (scripts/evaluate_fidelity.py signals ...).
"""

from __future__ import annotations

from pathlib import Path

import numpy as np

from app.vision.base import BaseModel, Features, ModelSpec


def _l2(x: np.ndarray) -> np.ndarray:
    x = np.asarray(x, dtype=np.float32)
    return x / np.clip(np.linalg.norm(x, axis=-1, keepdims=True), 1e-12, None)


def _cache_dir() -> str | None:
    from app.core.config import settings

    return settings.vision_model_dir or None


class OpenClipModel(BaseModel):
    def __init__(self, spec, *, device, resolved_revision, model, preprocess, tokenizer):
        super().__init__(spec, device=device, resolved_revision=resolved_revision)
        self._model, self._preprocess, self._tokenizer = model, preprocess, tokenizer

    def embed_image(self, images):
        import torch

        batch = torch.stack([self._preprocess(im.convert("RGB")) for im in images]).to(self.device)
        with torch.inference_mode():
            return _l2(self._model.encode_image(batch).float().cpu().numpy())

    def embed_text(self, texts):
        import torch

        tokens = self._tokenizer(texts).to(self.device)
        with torch.inference_mode():
            return _l2(self._model.encode_text(tokens).float().cpu().numpy())


def load_openclip(spec: ModelSpec, device: str) -> OpenClipModel:
    import open_clip

    if spec.model_id.startswith("hf-hub:"):
        from huggingface_hub import snapshot_download

        # Load the pinned snapshot itself: "hf-hub:<repo>" would silently load whatever main is today.
        local = Path(snapshot_download(spec.model_id[7:], revision=spec.revision, cache_dir=_cache_dir()))
        try:
            model, _, preprocess = open_clip.create_model_and_transforms(f"local-dir:{local}")
            tokenizer = open_clip.get_tokenizer(f"local-dir:{local}")
            resolved = local.name  # snapshot directory name = commit sha
        except Exception:  # open_clip without local-dir support: usable for exploration, never cached
            model, _, preprocess = open_clip.create_model_and_transforms(spec.model_id, cache_dir=_cache_dir())
            tokenizer = open_clip.get_tokenizer(spec.model_id)
            resolved = "unknown"
    else:
        arch, pretrained = spec.model_id.split("/", 1)
        model, _, preprocess = open_clip.create_model_and_transforms(arch, pretrained=pretrained,
                                                                     cache_dir=_cache_dir())
        tokenizer = open_clip.get_tokenizer(arch)
        resolved = pretrained
    model.eval().to(device)
    return OpenClipModel(spec, device=device, resolved_revision=resolved, model=model, preprocess=preprocess,
                         tokenizer=tokenizer)


class HfSiglipModel(BaseModel):
    def __init__(self, spec, *, device, resolved_revision, model, processor):
        super().__init__(spec, device=device, resolved_revision=resolved_revision)
        self._model, self._processor = model, processor

    def embed_image(self, images):
        import torch

        inputs = self._processor(images=[im.convert("RGB") for im in images], return_tensors="pt").to(self.device)
        with torch.inference_mode():
            return _l2(self._model.get_image_features(**inputs).float().cpu().numpy())

    def embed_text(self, texts):
        import torch

        # SigLIP was trained with max_length padding; shorter padding changes the embedding.
        inputs = self._processor(text=texts, padding="max_length", max_length=64, truncation=True,
                                 return_tensors="pt").to(self.device)
        with torch.inference_mode():
            return _l2(self._model.get_text_features(**inputs).float().cpu().numpy())


def load_hf_siglip(spec: ModelSpec, device: str) -> HfSiglipModel:
    from transformers import AutoModel, AutoProcessor

    model = AutoModel.from_pretrained(spec.model_id, revision=spec.revision, cache_dir=_cache_dir()).eval().to(device)
    processor = AutoProcessor.from_pretrained(spec.model_id, revision=spec.revision, cache_dir=_cache_dir())
    return HfSiglipModel(spec, device=device, resolved_revision=getattr(model.config, "_commit_hash", None),
                         model=model, processor=processor)


class HfDinoModel(BaseModel):
    def __init__(self, spec, *, device, resolved_revision, model, processor):
        super().__init__(spec, device=device, resolved_revision=resolved_revision)
        self._model, self._processor = model, processor
        self._registers = int(getattr(model.config, "num_register_tokens", 0) or 0)
        self._patch = int(model.config.patch_size)

    def extract_features(self, images):
        import torch

        inputs = self._processor(images=[im.convert("RGB") for im in images], return_tensors="pt").to(self.device)
        with torch.inference_mode():
            out = self._model(**inputs)
        h, w = (int(s) // self._patch for s in inputs["pixel_values"].shape[-2:])
        cls = out.pooler_output.float().cpu().numpy()  # layer-normed CLS token
        tokens = out.last_hidden_state.float().cpu().numpy()[:, 1 + self._registers:]  # drop CLS + registers
        return [Features(global_=_l2(cls[i]), patches=_l2(tokens[i]), grid=(h, w)) for i in range(len(images))]

    def embed_image(self, images):
        return np.stack([f.global_ for f in self.extract_features(images)])


def load_hf_dinov2(spec: ModelSpec, device: str) -> HfDinoModel:
    from transformers import AutoImageProcessor, AutoModel

    model = AutoModel.from_pretrained(spec.model_id, revision=spec.revision, cache_dir=_cache_dir()).eval().to(device)
    processor = AutoImageProcessor.from_pretrained(spec.model_id, revision=spec.revision, cache_dir=_cache_dir())
    return HfDinoModel(spec, device=device, resolved_revision=getattr(model.config, "_commit_hash", None),
                       model=model, processor=processor)


LOADERS = {"openclip": load_openclip, "hf_siglip": load_hf_siglip, "hf_dinov2": load_hf_dinov2}
