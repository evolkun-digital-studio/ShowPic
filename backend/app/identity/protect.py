"""Put the reference photograph's own pixels back where the edit had no reason to change them.

Approved to change: the garment (old and new outline), all visible skin, the head and hair. Everywhere else the finished
image must show the photograph; the image model redraws it slightly differently. A pixel is taken from the photograph
only where both show the same thing after alignment (app.locked.restore), and never inside the approved areas, so
neither the reference person's face nor the old garment can come back. If the garment cannot be outlined reliably,
nothing is restored and the report says so.
"""

from functools import lru_cache

import cv2
import numpy as np
from PIL import Image

from app.ai import imaging
from app.identity import faces
from app.locked import refine, restore

MIN_AGREE = 0.15  # share of the protected area that must line up before anything is put back


@lru_cache(maxsize=32)
def _reference_garment(sha: str, category: str | None, png: bytes) -> np.ndarray | None:
    import io

    with Image.open(io.BytesIO(png)) as im:
        return _garment(im.convert("RGB"), category)


def _garment(img: Image.Image, category: str | None) -> np.ndarray | None:
    mask, source = imaging.output_Apparel_mask(img, category)
    if source != "cloth_seg":
        return None
    return cv2.resize(mask.astype(np.uint8), img.size, interpolation=cv2.INTER_NEAREST) > 0


def _grown(mask: np.ndarray, px: int) -> np.ndarray:
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * px + 1, 2 * px + 1))
    return cv2.dilate(mask.astype(np.uint8), k) > 0


def _heads(shape, *found: faces.Face | None) -> np.ndarray:
    out = np.zeros(shape[:2], bool)
    for f in found:
        if f is not None:  # hair included: either person's may be longer
            x, y, w, h = f.box
            out[max(0, int(y - 1.0 * h)) : int(y + 2.6 * h), max(0, int(x - 1.0 * w)) : int(x + 2.0 * w)] = True
    return out


def restore_background(master: np.ndarray, image: np.ndarray, *, master_sha: str, master_png: bytes,
                       category: str | None, master_face, image_face, head_known: bool) -> tuple[np.ndarray, dict]:  # fmt: skip
    """uint8 RGB on the same grid -> (image, report). report.agree: share of the protected area that shows the
    photograph (None = not measured)."""
    if not head_known:
        return image, {"applied": False, "reason": "head_not_located", "agree": None}
    old = _reference_garment(master_sha, category, master_png)
    new = _garment(Image.fromarray(image), category) if old is not None else None
    if old is None or new is None:
        return image, {"applied": False, "reason": "garment_not_outlined", "agree": None}
    grow = max(6, round(0.02 * max(image.shape[:2])))
    skin = (refine.skin_likelihood(master) > 0.4) | (refine.skin_likelihood(image) > 0.4)
    changed = _grown(old | new, grow) | _grown(skin, max(3, grow // 3)) | _heads(image.shape, master_face, image_face)
    protected = ~changed
    if protected.mean() < 0.02:
        return image, {"applied": False, "reason": "nothing_protected", "agree": None}
    warped, shift = restore.align(master.astype(np.float32), image.astype(np.float32))
    weight = restore.agreement(warped, image.astype(np.float32)) * protected
    agree = float((weight > 0.5)[protected].mean())
    report = {"protected_share": round(float(protected.mean()), 3), "agree": round(agree, 3), "alignment": shift}
    if agree < MIN_AGREE:
        return image, {**report, "applied": False, "reason": "too_different"}
    weight = np.minimum(cv2.GaussianBlur(weight, (0, 0), 2.0), protected)[..., None]
    out = np.rint(image * (1 - weight) + warped * weight).astype(np.uint8)
    return out, {**report, "applied": True, "restored_share": round(float(weight.mean()), 3)}
