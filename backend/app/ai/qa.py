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
"""

import math
import time

from PIL import Image

from app.ai import imaging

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


def score(
    Apparel_json: dict,
    Apparel_signature: list[float] | None,
    output: Image.Image,
    preset_kind: str = "studio",
    category: str | None = None,
    timings: dict | None = None,
) -> dict:
    """Apparel_signature must be imaging.ab_signature() of the product photo (not the RGB Apparels.signature)."""
    qa_started = time.perf_counter()
    segmentation_started = time.perf_counter()
    mask, mask_source = imaging.output_Apparel_mask(output, category)
    segmentation_ms = int((time.perf_counter() - segmentation_started) * 1000)
    out_colours = imaging.dominant_colours(output, k=4, mask=mask)
    out_sig = imaging.ab_signature(output, mask)

    ref = (Apparel_json.get("colours") or [None])[0]
    zero = DELTA_E_ZERO_SCORE.get(preset_kind, DEFAULT_DELTA_E_ZERO)
    if ref and out_colours:
        colour_score, de = _colour_component(ref["lab"], out_colours, zero)
    else:
        de, colour_score = None, 0.5

    palette_score = imaging.cosine(Apparel_signature, out_sig) if Apparel_signature is not None else 0.5

    total = WEIGHTS["colour"] * colour_score + WEIGHTS["palette"] * palette_score
    if timings is not None:
        timings["segmentation_ms"] = timings.get("segmentation_ms", 0) + segmentation_ms
        timings["qa_ms"] = timings.get("qa_ms", 0) + int((time.perf_counter() - qa_started) * 1000)
    return {
        "score": round(total, 4),
        "components": {"colour": round(colour_score, 4), "palette": round(palette_score, 4)},
        "delta_e": round(de, 2) if de is not None else None,
        "output_colours": [c["hex"] for c in out_colours],
        "signature": out_sig,
        "mask_source": mask_source,
        "mask_coverage": round(float(mask.mean()), 4),
    }
