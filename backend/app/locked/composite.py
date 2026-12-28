"""Deterministic compositor: the canonical, lossless composite on the master's own pixel grid.

With an approved mask bundle, every pixel outside the effective editable area (protected > occluder > editable)
is copied from the master, so it is byte-equal by construction; the report proves it by comparing again. Without
a bundle nothing can be protected: the composite is the provider image mapped back onto the master grid, and the
report says preservation is unproven (protected_checked = False).
"""

import hashlib
import io
from dataclasses import dataclass

import numpy as np
from PIL import Image

from app.ai import colour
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
    face_refresh: bool = False  # the face was editable (face refresh with an approved face mask, or no bundle)
    refine: dict | None = None  # what app.locked.refine measured and changed (skin match, grain match)


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _png(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format="PNG", icc_profile=colour.srgb_icc())  # lossless; only the sRGB tag, no other metadata
    return buf.getvalue()


def protected_diff(master: Image.Image, composite: Image.Image, bundle: MaskBundle, face_refresh: bool = False) -> int:
    """Locked pixels whose RGB value differs between master and composite."""
    a = np.asarray(master.convert("RGB"))
    b = np.asarray(composite.convert("RGB"))
    locked = bundle.locked(face_refresh)
    if a.shape != b.shape:
        return int(locked.sum())  # a different canvas changes everything
    differs = (a != b).any(axis=2)
    return int((differs & locked).sum())


def composite(
    master_png: bytes, candidate: Image.Image, bundle: MaskBundle | None, *, face_refresh: bool = False,
    refine: dict | None = None,
) -> CompositeResult:  # fmt: skip
    """candidate must already be on the master grid (canvas.from_canvas). face_refresh: the face mask is editable."""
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
        editable = bundle.effective_editable(face_refresh)
        out = np.where(editable[..., None], c, a).astype(np.uint8)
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
        protected_changed=protected_diff(master, result, bundle, face_refresh) if bundle is not None else None,
        changed_pixels=int(changed.sum()),
        changed_bounds=bounds,
        face_refresh=face_refresh and (bundle is None or bundle.face is not None),
        refine=refine,
    )
