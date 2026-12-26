"""Where a garment has to be on a library photograph: the target coverage mask, built from the UPLOADED garment.

The clothing the reference person happens to wear says nothing about the new garment's extent. Copying its outline as
the edit mask is what turned a full-sleeve jacket into a short-sleeve one (2026-12-26): no pixel past the T-shirt's
sleeve could change, whatever the provider drew. Here the region is the old garment (it must be replaced) plus the
limbs the new garment covers, followed along the person's own arms and legs down to the new cuff and hem.

Body geometry is prepared once per library photo and committed (app/library/regions):
    regions.json     hand-placed joints, head / neck / hand outlines and foreground objects, normalised to 0..1
    <entry>.png      label map at master size: bit 1 upper clothing, 2 lower clothing, 4 person
app.scripts.build_reference_regions writes the PNGs, so no segmentation of a library photo runs per request.
Precedence in the result: head, hands and foreground objects > garment coverage; an approved P1 bundle's protected
and occluder masks (masks.load_bundle) are applied on top. With settings.locked_face_variation the head is editable
instead of protected, so the face itself may be redrawn; everything else is unchanged.
"""

import hashlib
import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image

from app.ai import imaging, style_library
from app.locked.masks import MaskBundle

REGIONS_DIR = Path(__file__).resolve().parent.parent / "library" / "regions"
REGIONS_VERSION = "regions-3"  # bump when joints, labels or the coverage rule change meaning
UPPER, LOWER, PERSON = 1, 2, 4

# Where each length class ends along the limb: 0 = shoulder / hip, 0.5 = elbow / knee, 1 = wrist / ankle
SLEEVE_END = {"sleeveless": 0.0, "cap": 0.15, "short": 0.42, "elbow": 0.55, "three_quarter": 0.8, "full": 1.0}
LEG_END = {"short": 0.3, "knee": 0.52, "midi": 0.78, "full": 1.0}
END_MARGIN = 0.04  # cuffs and hems need a little room past the nominal end
# Room for loose cloth. This is an upper bound, not an outline: composite.garment_take returns whatever the garment does
# not use to the photograph, so too wide costs little, while too tight slices the garment. 1.55 / 0.014 cut a real
# jacket under the arm, at the waist and inside the sleeve (39% of its outline, 2026-12-26); 2.2 / 0.04 still cut some.
LIMB_EASE = 2.8  # sleeve radius / limb radius
BARE_ARM_GAP = 0.12  # along the limb: room for the hem of a short sleeve
BARE_ARM_EASE = 1.5  # width of the bare arm that is kept, limb radii
HEM_EASE = 0.8  # radius of the hip area below an upper garment
BODY_EASE = 0.06  # growth of the torso outline for a bulkier garment, share of the long side
UPPER_HEM = {"coat": 0.55}  # how far below the hip an upper garment may reach, along hip-knee-ankle
UPPER_HEM_DEFAULT = 0.04
# A limb the old clothing covers and the new garment leaves bare has to be invented. A sliver next to visible skin
# is ordinary inpainting; more than this share of the limb is not a safe edit.
MAX_INVENTED_LIMB = 0.3


class RegionError(ValueError):
    """The pair cannot be masked safely; .reason is a preflight.REASONS key."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class Limb:
    name: str
    points: np.ndarray  # 3 x 2, master pixels: shoulder-elbow-wrist or hip-knee-ankle
    radii: np.ndarray  # 3, master pixels
    visible_to: float  # the limb is in view from its root to here; 0 = hidden
    covered_to: float  # how far the reference person's own clothing covers it

    def at(self, t):
        return _interp(self.points, t)

    def radius(self, t):
        return np.interp(t, (0, 0.5, 1), self.radii)


@dataclass(frozen=True)
class Body:
    entry_id: str
    size: tuple[int, int]
    upper: np.ndarray
    lower: np.ndarray
    person: np.ndarray
    head: np.ndarray
    neck: np.ndarray
    hands: np.ndarray
    occluder: np.ndarray
    upper_occluder: np.ndarray  # in front of an upper garment only (a raised knee)
    arms: tuple[Limb, ...]
    legs: tuple[Limb, ...]
    reviewed_by: str | None  # who signed the annotation off; None = nobody has


@dataclass(frozen=True)
class Target:
    bundle: MaskBundle
    slot: str
    sleeve_end: float | None  # None: not an upper / one-piece garment
    leg_end: float | None
    arm_region: np.ndarray  # the part that exists only for sleeves: what a sleeve repair may touch


def _interp(points: np.ndarray, t):
    t = np.asarray(t, dtype=float)
    return np.stack([np.interp(t, (0, 0.5, 1), points[:, i]) for i in (0, 1)], axis=-1)


@lru_cache(maxsize=1)
def annotations() -> dict:
    return json.loads((REGIONS_DIR / "regions.json").read_text(encoding="utf-8"))["entries"]


def _polygons(shapes, size) -> np.ndarray:
    """Union of polygons [[x, y], ...] and strokes {"line": [...], "width": w}, all normalised."""
    import cv2

    w, h = size
    out = np.zeros((h, w), dtype=np.uint8)
    for s in shapes or []:
        if isinstance(s, dict):
            pts = np.round(np.array(s["line"]) * (w, h)).astype(np.int32)
            cv2.polylines(out, [pts], False, 1, max(1, round(s["width"] * w)))
        else:
            cv2.fillPoly(out, [np.round(np.array(s) * (w, h)).astype(np.int32)], 1)
    return out > 0


def _covered_to(points, visible_to: float, cloth: np.ndarray) -> float:
    """How far along the limb the clothing runs without a break (0 when the limb is not in view)."""
    ts = np.linspace(0, max(visible_to, 0), 101)
    h, w = cloth.shape
    last = 0.0
    misses = 0
    for t, (x, y) in zip(ts, _interp(points, ts), strict=True):
        xi, yi = int(round(x)), int(round(y))
        if 0 <= xi < w and 0 <= yi < h and cloth[yi, xi]:
            last, misses = float(t), 0
        elif t > 0.25:  # joints are placed inside the body, the root may sit on the neckline
            misses += 1
            if misses > 5:
                break
    return last


@lru_cache(maxsize=16)
def load_body(entry_id: str) -> Body | None:
    """The prepared body geometry of a library photo, or None when it was never prepared (or for another file)."""
    a = annotations().get(entry_id)
    path = REGIONS_DIR / f"{entry_id}.png"
    if a is None or not path.is_file():
        return None
    if a.get("source_sha256") != source_sha256(entry_id):
        return None  # the photograph was replaced since it was annotated
    with Image.open(path) as im:
        labels = np.asarray(im.convert("L"))
    h, w = labels.shape
    if not _is_master_size((w, h), entry_id):
        return None
    upper, lower = (labels & UPPER) > 0, (labels & LOWER) > 0

    def limbs(kind, cloth):
        out = []
        for name, limb in (a.get(kind) or {}).items():
            pts = np.array(limb["points"], dtype=float) * (w, h)
            vis = float(limb["visible_to"])
            radii = np.array(limb["radii"], dtype=float) * w
            # dark trousers defeat the clothing model: a hand-noted extent wins over the measured one
            noted = limb.get("covered_to")
            out.append(Limb(name, pts, radii, vis, _covered_to(pts, vis, cloth) if noted is None else noted))
        return tuple(out)

    size = (w, h)
    return Body(
        entry_id, size, upper, lower, (labels & PERSON) > 0,
        head=_polygons(a.get("head"), size) & ~upper,
        neck=_polygons(a.get("neck"), size) & ~upper,
        hands=_polygons(a.get("hands"), size),
        occluder=_polygons(a.get("occluders"), size),
        upper_occluder=_polygons(a.get("upper_occluders"), size),
        arms=limbs("arms", upper), legs=limbs("legs", lower | upper),
        reviewed_by=a.get("reviewed_by"),
    )  # fmt: skip


def _is_master_size(size: tuple[int, int], entry_id: str) -> bool:
    """Whether `size` is the size of style_library.library_png(entry_id), read from the photo's header: encoding that
    PNG takes seconds per photo, and the compatibility check looks at every photo."""
    with Image.open(style_library.IMAGES_DIR / style_library.get_entry(entry_id)["file"]) as im:
        w, h = im.size
        if im.getexif().get(0x0112, 1) >= 5:  # stored sideways
            w, h = h, w
    scale = min(1.0, imaging.MAX_SIDE / max(w, h))
    return abs(size[0] - w * scale) <= 1 and abs(size[1] - h * scale) <= 1


def source_sha256(entry_id: str) -> str:
    entry = style_library.get_entry(entry_id)
    return hashlib.sha256((style_library.IMAGES_DIR / entry["file"]).read_bytes()).hexdigest()


def sweep(size, limb: Limb, start: float, end: float, ease: float = LIMB_EASE) -> np.ndarray:
    """The limb's sleeve: discs along it from start to end, `ease` times the limb's own radius."""
    import cv2

    w, h = size
    out = np.zeros((h, w), dtype=np.uint8)
    for t in np.linspace(start, end, 160):
        x, y = limb.at(t)
        cv2.circle(out, (round(float(x)), round(float(y))), max(1, round(float(limb.radius(t)) * ease)), 1, -1)
    return out > 0


def _hull(mask: np.ndarray) -> np.ndarray:
    import cv2

    pts = cv2.findNonZero(mask.astype(np.uint8))
    out = np.zeros(mask.shape, dtype=np.uint8)
    if pts is not None:
        cv2.fillConvexPoly(out, cv2.convexHull(pts), 1)
    return out > 0


def _grow(mask: np.ndarray, px: int) -> np.ndarray:
    import cv2

    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * px + 1, 2 * px + 1))
    return cv2.dilate(mask.astype(np.uint8), k) > 0


def check_limbs(body: Body, slot: str, sleeve: str | None, leg: str | None) -> None:
    """Raise RegionError when the garment's coverage is unknown or would need unseen skin to be invented."""
    if slot in ("upper", "outer", "full"):
        if sleeve is None:
            raise RegionError("sleeve_length_unknown")
        for limb in body.arms:
            if limb.visible_to > 0 and limb.covered_to - SLEEVE_END[sleeve] > MAX_INVENTED_LIMB:
                raise RegionError("would_invent_arm")
    if slot in ("lower", "full"):
        if leg is None:
            raise RegionError("leg_length_unknown")
        for limb in body.legs:
            if limb.visible_to > 0 and min(limb.covered_to, limb.visible_to) - LEG_END[leg] > MAX_INVENTED_LIMB:
                raise RegionError("would_invent_leg")


def target(
    body: Body, slot: str, *, sleeve: str | None, leg: str | None, category: str | None, neck_editable: bool = True,
    approved: MaskBundle | None = None, face_editable: bool = False,
) -> Target:  # fmt: skip
    check_limbs(body, slot, sleeve, leg)
    long_side = max(body.size)
    grow = round(BODY_EASE * long_side)
    region = np.zeros_like(body.upper)
    arm_region = np.zeros_like(region)
    sleeve_end = leg_end = None
    if slot in ("upper", "outer", "full"):
        region |= _grow(body.upper, grow)
        sleeve_end = SLEEVE_END[sleeve]
        for limb in body.arms:
            if limb.visible_to > 0 and sleeve_end > 0:
                arm_region |= sweep(body.size, limb, 0.12, min(sleeve_end + END_MARGIN, 1.0))
        region |= arm_region
        for limb in body.arms:  # the room for loose cloth must not lengthen a shorter sleeve: the bare arm stays
            stop = sleeve_end + END_MARGIN + BARE_ARM_GAP
            if limb.visible_to > stop:
                bare = sweep(body.size, limb, stop, 1.0, BARE_ARM_EASE) & ~_grow(body.upper, round(0.014 * long_side))
                region &= ~bare
                arm_region &= ~bare
        if slot != "full" and body.legs:
            reach = UPPER_HEM.get(category or "", UPPER_HEM_DEFAULT)
            region |= _hull(np.logical_or.reduce([sweep(body.size, x, 0.0, reach, HEM_EASE) for x in body.legs]))
    if slot in ("lower", "full"):
        region |= _grow(body.lower, grow // 2)
        leg_end = LEG_END[leg]
        limbs = [sweep(body.size, x, 0.0, min(leg_end + END_MARGIN, 1.0), 1.35) for x in body.legs if x.visible_to > 0]
        if limbs:
            legs = np.logical_or.reduce(limbs)
            skirted = slot == "full" or category == "skirt"
            region |= _hull(legs) if skirted else legs
        if slot == "lower":
            region &= ~body.upper  # the top stays as photographed
    # face_editable (settings.locked_face_variation): the head joins the edit so the provider can give the model a
    # slightly different face. It is still kept out of the garment's own coverage and added back below, after
    # _connected: the head need not touch the garment region to be editable.
    protected = (np.zeros_like(region) if face_editable else body.head) | body.hands
    protected |= np.zeros_like(region) if neck_editable else body.neck
    occluder = body.occluder | body.upper_occluder if slot in ("upper", "outer") else body.occluder
    if approved is not None:
        protected = protected | approved.protected
        occluder = occluder | approved.occluder
    region &= ~(protected | occluder)
    region = _connected(region, body.lower if slot == "lower" else body.upper)
    if face_editable:
        region |= body.head & ~(protected | occluder)
    if not region.any():
        raise RegionError("no_editable_region")
    bundle = MaskBundle(region, protected, occluder, source="target")
    return Target(bundle, slot, sleeve_end, leg_end, arm_region & region & ~body.upper)


def _connected(region: np.ndarray, core: np.ndarray) -> np.ndarray:
    """Only parts of the region that touch the garment being replaced."""
    import cv2

    _, labels = cv2.connectedComponents(region.astype(np.uint8), connectivity=4)
    keep = np.unique(labels[region & core])
    return np.isin(labels, keep[keep > 0])
