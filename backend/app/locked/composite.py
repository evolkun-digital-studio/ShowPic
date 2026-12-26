"""Deterministic compositor: the canonical, lossless composite on the master's own pixel grid.

With an approved mask bundle, every pixel outside the effective editable area (protected > occluder > editable)
is copied from the master, so it is byte-equal by construction; the report proves it by comparing again. Without
a bundle nothing can be protected: the composite is the provider image mapped back onto the master grid, and the
report says preservation is unproven (protected_checked = False).

With a target coverage region (regions.py) the region is an upper bound, not an outline: it is wider than any sleeve
that will be drawn in it. `garment_take` narrows it to the garment the provider actually drew plus the clothing that
had to go, so scenery and skin next to the garment stay the photograph's own pixels. The seam is a short ramp that
lies entirely inside that area; against a hand, a face or a foreground object there is no ramp, because fading there
would mix the old clothing back in.
"""

import hashlib
import io
from dataclasses import dataclass, field

import numpy as np
from PIL import Image

from app.locked.masks import MaskBundle


@dataclass(frozen=True)
class CompositeResult:
    png: bytes  # canonical composite, lossless PNG, sRGB 8-bit, master dimensions
    size: tuple[int, int]
    master_sha256: str
    composite_sha256: str
    protected_checked: bool  # False when no approved mask bundle existed
    protected_changed: int | None  # locked pixels that differ from the master (0 when checked and correct)
    changed_pixels: int  # pixels that differ from the master anywhere
    changed_bounds: tuple[int, int, int, int] | None  # left, top, right, bottom of all changed pixels
    metrics: dict = field(default_factory=dict)  # what the garment checks measured on this composite


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _png(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format="PNG")  # lossless; no metadata copied
    return buf.getvalue()


def protected_diff(master: Image.Image, composite: Image.Image, bundle: MaskBundle) -> int:
    """Locked pixels whose RGB value differs between master and composite."""
    a = np.asarray(master.convert("RGB"))
    b = np.asarray(composite.convert("RGB"))
    if a.shape != b.shape:
        return int(bundle.locked().sum())  # a different canvas changes everything
    differs = (a != b).any(axis=2)
    return int((differs & bundle.locked()).sum())


FEATHER = 0.0016  # seam ramp, share of the long side (2-3 px); never outside the taken area
CONTOUR_MARGIN = 0.0045  # room around the drawn garment for its anti-aliased outline and contact shadow


CORE_MARGIN = 0.0013  # the part of that room taken whole; the rest fades out, or redrawn sky shows as a pale halo
MIN_FRAGMENT = 0.02  # drawn pieces smaller than this share of the garment are misread scenery, not cloth


def _without_fragments(drawn: np.ndarray) -> np.ndarray:
    import cv2

    n, labels, stats, _ = cv2.connectedComponentsWithStats(drawn.astype(np.uint8), 8)
    if n < 3:
        return drawn
    area = stats[1:, cv2.CC_STAT_AREA]
    return np.isin(labels, 1 + np.nonzero(area >= MIN_FRAGMENT * area.max())[0])


def garment_take(
    bundle: MaskBundle, drawn: np.ndarray, replaced: np.ndarray, margin: float = CONTOUR_MARGIN
) -> np.ndarray:
    """The part of the editable region that really has to come from the provider: the garment it drew (`drawn`,
    segmented on the provider's image) and the clothing being replaced, each with a small margin."""
    import cv2

    px = max(2, round(margin * max(bundle.size)))
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * px + 1, 2 * px + 1))
    drawn = _without_fragments(drawn)
    wanted = cv2.dilate((drawn | replaced).astype(np.uint8), kernel)
    # small holes are cloth the segmentation missed (a zip, a pocket shadow), not scenery
    hole = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (4 * px + 1, 4 * px + 1))
    return (cv2.morphologyEx(wanted, cv2.MORPH_CLOSE, hole) > 0) & bundle.effective_editable()


def _ramp(take: np.ndarray, bundle: MaskBundle, core: np.ndarray | None = None) -> np.ndarray:
    """1 inside `take`, falling to 0 at its border with ordinary photograph pixels; 0 everywhere outside. Outside
    `core` (the garment itself) it falls over the whole contour margin; cloth only ever gets the short ramp."""
    import cv2

    hard = bundle.protected | bundle.occluder
    soft_outside = ~take & ~hard
    if not soft_outside.any():
        return take.astype(np.float32)
    dist = cv2.distanceTransform((~soft_outside).astype(np.uint8), cv2.DIST_L2, 5)
    width = max(1.5, FEATHER * max(bundle.size))
    alpha = np.clip(dist / width, 0, 1)
    if core is not None:
        fade = max(width, (CONTOUR_MARGIN - CORE_MARGIN) * max(bundle.size))
        alpha = np.where(core, alpha, np.clip(dist / fade, 0, 1))
    return np.where(take, alpha, 0).astype(np.float32)


def composite(
    master_png: bytes, candidate: Image.Image, bundle: MaskBundle | None, take: np.ndarray | None = None,
    core: np.ndarray | None = None,
) -> CompositeResult:
    """candidate must already be on the master grid (canvas.from_canvas). take (garment_take) narrows the editable
    region to the garment; without it every editable pixel is the candidate's. core: garment_take at CORE_MARGIN."""
    with Image.open(io.BytesIO(master_png)) as m:
        master = m.convert("RGB")
    cand = candidate.convert("RGB")
    if cand.size != master.size:
        raise ValueError(f"candidate {cand.size} is not on the master grid {master.size}")
    a = np.asarray(master)
    c = np.asarray(cand)
    if bundle is not None:
        if bundle.size != master.size:
            raise ValueError(f"mask bundle {bundle.size} does not match the master {master.size}")
        editable = bundle.effective_editable()
        if take is None:
            out = np.where(editable[..., None], c, a).astype(np.uint8)
        else:
            alpha = _ramp(take & editable, bundle, core)[..., None]
            out = np.round(a + (c.astype(np.float32) - a) * alpha).astype(np.uint8)
    else:
        out = c.copy()
    result = Image.fromarray(out, "RGB")
    changed = (out != a).any(axis=2)
    ys, xs = np.nonzero(changed)
    bounds = (int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1) if len(xs) else None
    png = _png(result)
    return CompositeResult(
        png=png,
        size=master.size,
        master_sha256=_sha(master_png),
        composite_sha256=_sha(png),
        protected_checked=bundle is not None,
        protected_changed=protected_diff(master, result, bundle) if bundle is not None else None,
        changed_pixels=int(changed.sum()),
        changed_bounds=bounds,
    )
