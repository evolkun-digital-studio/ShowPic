"""Finding, measuring and comparing faces, all on this server. Nothing here generates or stores a face template: a
comparison returns one number and the vectors behind it are dropped.

The comparison model (SFace) is optional (settings.identity_face_model). Without it every comparison is None with a
reason, and the caller must report UNKNOWN: finding a face is not proof of whose face it is.
"""

import logging
import threading
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np

from app.core.config import settings
from app.locked import refine

log = logging.getLogger("identity.faces")

CROP_SIDE = 320
MIN_COMPARE_PX = 48  # face width below which two people cannot be told apart reliably
MIN_IDENTITY_PX = 160  # narrowest face accepted as the main portrait
MIN_ANGLE_PX = 44  # narrowest face worth sending as an extra angle (never as the main portrait)
MIN_SHARPNESS = 25.0  # Laplacian variance of the face at 256 px; below it the portrait is blurred
BRIGHTNESS = (55, 225)
_lock = threading.Lock()  # the networks keep state between calls


@lru_cache(maxsize=2)
def _sface(path: str):
    if not path or not hasattr(cv2, "FaceRecognizerSF") or not Path(path).is_file():
        return None
    try:
        return cv2.FaceRecognizerSF.create(path, "")
    except cv2.error as exc:
        log.warning("face comparison model unavailable: %s", exc)
        return None


def comparison_available() -> bool:
    return _sface(settings.identity_face_model) is not None


@dataclass(frozen=True)
class Face:
    box: tuple[int, int, int, int]  # x, y, w, h
    points: np.ndarray  # (5, 2): the person's right eye, left eye, nose tip, right and left mouth corner
    row: np.ndarray  # the detector's row, as the comparison model's alignment wants it
    score: float

    @property
    def yaw(self) -> float:
        """Where the nose sits between the eyes, as a share of the face width: 0 looks at the camera, negative
        towards the left edge of the picture, positive towards the right edge."""
        eyes = (self.points[0] + self.points[1]) / 2
        return round(float((self.points[2][0] - eyes[0]) / max(1, self.box[2])), 3)

    @property
    def roll(self) -> float:
        d = self.points[1] - self.points[0]
        return round(float(np.degrees(np.arctan2(d[1], d[0]))), 1)


def _landmarks(rgb: np.ndarray, box) -> Face | None:
    x, y, w, h = box
    side = int(max(w, h) * 2)
    x0, y0 = int(x + w / 2 - side / 2), int(y + h / 2 - side / 2)
    H, W = rgb.shape[:2]
    top, left = max(0, -y0), max(0, -x0)
    crop = rgb[max(0, y0) : min(H, y0 + side), max(0, x0) : min(W, x0 + side)]
    crop = cv2.copyMakeBorder(crop, top, side - top - crop.shape[0], left, side - left - crop.shape[1],
                              cv2.BORDER_REPLICATE)  # fmt: skip
    crop = cv2.resize(crop, (CROP_SIDE, CROP_SIDE), interpolation=cv2.INTER_AREA)
    with refine._yunet_lock:
        net = refine._yunet()
        net.setInputSize((CROP_SIDE, CROP_SIDE))
        _, found = net.detect(cv2.cvtColor(crop, cv2.COLOR_RGB2BGR))
    if found is None:
        return None
    middle = CROP_SIDE / 2
    row = min(found, key=lambda f: abs(f[0] + f[2] / 2 - middle) + abs(f[1] + f[3] / 2 - middle)).copy()
    row[:14] *= side / CROP_SIDE
    row[[0, 4, 6, 8, 10, 12]] += x0
    row[[1, 5, 7, 9, 11, 13]] += y0
    return Face(tuple(int(v) for v in box), row[4:14].reshape(5, 2).copy(), row, float(row[14]))


def locate_all(rgb: np.ndarray) -> list[Face]:
    """Every face with its landmarks, largest first."""
    if refine._yunet() is None:
        return []
    return [f for f in (_landmarks(rgb, box) for box in refine.detect_faces(rgb)) if f]


def locate(rgb: np.ndarray, near: tuple | None = None) -> Face | None:
    """The largest face. near: the box of the same face in the other picture (the framing is kept), so a face on a
    print or a passer-by is not taken for it."""
    found = locate_all(rgb)
    if near is not None:
        cx, cy = near[0] + near[2] / 2, near[1] + near[3] / 2
        found = [f for f in found if abs(f.box[0] + f.box[2] / 2 - cx) < near[2]
                 and abs(f.box[1] + f.box[3] / 2 - cy) < near[3]]  # fmt: skip
    return found[0] if found else None


def similarity(a: np.ndarray, fa: Face | None, b: np.ndarray, fb: Face | None) -> tuple[float | None, str]:
    """(cosine similarity, "") or (None, why it could not be measured)."""
    net = _sface(settings.identity_face_model)
    if net is None:
        return None, "no comparison model is installed"
    if fa is None or fb is None:
        return None, "no measurable face"
    if min(fa.box[2], fb.box[2]) < MIN_COMPARE_PX:
        return None, "the face is too small to compare"
    vectors = []
    with _lock:
        for rgb, face in ((a, fa), (b, fb)):
            aligned = net.alignCrop(cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR), face.row)
            vectors.append(net.feature(aligned).copy().ravel())
    x, y = vectors
    return round(float(x @ y / (np.linalg.norm(x) * np.linalg.norm(y))), 3), ""


def measure(rgb: np.ndarray) -> dict:
    """What the reviewer and the approval rules need to know about the face in one crop."""
    found = locate_all(rgb)
    # a second detection much smaller than the first is a print or noise, not another person
    main = [f for f in found if f.box[2] >= 0.4 * found[0].box[2]] if found else []
    out = {"faces": len(main)}
    if not main:
        return out
    f = main[0]
    x, y, w, h = f.box
    face = rgb[y : y + h, x : x + w]
    grey = cv2.cvtColor(cv2.resize(face, (256, 256), interpolation=cv2.INTER_AREA), cv2.COLOR_RGB2GRAY)
    H, W = rgb.shape[:2]
    return out | {
        "face_px": w,
        "face_box": [round(x / W, 4), round(y / H, 4), round(w / W, 4), round(h / H, 4)],
        "detector_score": round(f.score, 3),
        "yaw": f.yaw,
        "roll": f.roll,
        "sharpness": round(float(cv2.Laplacian(grey, cv2.CV_64F).var()), 1),
        "brightness": round(float(grey.mean()), 1),
        "clipped": round(float(((grey < 5) | (grey > 250)).mean()), 3),
    }


def portrait_problems(q: dict) -> list[str]:
    """Why this crop cannot be the main identity portrait. Empty = usable."""
    if q.get("faces", 0) == 0:
        return ["no_face"]
    out = []
    if q["faces"] > 1:
        out.append("several_faces")
    if q["face_px"] < MIN_IDENTITY_PX:
        out.append("face_too_small")
    if q["sharpness"] < MIN_SHARPNESS:
        out.append("blurred")
    if not BRIGHTNESS[0] <= q["brightness"] <= BRIGHTNESS[1] or q["clipped"] > 0.25:
        out.append("bad_exposure")
    if q["detector_score"] < 0.85:
        out.append("partly_covered")
    if abs(q["yaw"]) > 0.16:
        out.append("not_frontal")
    return out


def head_box(face: Face, shape) -> tuple[int, int, int, int]:
    """x0, y0, x1, y1 around the hair, ears and chin: no shoulders, no clothes."""
    x, y, w, h = face.box
    H, W = shape[:2]
    behind = 0.55 + 2.0 * max(0.0, abs(face.yaw) - 0.1)  # on a turned head more of the hair lies behind the face
    left, right = (0.55, behind) if face.yaw < 0 else (behind, 0.55)
    return (max(0, int(x - left * w)), max(0, int(y - 0.55 * h)), min(W, int(x + (1 + right) * w)),
            min(H, int(y + 1.12 * h)))  # fmt: skip


def on_plain_background(rgb: np.ndarray, sure: np.ndarray | None = None, grey: int = 200) -> np.ndarray:
    """The subject of a crop on flat grey, so no backdrop, caption or neighbouring view reaches the image model.
    sure: bool pixels known to be the subject. The crop is returned unchanged if the cut-out is implausible."""
    h, w = rgb.shape[:2]
    k = min(1.0, 512 / max(h, w))
    small = cv2.resize(rgb, (max(1, round(w * k)), max(1, round(h * k))), interpolation=cv2.INTER_AREA)
    mask = np.full(small.shape[:2], cv2.GC_PR_FGD, np.uint8)
    edge = max(2, round(0.02 * max(small.shape[:2])))
    mask[:edge], mask[:, :edge], mask[:, -edge:] = cv2.GC_BGD, cv2.GC_BGD, cv2.GC_BGD
    if sure is not None:
        s = cv2.resize(sure.astype(np.uint8), (small.shape[1], small.shape[0]), interpolation=cv2.INTER_NEAREST) > 0
        mask[s] = cv2.GC_FGD
    try:
        cv2.setRNGSeed(1)
        cv2.grabCut(cv2.cvtColor(small, cv2.COLOR_RGB2BGR), mask, None, np.zeros((1, 65)), np.zeros((1, 65)), 4,
                    cv2.GC_INIT_WITH_MASK)  # fmt: skip
    except cv2.error:
        return rgb
    fg = ((mask == cv2.GC_FGD) | (mask == cv2.GC_PR_FGD)).astype(np.uint8)
    n, labels, stats, _ = cv2.connectedComponentsWithStats(fg)
    if n < 2:
        return rgb
    fg = (labels == 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))).astype(np.float32)
    if not 0.2 < fg.mean() < 0.95:
        return rgb
    alpha = cv2.GaussianBlur(cv2.resize(fg, (w, h), interpolation=cv2.INTER_LINEAR), (0, 0), max(1.0, 1.2 / k))
    return np.rint(rgb * alpha[..., None] + grey * (1 - alpha[..., None])).astype(np.uint8)


def head_image(rgb: np.ndarray, face: Face, side: int = 768) -> np.ndarray:
    """One head on plain grey: what the image model gets as the identity."""
    x0, y0, x1, y1 = head_box(face, rgb.shape)
    crop = rgb[y0:y1, x0:x1]
    sure = np.zeros(crop.shape[:2], np.uint8)
    fx, fy, fw, fh = face.box
    cv2.ellipse(sure, (fx - x0 + fw // 2, fy - y0 + fh // 2), (int(fw * 0.42), int(fh * 0.48)), 0, 0, 360, 1, -1)
    crop = on_plain_background(crop, sure > 0)
    k = side / max(crop.shape[:2])
    size = (max(1, round(crop.shape[1] * k)), max(1, round(crop.shape[0] * k)))
    return cv2.resize(crop, size, interpolation=cv2.INTER_AREA if k < 1 else cv2.INTER_CUBIC)


def remove_identity(rgb: np.ndarray, face: Face, amount: float = 0.13) -> np.ndarray:
    """The same photograph with its face blurred beyond recognition; head outline, hair, light and skin colour stay.
    Image models copy the faces they are shown, so the reference person's face is never sent."""
    w = float(face.box[2])
    x, y, bw, bh = face.box
    mask = np.zeros(rgb.shape[:2], np.float32)
    cv2.ellipse(mask, (int(x + bw / 2), int(y + bh * 0.52)), (int(bw * 0.50), int(bh * 0.52)), 0, 0, 360, 1.0, -1)
    hull = cv2.convexHull(face.points.astype(np.float32)).astype(np.int32)
    features = np.zeros_like(mask)
    cv2.fillConvexPoly(features, hull, 1.0)
    grow = max(1, int(w * 0.14))
    features = cv2.dilate(features, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * grow + 1, 2 * grow + 1)))
    mask = cv2.GaussianBlur(np.maximum(mask, features), (0, 0), max(1.0, w * 0.03))[..., None]
    blurred = cv2.GaussianBlur(rgb, (0, 0), max(1.0, w * amount))
    return np.rint(rgb * (1 - mask) + blurred * mask).astype(np.uint8)
