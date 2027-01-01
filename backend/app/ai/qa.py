"""Accuracy check: compares a generated image with the source Apparel.

Everything is measured ONLY inside the output's Apparel mask (rembg cloth segmentation, see
imaging.output_Apparel_mask), so a street or night scene behind the model does not count.

Score in [0, 1] from:
  colour  - lighting-tolerant Lab distance between the Apparel's dominant colour and the output Apparel.
            Scene light mostly changes lightness (L); a wrong colour changes hue/chroma (a, b), so L is
            down-weighted: d = sqrt((0.35*dL)^2 + da^2 + db^2). Neutral Apparels (black/white/grey) are judged
            mainly on staying neutral, with a tolerant lightness check so black is never accepted as white.
  palette - cosine similarity of 64-dim a*b* histograms (lightness-independent) of both Apparel regions
QA never discards an image: the pipeline maps low scores to "needs_review", never "failed".
Thresholds (QA_PASS_THRESHOLD, QA_REVIEW_THRESHOLD) should be calibrated against the art director's verdicts
on the golden set. Add print (DINOv2 crops), logo (OCR + feature match) and face checks as new components.

style_match (reported separately as report["style_match"]) compares the photography of the output with the STYLE
REFERENCE photo: colour grade (imaging.grade_stats), a*b* palette and L* histogram, all measured on the
BACKGROUND only (everything outside each image's garment mask), so the garment's own colour never counts towards
the grade and the grade never counts towards garment colour. It does not change the score while
QA_STYLE_WEIGHT is 0 (the default): collect real values first, then calibrate the weight.
"""

import hashlib
import logging
import math
import threading

import numpy as np
from PIL import Image, ImageFilter

from app.ai import imaging
from app.core.config import settings

log = logging.getLogger("qa")

WEIGHTS = {"colour": 0.6, "palette": 0.4}
L_WEIGHT = 0.35  # how much lightness differences count relative to a*/b*
# weighted delta E at which the colour component reaches 0; real scenes shift colour more than a studio
DELTA_E_ZERO_SCORE = {"studio": 25.0, "flatlay": 25.0, "lifestyle": 35.0}
DEFAULT_DELTA_E_ZERO = 25.0
NEUTRAL_REF_CHROMA = 8.0  # reference below this = black / white / grey Apparel
NEUTRAL_OUT_CHROMA = 12.0  # output below this still counts as neutral (full colour score)
NEUTRAL_L_TOLERANCE = 25.0  # neutral Apparels: lightness may shift this much freely ...
NEUTRAL_L_ZERO = 75.0  # ... and score 0 at this difference (black rendered as white)
MIN_SHARE = 0.10  # output colours smaller than this share of the Apparel region are ignored


def weighted_delta_e(lab1, lab2) -> float:
    dl, da, db = (float(x) - float(y) for x, y in zip(lab1, lab2, strict=True))
    return math.sqrt((L_WEIGHT * dl) ** 2 + da**2 + db**2)


def chroma(lab) -> float:
    return math.hypot(float(lab[1]), float(lab[2]))


def _colour_component(ref_lab, out_colours: list[dict], zero: float) -> tuple[float, float]:
    """Returns (colour_score, weighted delta E)."""
    main = [c for c in out_colours if c["share"] >= MIN_SHARE] or out_colours
    if chroma(ref_lab) < NEUTRAL_REF_CHROMA:
        dom = max(main, key=lambda c: c["share"])
        out_c = chroma(dom["lab"])
        chroma_score = (
            1.0
            if out_c < NEUTRAL_OUT_CHROMA
            else max(0.0, 1 - (out_c - NEUTRAL_OUT_CHROMA) / (zero - NEUTRAL_OUT_CHROMA))
        )
        dl = abs(float(ref_lab[0]) - float(dom["lab"][0]))
        l_score = (
            1.0
            if dl <= NEUTRAL_L_TOLERANCE
            else max(0.0, 1 - (dl - NEUTRAL_L_TOLERANCE) / (NEUTRAL_L_ZERO - NEUTRAL_L_TOLERANCE))
        )
        return min(chroma_score, l_score), weighted_delta_e(ref_lab, dom["lab"])
    de = min(weighted_delta_e(ref_lab, c["lab"]) for c in main)
    return max(0.0, 1 - de / zero), de


# ---------------------------------------------------------------- style match (reported, not scored yet)
# Difference at which each grade component reaches 0 (Lab units; vignette: ratio). Uncalibrated starting points.
STYLE_ZERO = {"black_point": 25.0, "white_point": 25.0, "contrast": 30.0, "mean_saturation": 20.0, "warmth": 20.0,
              "vignette_ratio": 1.0}  # fmt: skip
STYLE_WEIGHTS = {"grade": 0.5, "palette": 0.25, "luma": 0.25}

_ref_cache: dict[tuple[str, str], dict] = {}
_ref_lock = threading.Lock()


def _reference_profile(reference_png: bytes, category: str | None) -> dict:
    """Background grade, palette and luma histogram of a style reference, cached per process: there are only a few
    library photos, and segmenting one costs as much as segmenting an output."""
    key = (hashlib.sha256(reference_png).hexdigest(), category or "other")
    with _ref_lock:
        if key in _ref_cache:
            return _ref_cache[key]
    ref = imaging.load(reference_png)
    mask, source = imaging.output_Apparel_mask(ref, category)
    bg = ~mask
    profile = {
        "grade": imaging.grade_stats(ref, bg),
        "ab": imaging.ab_signature(ref, bg),
        "luma": imaging.luma_histogram(ref, bg),
        "mask_source": source,
    }
    with _ref_lock:
        _ref_cache[key] = profile
    return profile


def _closeness(diff: float | None, zero: float) -> float | None:
    return None if diff is None else max(0.0, 1.0 - abs(diff) / zero)


def style_match(
    output: Image.Image, reference_png: bytes, garment_mask: np.ndarray, category: str | None = None
) -> dict:
    """How closely the output's photography matches the style reference, in [0, 1], measured on the background
    (~garment_mask for the output, the reference's own garment mask inverted for the reference)."""
    ref = _reference_profile(reference_png, category)
    bg = ~garment_mask
    out_grade = imaging.grade_stats(output, bg)
    rg = ref["grade"]
    vig = (
        None
        if out_grade["vignette_ratio"] is None or rg["vignette_ratio"] is None
        else out_grade["vignette_ratio"] - rg["vignette_ratio"]
    )
    grade = {
        "black_point": _closeness(out_grade["black_point"] - rg["black_point"], STYLE_ZERO["black_point"]),
        "white_point": _closeness(out_grade["white_point"] - rg["white_point"], STYLE_ZERO["white_point"]),
        "contrast": _closeness(out_grade["contrast"] - rg["contrast"], STYLE_ZERO["contrast"]),
        "saturation": _closeness(out_grade["mean_saturation"] - rg["mean_saturation"], STYLE_ZERO["mean_saturation"]),
        "warmth": _closeness(
            math.hypot(out_grade["warmth_a"] - rg["warmth_a"], out_grade["warmth_b"] - rg["warmth_b"]),
            STYLE_ZERO["warmth"],
        ),
        "vignette": _closeness(vig, STYLE_ZERO["vignette_ratio"]),
    }
    known = [v for v in grade.values() if v is not None]
    grade_score = sum(known) / len(known)
    palette = imaging.cosine(imaging.ab_signature(output, bg), ref["ab"])
    out_luma = imaging.luma_histogram(output, bg)
    luma = float(sum(min(a, b) for a, b in zip(out_luma, ref["luma"], strict=True)))  # histogram intersection
    total = STYLE_WEIGHTS["grade"] * grade_score + STYLE_WEIGHTS["palette"] * palette + STYLE_WEIGHTS["luma"] * luma
    return {
        "style_score": round(total, 4),
        "components": {
            "grade": round(grade_score, 4),
            "palette": round(palette, 4),
            "luma": round(luma, 4),
            **{f"grade_{k}": (round(v, 4) if v is not None else None) for k, v in grade.items()},
        },
        "output_grade": out_grade,
        "reference_grade": rg,
        "reference_mask_source": ref["mask_source"],
    }


def garment_sharpness(img: Image.Image, mask: np.ndarray) -> float | None:
    """Variance of the Laplacian inside the garment, away from its outline (an outline is sharp whatever the cloth is).
    Comparable only between images of the same size, garment and framing."""
    inner = Image.fromarray(mask.astype(np.uint8) * 255).filter(ImageFilter.MinFilter(5))
    inside = np.asarray(inner.resize(img.size, Image.NEAREST))[1:-1, 1:-1] > 127
    if inside.sum() < 1000:
        return None
    gray = np.asarray(img.convert("L"), dtype=np.float32)
    lap = gray[1:-1, 1:-1] * -4 + gray[:-2, 1:-1] + gray[2:, 1:-1] + gray[1:-1, :-2] + gray[1:-1, 2:]
    return round(float(lap[inside].var()), 2)


def score(
    Apparel_json: dict,
    Apparel_signature: list[float] | None,
    output: Image.Image,
    preset_kind: str = "studio",
    category: str | None = None,
    style_reference_png: bytes | None = None,
) -> dict:
    """Apparel_signature must be imaging.ab_signature() of the product photo (not the RGB Apparels.signature).
    style_reference_png: the STYLE REFERENCE sent with the request; adds report["style_match"]. It changes "score"
    only when settings.qa_style_weight > 0 ("garment_score" always holds the garment-only score)."""
    mask, mask_source = imaging.output_Apparel_mask(output, category)
    out_colours = imaging.dominant_colours(output, k=4, mask=mask)
    out_sig = imaging.ab_signature(output, mask)

    ref = (Apparel_json.get("colours") or [None])[0]
    zero = DELTA_E_ZERO_SCORE.get(preset_kind, DEFAULT_DELTA_E_ZERO)
    if ref and out_colours:
        colour_score, de = _colour_component(ref["lab"], out_colours, zero)
    else:
        de, colour_score = None, 0.5

    palette_score = imaging.cosine(Apparel_signature, out_sig) if Apparel_signature is not None else 0.5

    garment_total = WEIGHTS["colour"] * colour_score + WEIGHTS["palette"] * palette_score
    total = garment_total
    style = None
    if style_reference_png is not None:
        try:  # a measuring problem never fails QA
            style = style_match(output, style_reference_png, mask, category)
        except Exception:
            log.exception("style match failed")
        w = settings.qa_style_weight
        if style is not None and w > 0:
            total = (1 - w) * garment_total + w * style["style_score"]
    return {
        "score": round(total, 4),
        "garment_score": round(garment_total, 4),
        "style_match": style,
        "components": {"colour": round(colour_score, 4), "palette": round(palette_score, 4)},
        "delta_e": round(de, 2) if de is not None else None,
        "output_colours": [c["hex"] for c in out_colours],
        "signature": out_sig,
        "mask_source": mask_source,
        "mask_coverage": round(float(mask.mean()), 4),
        # not scored: compared between two versions of one image (app.learning.outcomes)
        "sharpness": garment_sharpness(output, mask),
        "lightness_gap": (
            round(float(max(out_colours, key=lambda c: c["share"])["lab"][0]) - float(ref["lab"][0]), 2)
            if ref and out_colours
            else None
        ),
    }
