"""Read the approved mask bundle of a library photograph (P1 artefacts, read-only here).

P1 owns the masks (plan: `backend/app/library/masks/**`, task P1-03, human-annotated with second-person sign-off).
This module only loads and validates them for the compositor. Layout, one folder per library entry id:

    app/library/masks/<entry_id>/editable.png   white = pixels the garment edit may change
    app/library/masks/<entry_id>/protected.png  white = never changes (face, hair, skin, hands, background, ...)
    app/library/masks/<entry_id>/occluder.png   white = in front of the garment (hand, hair over it, a bag strap)
    app/library/masks/<entry_id>/face.png       white = the face skin (brow to chin, ear to ear, no hair), optional

Precedence: protected > occluder > editable. With face refresh (settings.locked_face_refresh) the face mask is cut
out of protected and becomes editable, but an occluder in front of the face (a hand, hair strands) stays locked.
No face.png = the face stays protected even with face refresh (the compositor restores it from the master).
A missing protected or occluder file means "none"; a missing editable file means there is no approved bundle at
all. No bundle -> None: the output can still be generated, but protected-pixel preservation cannot be proven, so
verify.py records it as UNKNOWN (blocks keep and download).
"""

from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image

MASKS_DIR = Path(__file__).resolve().parent.parent / "library" / "masks"


class MaskError(ValueError):
    pass


@dataclass(frozen=True)
class MaskBundle:
    editable: np.ndarray  # bool, shape (h, w) of the master
    protected: np.ndarray
    occluder: np.ndarray
    face: np.ndarray | None = None  # None: no face mask approved (back views have none)

    @property
    def size(self) -> tuple[int, int]:
        h, w = self.editable.shape
        return w, h

    def effective_editable(self, face_refresh: bool = False) -> np.ndarray:
        """Editable after precedence: protected and occluder pixels are never editable. With face_refresh the face
        mask is editable too (taken out of protected), except where an occluder covers it."""
        if face_refresh and self.face is not None:
            return (self.editable | self.face) & ~(self.protected & ~self.face) & ~self.occluder
        return self.editable & ~self.protected & ~self.occluder

    def locked(self, face_refresh: bool = False) -> np.ndarray:
        """Every pixel that must be byte-equal to the master in the canonical composite."""
        return ~self.effective_editable(face_refresh)


def _read(path: Path, size: tuple[int, int] | None) -> np.ndarray:
    with Image.open(path) as im:
        arr = np.asarray(im.convert("L")) >= 128
    if size is not None and (arr.shape[1], arr.shape[0]) != size:
        raise MaskError(f"{path.name} is {arr.shape[1]}x{arr.shape[0]}, the master is {size[0]}x{size[1]}")
    return arr


def from_arrays(editable: np.ndarray, protected: np.ndarray | None = None, occluder: np.ndarray | None = None,
                face: np.ndarray | None = None):  # fmt: skip
    e = np.asarray(editable, dtype=bool)
    p = np.zeros_like(e) if protected is None else np.asarray(protected, dtype=bool)
    o = np.zeros_like(e) if occluder is None else np.asarray(occluder, dtype=bool)
    f = None if face is None else np.asarray(face, dtype=bool)
    if p.shape != e.shape or o.shape != e.shape or (f is not None and f.shape != e.shape):
        raise MaskError("mask shapes differ")
    if not e.any():
        raise MaskError("editable mask is empty")
    if f is not None and not f.any():
        raise MaskError("face mask is empty (leave face.png out when the photo shows no face)")
    return MaskBundle(e, p, o, f)


def load_bundle(entry_id: str, master_size: tuple[int, int], root: Path | None = None) -> MaskBundle | None:
    """The bundle for entry_id at the master's exact size, or None when no editable mask exists.
    A bundle that exists but is malformed (wrong size, empty editable) raises MaskError: never silently ignored."""
    folder = (root or MASKS_DIR) / entry_id
    editable = folder / "editable.png"
    if not editable.is_file():
        return None
    e = _read(editable, master_size)
    p = _read(folder / "protected.png", master_size) if (folder / "protected.png").is_file() else None
    o = _read(folder / "occluder.png", master_size) if (folder / "occluder.png").is_file() else None
    f = _read(folder / "face.png", master_size) if (folder / "face.png").is_file() else None
    return from_arrays(e, p, o, f)


def provider_mask_png(bundle: MaskBundle, canvas_rgba_size: tuple[int, int], box, face_refresh: bool = False) -> bytes:
    """The edit mask in the provider's convention (same size as the base image; transparent = may change).
    Padding and every locked pixel are opaque."""
    import io

    alpha = np.where(bundle.effective_editable(face_refresh), 0, 255).astype(np.uint8)
    left, top, right, bottom = box
    small = Image.fromarray(alpha, "L").resize((right - left, bottom - top), Image.Resampling.NEAREST)
    canvas = Image.new("L", canvas_rgba_size, 255)
    canvas.paste(small, (left, top))
    rgba = Image.new("RGBA", canvas_rgba_size, (0, 0, 0, 255))
    rgba.putalpha(canvas)
    buf = io.BytesIO()
    rgba.save(buf, format="PNG")
    return buf.getvalue()
