"""Garment Structural Intelligence V2: construction attributes of the uploaded garment.

Stored in Apparel_json["structure"] by the garment analysis (app.workers.pipeline.analyse_Apparel). Every attribute is
{value, confidence, visibility, source}; value None means "not established", which is what every consumer must act
on (preflight asks the customer, the prompt leaves it out, QA answers UNKNOWN). Precedence of sources:

    customer (confirm endpoint)  >  inspector (optional vision model)  >  geometry (this module, deterministic)

Geometry only establishes sleeve length and overall proportions, from the garment's silhouette. The category the
customer picked is NOT used to infer construction: jackets are routinely uploaded as "top" (the form's default).
"""

import threading
from dataclasses import dataclass

import numpy as np
from PIL import Image

from app.ai import imaging

STRUCTURE_VERSION = "gsi-2.0"
KEY = "structure"

SLEEVE_LENGTHS = ("sleeveless", "cap", "short", "elbow", "three_quarter", "full")
LEG_LENGTHS = ("short", "knee", "midi", "full")
CHOICES: dict[str, tuple[str, ...]] = {
    "garment_type": ("t_shirt", "shirt", "sweatshirt", "hoodie", "knitwear", "jacket", "coat", "vest", "trousers",
                     "shorts", "skirt", "dress", "other"),
    "sleeve_length": SLEEVE_LENGTHS,
    "leg_length": LEG_LENGTHS,
    "sleeve_shape": ("set_in", "raglan", "drop_shoulder", "puff", "other"),
    "cuff": ("none", "plain_hem", "ribbed", "buttoned", "elastic", "zipped"),
    "collar": ("none", "shirt", "stand", "lapel", "baseball", "polo", "other"),
    "neckline": ("crew", "v_neck", "scoop", "turtleneck", "open_front", "other"),
    "hood": ("yes", "no"),
    "hem": ("straight", "curved", "ribbed", "drawstring", "other"),
    "front_opening": ("none", "zipper", "buttons", "snaps", "toggles", "open"),
    "drawstrings": ("yes", "no"),
    "surface": ("smooth", "ribbed", "quilted", "brushed", "denim", "knit", "leather", "other"),
    "internal_label": ("yes", "no"),
}  # fmt: skip
# Free text or lists: only the inspector or the customer can establish these
OPEN_ATTRIBUTES = ("pockets", "external_branding", "pattern", "contrast_parts")
ATTRIBUTES = (*CHOICES, *OPEN_ATTRIBUTES)
MIN_CONFIDENCE = 0.6  # below this an attribute is treated as not established

PRODUCT_MODEL = "isnet-general-use"  # baked into the worker image next to the clothing model


def attribute(value=None, confidence: float = 0.0, visibility: str = "not_assessed", source: str = "none") -> dict:
    """visibility: visible | partial | not_visible | not_assessed (nothing has looked at it yet)."""
    return {"value": value, "confidence": round(float(confidence), 2), "visibility": visibility, "source": source}


# ---------------------------------------------------------------- product silhouette
_lock = threading.Lock()


def warm_up() -> None:
    """Load the garment model before the first upload needs it (worker start, app.workers.tasks)."""
    from app.ai.tools.processing import session

    try:
        with _lock:
            session(PRODUCT_MODEL)
    except Exception:  # product_mask reports it and falls back
        imaging.log.exception("could not preload the garment model")


def product_mask(img: Image.Image) -> np.ndarray:
    """The garment's silhouette in a product photo (bool, at the image's size). The border-colour baseline
    (imaging.Apparel_mask) reads wood, marble and concrete as garment, so this uses the general matting model."""
    try:
        from app.ai.tools.processing import session  # the background tool's session: one copy of the model in memory

        with _lock:
            model = session(PRODUCT_MODEL)
        with imaging._segment_slots:
            mask = np.asarray(model.predict(img.convert("RGB"))[0]) > 127
        if mask.mean() >= 0.02:
            return mask
    except Exception:
        imaging.log.exception("product segmentation failed; using the baseline mask")
    small = Image.fromarray((imaging.Apparel_mask(img) * 255).astype(np.uint8))
    return np.asarray(small.resize(img.size, Image.Resampling.NEAREST)) > 127


# ---------------------------------------------------------------- geometry
@dataclass(frozen=True)
class SleeveReading:
    value: str | None
    confidence: float
    reach: float | None  # how far down the body (0 shoulder line .. 1 hem) the sleeves stay outside the torso
    note: str


ROWS = 200


def _profile(mask: np.ndarray):
    """Per row of the silhouette (resampled to ROWS): total half-width, and width of the run at the centre axis."""
    import cv2

    n, labels, stats, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8), 8)
    if n < 2:
        return None
    main = 1 + int(stats[1:, cv2.CC_STAT_AREA].argmax())
    m = labels == main
    ys, xs = np.nonzero(m)
    m = m[ys.min() : ys.max() + 1, xs.min() : xs.max() + 1]
    share = float(stats[main, cv2.CC_STAT_AREA] / max(1, mask.sum()))
    small = cv2.resize(m.astype(np.uint8), (max(8, round(m.shape[1] * ROWS / m.shape[0])), ROWS), interpolation=0) > 0
    cols = np.nonzero(small[ROWS // 3 : 2 * ROWS // 3].sum(axis=0))[0]
    axis = int(np.average(cols, weights=small[ROWS // 3 : 2 * ROWS // 3].sum(axis=0)[cols]))
    left, right, run = np.zeros(ROWS), np.zeros(ROWS), np.zeros(ROWS)
    for y, row in enumerate(small):
        on = np.nonzero(row)[0]
        if not len(on):
            continue
        left[y], right[y] = max(0, axis - on[0]), max(0, on[-1] - axis)
        if row[axis]:
            off_l, off_r = np.nonzero(~row[:axis])[0], np.nonzero(~row[axis:])[0]
            a = off_l[-1] + 1 if len(off_l) else 0
            b = axis + off_r[0] if len(off_r) else len(row)
            run[y] = b - a
    touches = (xs.min() == 0) + (xs.max() == mask.shape[1] - 1)
    return left, right, run, share, touches


def read_sleeves(mask: np.ndarray) -> SleeveReading:
    """Sleeve length class from the silhouette of a garment laid flat or hanging.

    The width profile is followed down from the shoulder line. Short sleeves end part-way: the silhouette falls back
    to the torso's width near the armpit. Full sleeves hang (or fold) beside the torso almost to the hem. A
    silhouette that never narrows is only called full when a gap between sleeve and torso is visible; otherwise it
    could be a loose sleeveless garment, and the answer is None."""
    prof = _profile(mask)
    if prof is None:
        return SleeveReading(None, 0.0, None, "no garment found")
    left, right, run, share, touches = prof
    if share < 0.85:
        return SleeveReading(None, 0.0, None, "more than one object in the photo")
    half = (left + right) / 2
    peak = float(np.percentile(half, 98))
    top = int(np.argmax(half >= 0.55 * peak))  # below collar, hood and hanger
    span = ROWS - top
    if span < ROWS * 0.4 or peak <= 0:
        return SleeveReading(None, 0.0, None, "no shoulder line")
    y = np.arange(ROWS)
    frac = (y - top) / span
    body = frac >= 0.3
    ends = []
    for side in (left, right):
        s_peak = float(np.percentile(side[top:], 98))
        torso = float(np.percentile(side[body], 3))
        if torso > 0.86 * s_peak:  # never narrows
            ends.append(None)
            continue
        at_peak = int(np.argmax(side >= 0.97 * s_peak))
        after = np.nonzero((y > at_peak) & (side <= torso + 0.25 * (s_peak - torso)))[0]
        ends.append(float(frac[after[0]]) if len(after) else 1.0)
    low = (frac > 0.55) & (frac < 0.97) & (run > 0)
    gap = float(np.mean(run[low] < 0.86 * 2 * half[low])) if low.any() else 0.0
    if gap > 0.2 and all(e is None or e >= 0.62 for e in ends):
        return SleeveReading("full", 0.95, 1.0, "sleeves hang beside the torso")
    known = [e for e in ends if e is not None]
    if not known:
        return SleeveReading(None, 0.3, None, "the silhouette never narrows: sleeves cannot be told from the body")
    reach = float(np.mean(known))
    spread = max(known) - min(known)
    conf = 0.85 - (0.3 if len(known) < 2 else 0.0) - (0.3 if spread > 0.25 else 0.0) - 0.1 * touches
    if reach >= 0.68:
        return SleeveReading("full", conf, reach, "sleeves reach the hem region")
    if reach <= 0.5:
        return SleeveReading("short", conf, reach, "sleeves end near the armpit")
    return SleeveReading(None, 0.4, reach, "between short and full")


def analyse(img: Image.Image, category: str | None) -> tuple[dict, np.ndarray]:
    """The structure record of a product photo, and the garment mask it was measured on."""
    mask = product_mask(img)
    attrs = {name: attribute() for name in ATTRIBUTES}
    region = imaging.CATEGORY_REGION.get((category or "other").lower(), "upper")
    out = {"version": STRUCTURE_VERSION, "attributes": attrs}
    if region != "lower":
        s = read_sleeves(mask)
        vis = "visible" if s.confidence >= MIN_CONFIDENCE else "partial"
        attrs["sleeve_length"] = attribute(s.value, s.confidence, vis, "geometry")
        out["measurements"] = {"sleeve_reach": None if s.reach is None else round(s.reach, 3), "note": s.note}
        from app.quality import checks  # checks reads this module

        if checks.product_neck_patches(img, mask):  # a miss proves nothing, so "no" is never recorded
            attrs["internal_label"] = attribute("yes", 0.7, "visible", "geometry")
    elif (category or "").lower() in ("trousers", "jeans"):
        ys, xs = np.nonzero(mask)
        tall = (ys.max() - ys.min() + 1) / (xs.max() - xs.min() + 1) if len(xs) else 0
        full = tall >= 1.5  # squarer than that may be shorts, folded trousers, or not trousers at all
        attrs["leg_length"] = attribute("full" if full else None, 0.7 if full else 0.3,
                                        "visible" if full else "partial", "geometry")  # fmt: skip
    out["colours"] = imaging.dominant_colours(img, k=4, mask=_small(mask, img))
    return out, mask


def _small(mask: np.ndarray, img: Image.Image) -> np.ndarray:
    size = (256, max(1, int(256 * img.height / img.width)))
    return np.asarray(Image.fromarray((mask * 255).astype(np.uint8)).resize(size, Image.Resampling.BOX)) > 200


# ---------------------------------------------------------------- reading
def merge(structure: dict, found: dict, source: str) -> dict:
    """structure with the attributes in `found` ({name: attribute dict}) laid over it, when they are established."""
    attrs = dict(structure.get("attributes") or {})
    for name, a in found.items():
        if name in ATTRIBUTES and a.get("value") is not None and a.get("confidence", 0) >= MIN_CONFIDENCE:
            attrs[name] = {**a, "source": source}
    return {**structure, "attributes": attrs}


def value(garment_meta: dict | None, name: str):
    """The established value of an attribute, or None. A customer's confirmation always wins."""
    meta = garment_meta or {}
    confirmed = (meta.get("confirmed") or {}).get(name)
    if confirmed is not None:
        return confirmed
    a = ((meta.get(KEY) or {}).get("attributes") or {}).get(name) or {}
    return a.get("value") if a.get("confidence", 0) >= MIN_CONFIDENCE else None
