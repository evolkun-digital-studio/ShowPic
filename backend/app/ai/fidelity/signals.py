"""Garment-fidelity signals: each returns named component scores in [0, 1]-ish ranges, higher = more faithful.

Signals compare the SOURCE GARMENT REGION with the GENERATED GARMENT REGION, never the whole photoshoot:
- source region: the product photo's mask (imaging.Apparel_mask, plain-background baseline)
- generated region: the current QA mask (imaging.output_Apparel_mask, rembg u2net_cloth_seg)
Pixels outside the mask are filled with neutral grey so scene colour does not leak into an embedding.

No signal here gates production. They are computed by the benchmark (scripts/evaluate_fidelity.py signals) and, when
FIDELITY_V2_ENABLED, in shadow mode. Component scores are kept separate; a combined score exists only as a model
fitted on the development split (metrics.fit_logistic) and reported with its weights.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field

import numpy as np
from PIL import Image

from app.ai import imaging

CROP_VERSION = "garment-crop-grey-v1"
TEXTURE_VERSION = "lbp-u8-r1-v1"
LOCAL_VERSION = "patch-mnn-v1"
NEUTRAL = (127, 127, 127)


@dataclass
class GarmentView:
    """One image prepared for signals: the original, its garment mask (bool, any resolution) and a grey-filled crop."""

    image: Image.Image
    mask: np.ndarray
    mask_source: str
    crop: Image.Image
    crop_mask: np.ndarray  # mask resized to crop.size (H, W) bool
    cache: dict = field(default_factory=dict)  # per-model features, so a source is embedded once per run


def garment_crop(image: Image.Image, mask: np.ndarray, *, pad: float = 0.06) -> tuple[Image.Image, np.ndarray]:
    """Bounding-box crop of the mask (padded), with non-garment pixels set to neutral grey."""
    img = image.convert("RGB")
    m = np.asarray(Image.fromarray(mask.astype(np.uint8) * 255).resize(img.size, Image.NEAREST)) > 127
    if not m.any():
        return img, np.ones((img.height, img.width), bool)
    ys, xs = np.nonzero(m)
    h, w = m.shape
    py, px = int((ys.max() - ys.min()) * pad), int((xs.max() - xs.min()) * pad)
    y0, y1 = max(0, ys.min() - py), min(h, ys.max() + py + 1)
    x0, x1 = max(0, xs.min() - px), min(w, xs.max() + px + 1)
    arr = np.asarray(img)[y0:y1, x0:x1].copy()
    cm = m[y0:y1, x0:x1]
    arr[~cm] = NEUTRAL
    return Image.fromarray(arr), cm


def prepare_source(image: Image.Image) -> GarmentView:
    mask = imaging.Apparel_mask(image)
    crop, cm = garment_crop(image, mask)
    return GarmentView(image=image, mask=mask, mask_source="border_baseline", crop=crop, crop_mask=cm)


def prepare_generated(image: Image.Image, category: str | None) -> GarmentView:
    mask, source = imaging.output_Apparel_mask(image, category)
    crop, cm = garment_crop(image, mask)
    return GarmentView(image=image, mask=mask, mask_source=source, crop=crop, crop_mask=cm)


# ---------------------------------------------------------------- local correspondence (alignment-free)
def patch_validity(crop_mask: np.ndarray, grid: tuple[int, int], min_share: float = 0.5) -> np.ndarray:
    """Which patches of an (h, w) grid lie mostly on the garment. Assumes the model saw the whole crop resized
    to the grid (DINOv2 processor: shortest-edge resize + centre crop; small aspect drift is tolerated)."""
    h, w = grid
    m = np.asarray(Image.fromarray(crop_mask.astype(np.uint8) * 255).resize((w, h), Image.BOX), dtype=float) / 255
    return (m >= min_share).reshape(-1)


def patch_correspondence(src: np.ndarray, src_valid: np.ndarray, gen: np.ndarray, gen_valid: np.ndarray) -> dict:
    """Compare garment patches without assuming geometric alignment (pose, fold and crop all differ).

    - gen_to_src: mean over generated garment patches of their best cosine match in the source garment. Low when the
      output contains structure the product does not have (added pocket, hallucinated print).
    - src_to_gen: the reverse; low when source details are missing from the output (lost logo, missing collar).
    - mnn_ratio: share of source patches whose best match is mutual: a stricter "same detail exists" signal.
    Patch vectors must be L2-normalised."""
    s, g = src[src_valid], gen[gen_valid]
    if len(s) == 0 or len(g) == 0:
        return {"gen_to_src": None, "src_to_gen": None, "mnn_ratio": None, "local": None}
    sim = g @ s.T  # (G, S)
    g_best, s_best = sim.argmax(1), sim.argmax(0)
    mutual = g_best[s_best] == np.arange(len(s))
    gen_to_src, src_to_gen = float(sim.max(1).mean()), float(sim.max(0).mean())
    return {
        "gen_to_src": gen_to_src,
        "src_to_gen": src_to_gen,
        "mnn_ratio": float(mutual.mean()),
        "local": min(gen_to_src, src_to_gen),  # both directions must hold for the garment to be the same
    }


# ---------------------------------------------------------------- texture (material progression step 2)
def lbp_histogram(image: Image.Image, mask: np.ndarray, side: int = 256) -> np.ndarray:
    """Rotation-invariant uniform LBP (8 neighbours, radius 1) histogram inside the mask, 10 bins, L1-normalised.
    Cheap stand-in for "is the weave/knit/grain still there" before trying DINO patches or a learned classifier."""
    g = image.convert("L")
    scale = side / max(g.size)
    g = g.resize((max(3, int(g.width * scale)), max(3, int(g.height * scale))))
    a = np.asarray(g, dtype=np.int16)
    m = np.asarray(Image.fromarray(mask.astype(np.uint8) * 255).resize(g.size, Image.NEAREST)) > 127
    c = a[1:-1, 1:-1]
    offsets = [(-1, -1), (-1, 0), (-1, 1), (0, 1), (1, 1), (1, 0), (1, -1), (0, -1)]
    bits = np.stack([(a[1 + dy : a.shape[0] - 1 + dy, 1 + dx : a.shape[1] - 1 + dx] >= c) for dy, dx in offsets])
    transitions = (bits != np.roll(bits, 1, axis=0)).sum(0)
    ones = bits.sum(0)
    codes = np.where(transitions <= 2, ones, 9)  # 0..8 uniform patterns, 9 = non-uniform
    valid = m[1:-1, 1:-1]
    hist = np.bincount(codes[valid].ravel(), minlength=10).astype(float)
    return hist / hist.sum() if hist.sum() else hist


def texture_similarity(src: GarmentView, gen: GarmentView) -> dict:
    a, b = lbp_histogram(src.image, src.mask), lbp_histogram(gen.image, gen.mask)
    if not a.sum() or not b.sum():
        return {"texture_lbp": None}
    chi2 = 0.5 * float((((a - b) ** 2) / np.clip(a + b, 1e-12, None)).sum())  # 0 = identical, 1 = disjoint
    return {"texture_lbp": 1.0 - chi2}


# ---------------------------------------------------------------- signal registry
@dataclass(frozen=True)
class Signal:
    name: str
    models: tuple[str, ...]  # app.vision registry keys it needs (empty = no ML model)
    fn: Callable[[GarmentView, GarmentView, dict], dict]
    description: str = ""


def _embedding(model_key: str, view: GarmentView, registry) -> np.ndarray:
    key = ("embed", model_key)
    if key not in view.cache:
        view.cache[key] = registry.get(model_key).embed_image([view.crop])[0]
    return view.cache[key]


def _features(model_key: str, view: GarmentView, registry):
    key = ("features", model_key)
    if key not in view.cache:
        view.cache[key] = registry.get(model_key).extract_features([view.crop])[0]
    return view.cache[key]


def embedding_signal(name: str, model_key: str) -> Signal:
    def fn(src, gen, ctx):
        reg = ctx["registry"]
        return {name: float(_embedding(model_key, src, reg) @ _embedding(model_key, gen, reg))}

    return Signal(name, (model_key,), fn, f"cosine of {model_key} garment-crop embeddings")


def dino_signal(model_key: str, prefix: str) -> Signal:
    def fn(src, gen, ctx):
        reg = ctx["registry"]
        fs, fg = _features(model_key, src, reg), _features(model_key, gen, reg)
        out = {f"{prefix}_global": float(fs.global_ @ fg.global_)}
        local = patch_correspondence(fs.patches, patch_validity(src.crop_mask, fs.grid),
                                     fg.patches, patch_validity(gen.crop_mask, fg.grid))
        out.update({f"{prefix}_{k}": v for k, v in local.items()})
        return out

    return Signal(prefix, (model_key,), fn, f"{model_key} global CLS + alignment-free patch correspondence")


def current_qa_signal() -> Signal:
    def fn(src, gen, ctx):
        from app.ai import qa

        prepared = ctx["source_qa"]  # (garment_json, ab_signature) prepared like the production pipeline
        report = qa.score(prepared[0], prepared[1], gen.image, preset_kind=ctx.get("preset_kind", "studio"),
                          category=ctx.get("category"))
        return {"qa_score": report["score"], "qa_colour": report["components"]["colour"],
                "qa_palette": report["components"]["palette"]}

    return Signal("current_qa", (), fn, "production colour/palette QA (colour-palette-v1)")


SIGNALS: dict[str, Signal] = {
    s.name: s
    for s in (
        current_qa_signal(),
        Signal("texture", (), lambda src, gen, ctx: texture_similarity(src, gen), "uniform LBP chi-square"),
        embedding_signal("openclip", "openclip-b32"),
        embedding_signal("siglip2", "siglip2-b16"),
        embedding_signal("fashion", "fashion-siglip"),
        dino_signal("dinov2-small", "dinov2"),
        dino_signal("dinov2-reg-small", "dinov2reg"),
    )
}

# Combined experiments (brief section 10): each is a logistic model over these components, fit on development.
COMBINATIONS: dict[str, tuple[str, ...]] = {  # Phase 2B step 12; each fit as a logistic model on development
    "qa+openclip": ("qa_colour", "qa_palette", "openclip"),
    "qa+dinov2+openclip": ("qa_colour", "qa_palette", "dinov2_global", "dinov2_local", "openclip"),
    "qa+siglip2": ("qa_colour", "qa_palette", "siglip2"),
    "qa+dinov2": ("qa_colour", "qa_palette", "dinov2_global", "dinov2_local"),
    "dinov2+siglip2": ("dinov2_global", "dinov2_local", "siglip2"),
    "qa+dinov2+siglip2": ("qa_colour", "qa_palette", "dinov2_global", "dinov2_local", "siglip2"),
    "qa+texture": ("qa_colour", "qa_palette", "texture_lbp"),
}


def run_signals(names: list[str], src: GarmentView, gen: GarmentView, ctx: dict) -> tuple[dict, dict, dict]:
    """(components, latency_ms per signal, errors per signal). A failing signal never stops the others."""
    components, latency, errors = {}, {}, {}
    for name in names:
        signal = SIGNALS[name]
        started = time.perf_counter()
        try:
            components.update(signal.fn(src, gen, ctx))
        except Exception as exc:  # failure isolation: record and continue
            errors[name] = f"{type(exc).__name__}: {exc}"
        latency[name] = round((time.perf_counter() - started) * 1000, 1)
    components["mask_coverage"] = float(gen.mask.mean())
    return components, latency, errors
