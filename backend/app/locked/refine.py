"""Deterministic finishing of the provider image on the master grid, before compositing.

Two corrections that address why an edited photo "looks AI":

1. Skin match (settings.locked_skin_match). A regenerated face often comes back a little pinker, greyer or
   lighter than the neck and hands. The target is the skin colour of the original face in the library photograph,
   measured at the same place (CIE Lab, median over skin pixels): in that photograph it already belongs to this
   body, in this light, through this camera, and the body is kept. Sampling "body skin" directly was tried and
   dropped: without a person segmentation a skin-colour rule also catches red backdrops, beige walls and tan
   clothes, and even real photos measured 5-15 units off. Chroma (a*, b*) is matched almost fully, lightness only
   partly. Weighted by a feathered face mask times a soft skin likelihood, so eyes, brows and lips move far less
   and there is no seam.
   Face region: the approved face mask when the bundle has one. Otherwise a face detector (YuNet; Haar on
   OpenCV 4 without the model), and only a candidate face that the master also shows at the same place (the pose
   is kept, so the model's face does not move; a face printed on the old garment is gone from the candidate).
   No such face: nothing happens. Gated: below MIN_DELTA nothing to fix; above MAX_DELTA_AB the face is left
   alone. Every decision is recorded.

2. Grain match (settings.locked_grain_match). The provider renders at <= 1536 px and the result is scaled up to
   the master's grid, so it is smoother than the photograph around it: plastic skin, no film grain. The noise
   level of the master and of the candidate are measured (Immerkaer's fast noise estimate on luma) and the
   missing part is added back as fine monochrome grain, strongest in the mid-tones, like film.

Both only touch editable pixels (the compositor copies the rest from the master anyway) and both are seeded from
the plan, so a redo of the same provider image gives the same bytes.
"""

import logging
import threading
from dataclasses import dataclass
from functools import cache
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from app.locked import restore as restore_mod

log = logging.getLogger("locked.refine")

MIN_DELTA_AB = 1.5  # a*b* distance (CIE76) below which the face already matches
MIN_DELTA_L = 3.0
MAX_DELTA_AB = 14.0  # a*b* gap beyond which the face is left alone (moved, or not skin): review decides
MIN_FACE_IOU = 0.5  # master and candidate detections must overlap this much to count as the same face
AB_STRENGTH = 0.85  # share of the chroma gap closed
L_STRENGTH = 0.5  # share of the lightness gap closed...
L_MAX_SHIFT = 5.0  # ...and never more than this (L* units)
MIN_SKIN_PIXELS = 400
GRAIN_MIN_ADD = 0.6  # sigma (0-255 luma) below which no grain is added
GRAIN_MAX_ADD = 8.0
GRAIN_MAX_AMPLITUDE = 12.0  # cap on the grain's real standard deviation (0-255)
GRAIN_SIZE = 0.5  # Gaussian sigma of one grain, px
GRAIN_TARGET = 0.95  # add up to 95% of the measured gap: under-graining reads better than over-graining
DETECT_MAX_SIDE = 800
# YuNet (OpenCV zoo, MIT, see models/LICENSE-yunet): OpenCV 5's face detector. Haar is the fallback for OpenCV 4.
YUNET_MODEL = Path(__file__).parent / "models" / "face_detection_yunet_2023mar.onnx"
YUNET_SCORE = 0.8


@dataclass(frozen=True)
class FaceRegion:
    weight: np.ndarray  # float32 0..1, (h, w): feathered face
    box: tuple[int, int, int, int]  # x, y, w, h
    source: str  # "mask" | "detector"


def _lab(rgb: np.ndarray) -> np.ndarray:
    return cv2.cvtColor(rgb.astype(np.float32) / 255.0, cv2.COLOR_RGB2LAB)  # L 0..100, a/b ~ -127..127


def _rgb(lab: np.ndarray) -> np.ndarray:
    return np.clip(cv2.cvtColor(lab.astype(np.float32), cv2.COLOR_LAB2RGB) * 255.0, 0, 255)


def skin_likelihood(rgb: np.ndarray) -> np.ndarray:
    """0..1 per pixel: the classic YCrCb skin range (holds across light to very deep skin), softened at the edges."""
    ycc = cv2.cvtColor(rgb.astype(np.uint8), cv2.COLOR_RGB2YCrCb).astype(np.float32)
    y, cr, cb = ycc[..., 0], ycc[..., 1], ycc[..., 2]

    def band(v, lo, hi, soft):
        return np.clip(np.minimum(v - lo, hi - v) / soft + 0.5, 0, 1)

    return band(cr, 133, 180, 6) * band(cb, 77, 135, 6) * band(y, 25, 250, 10)


@cache
def _cascade():
    """The frontal-face Haar cascade, or None: OpenCV 5 (the worker image) no longer ships CascadeClassifier or
    its data files. Without it, faces are only colour-matched where the mask bundle has a face mask."""
    data = getattr(cv2, "data", None)
    path = data.haarcascades + "haarcascade_frontalface_default.xml" if data else ""
    if not hasattr(cv2, "CascadeClassifier") or not path or not __import__("os").path.isfile(path):
        log.warning("no Haar face detector in OpenCV %s: skin match needs face masks", cv2.__version__)
        return None
    return cv2.CascadeClassifier(path)


_yunet_lock = threading.Lock()  # a FaceDetectorYN is stateful (input size): one call at a time per process


@cache
def _yunet():
    if not hasattr(cv2, "FaceDetectorYN") or not YUNET_MODEL.is_file():
        return None
    try:
        return cv2.FaceDetectorYN.create(str(YUNET_MODEL), "", (320, 320), YUNET_SCORE, 0.3, 50)
    except cv2.error as exc:
        log.warning("YuNet face detector unavailable: %s", exc)
        return None


def detector_available() -> bool:
    return _yunet() is not None or _cascade() is not None


def _detect_boxes(small: np.ndarray) -> list[tuple[int, int, int, int]]:
    """Face boxes (x, y, w, h) on `small` (RGB uint8), largest first."""
    net = _yunet()
    if net is not None:
        with _yunet_lock:
            net.setInputSize((small.shape[1], small.shape[0]))
            _, faces = net.detect(cv2.cvtColor(small, cv2.COLOR_RGB2BGR))
        boxes = [] if faces is None else [tuple(int(round(v)) for v in f[:4]) for f in faces]
    else:
        grey = cv2.equalizeHist(cv2.cvtColor(small, cv2.COLOR_RGB2GRAY))
        min_side = max(24, round(min(small.shape[:2]) * 0.05))
        found = _cascade().detectMultiScale(grey, scaleFactor=1.1, minNeighbors=8, minSize=(min_side, min_side))
        boxes = [tuple(int(v) for v in f) for f in found]
    return sorted(boxes, key=lambda f: f[2] * f[3], reverse=True)


def detect_face(rgb: np.ndarray) -> tuple[int, int, int, int] | None:
    """The largest face (x, y, w, h) on the full-size grid, or None."""
    faces = detect_faces(rgb)
    return faces[0] if faces else None


def detect_faces(rgb: np.ndarray) -> list[tuple[int, int, int, int]]:
    """Every face (x, y, w, h) on the full-size grid, largest first. Conservative: a box that is not mostly
    skin-coloured is dropped (detectors fire on textures)."""
    if not detector_available():
        return []
    h, w = rgb.shape[:2]
    scale = min(1.0, DETECT_MAX_SIDE / max(h, w))
    small = cv2.resize(rgb.astype(np.uint8), (round(w * scale), round(h * scale)), interpolation=cv2.INTER_AREA)
    found = []
    for x, y, fw, fh in _detect_boxes(small):
        box = tuple(int(round(v / scale)) for v in (x, y, fw, fh))
        bx, by = max(0, box[0]), max(0, box[1])
        bw, bh = box[2] - (bx - box[0]), box[3] - (by - box[1])
        box = (bx, by, bw, bh)
        if bw > 0 and bh > 0 and skin_likelihood(rgb[by : by + bh, bx : bx + bw]).mean() >= 0.35:
            found.append(box)
    return found


def _ellipse(shape, box) -> np.ndarray:
    x, y, w, h = box
    m = np.zeros(shape, np.float32)
    # the Haar box runs brow to chin; the skin ellipse sits slightly low in it and narrower than the box
    cv2.ellipse(m, (x + w // 2, y + int(h * 0.55)), (int(w * 0.40), int(h * 0.55)), 0, 0, 360, 1.0, -1)
    return m


def _iou(a, b) -> float:
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    ix = max(0, min(ax + aw, bx + bw) - max(ax, bx))
    iy = max(0, min(ay + ah, by + bh) - max(ay, by))
    inter = ix * iy
    return inter / float(aw * ah + bw * bh - inter)


def face_region(rgb: np.ndarray, face_mask: np.ndarray | None, master: np.ndarray | None = None) -> FaceRegion | None:
    """The face to colour-match. With a mask, the mask. Without, a detection in the candidate that the master
    confirms (same place, IoU >= MIN_FACE_IOU); master None skips that confirmation (tests, tools)."""
    if face_mask is not None:
        if not face_mask.any():
            return None
        ys, xs = np.nonzero(face_mask)
        box = (int(xs.min()), int(ys.min()), int(xs.max() - xs.min() + 1), int(ys.max() - ys.min() + 1))
        hard, source = face_mask.astype(np.float32), "mask"
    else:
        if not detector_available():
            return None
        # the largest candidate face that the master also shows at the same place (a face printed on the old
        # garment is in the master only, so the model's own face is the one confirmed)
        confirmed = detect_faces(master) if master is not None else None
        box = next((f for f in detect_faces(rgb)
                    if confirmed is None or any(_iou(f, c) >= MIN_FACE_IOU for c in confirmed)), None)  # fmt: skip
        if box is None:
            return None
        hard, source = _ellipse(rgb.shape[:2], box), "detector"
    sigma = max(2.0, box[2] * 0.06)
    weight = cv2.GaussianBlur(hard, (0, 0), sigma)
    return FaceRegion(np.clip(weight, 0, 1), box, source)


def _face_skin(rgb: np.ndarray, region: np.ndarray, face: FaceRegion):
    """(lab, skin likelihood, face skin pixels, their median Lab) or a refusal reason."""
    skin = skin_likelihood(rgb)
    lab = _lab(rgb)
    px = (face.weight > 0.6) & (skin > 0.5) & region
    if px.sum() < MIN_SKIN_PIXELS:
        return "face_sample_too_small"
    return lab, skin, px, np.median(lab[px], axis=0)


def match_skin(
    rgb: np.ndarray, region: np.ndarray, face: FaceRegion | None, master: np.ndarray | None = None
) -> tuple[np.ndarray, dict]:
    """rgb float32 (h, w, 3). region: bool, the pixels that may change. master: the library photo on the same
    grid. The new face's skin is moved to the colour of the original face's skin at the same place: in the
    photograph that colour already belongs to this body under this light, and the body is kept."""
    if face is None:
        return rgb, {"applied": False, "reason": "no_face"}
    if master is None:
        return rgb, {"applied": False, "reason": "no_reference", "source": face.source}
    got = _face_skin(rgb, region, face)
    ref = _face_skin(master, np.ones(region.shape, bool), face)
    for r in (got, ref):
        if isinstance(r, str):
            return rgb, {"applied": False, "reason": r, "source": face.source}
    lab, skin, face_px, face_med = got
    target = ref[3]
    d_ab = target[1:] - face_med[1:]
    d_l = float(target[0] - face_med[0])
    gap = float(np.linalg.norm(d_ab))
    rep = {"source": face.source, "delta_ab_before": round(gap, 2), "delta_l_before": round(d_l, 2),
           "face_pixels": int(face_px.sum())}  # fmt: skip
    if gap < MIN_DELTA_AB and abs(d_l) < MIN_DELTA_L:
        return rgb, {**rep, "applied": False, "reason": "already_matched"}
    if gap > MAX_DELTA_AB:
        # far off: more likely the face moved or the sample is not skin than a colour drift; leave it to review
        return rgb, {**rep, "applied": False, "reason": "gap_too_large"}
    shift = np.array([np.clip(d_l * L_STRENGTH, -L_MAX_SHIFT, L_MAX_SHIFT), *(d_ab * AB_STRENGTH)], np.float32)
    # skin likelihood keeps eyes, brows and lips nearly as they are; region keeps locked pixels out
    wgt = (face.weight * np.clip(skin * 1.25, 0, 1) * region)[..., None]
    out = _rgb(lab + wgt * shift)
    after = np.median(_lab(out)[face_px], axis=0)
    rep |= {"applied": True, "shift_lab": [round(float(v), 2) for v in shift],
            "delta_ab_after": round(float(np.linalg.norm(target[1:] - after[1:])), 2)}  # fmt: skip
    return out, rep


def noise_sigma(rgb: np.ndarray, region: np.ndarray | None = None) -> float:
    """Immerkaer (1996) fast noise estimate on luma, 0-255 scale; over `region` when given."""
    y = cv2.cvtColor(np.clip(rgb, 0, 255).astype(np.float32), cv2.COLOR_RGB2GRAY)
    k = np.array([[1, -2, 1], [-2, 4, -2], [1, -2, 1]], np.float32)
    resp = np.abs(cv2.filter2D(y, -1, k, borderType=cv2.BORDER_REFLECT))[1:-1, 1:-1]
    if region is not None:
        sel = region[1:-1, 1:-1]
        if sel.sum() < 1000:
            return 0.0
        resp = resp[sel]
    return float(np.sqrt(np.pi / 2) * resp.mean() / 6.0)


def match_grain(master: np.ndarray, rgb: np.ndarray, region: np.ndarray, seed: int) -> tuple[np.ndarray, dict]:
    """region: bool, or float 0..1 (grain is added in proportion: restored master pixels already have theirs)."""
    weight = region.astype(np.float32)
    region = weight > 0.5
    sel = None if region.all() else region
    s_master, s_cand = noise_sigma(master, sel), noise_sigma(rgb, sel)
    rep = {"master_sigma": round(s_master, 2), "candidate_sigma": round(s_cand, 2)}
    add = min(GRAIN_MAX_ADD, GRAIN_TARGET * float(np.sqrt(max(0.0, s_master**2 - s_cand**2))))
    if add < GRAIN_MIN_ADD:
        return rgb, {**rep, "applied": False}
    rng = np.random.default_rng(seed)
    grain = rng.standard_normal(rgb.shape[:2]).astype(np.float32)
    grain = cv2.GaussianBlur(grain, (0, 0), GRAIN_SIZE)  # a grain is a little larger than one pixel
    luma = cv2.cvtColor(rgb.astype(np.float32), cv2.COLOR_RGB2GRAY) / 255.0
    midtones = 0.55 + 0.45 * (4 * luma * (1 - luma))  # film grain shows least in deep shadow and highlight
    field = grain * midtones
    # calibrate in the estimator's own terms: soft grain carries less high frequency than white noise, and the
    # master's grain was measured the same way, so scale until the grain alone measures `add`
    measured = noise_sigma(np.repeat((field + 128.0)[..., None], 3, axis=2), sel)
    gain = min(add / measured if measured > 0 else 0.0, GRAIN_MAX_AMPLITUDE / (float(field.std()) or 1.0))
    noise = (field * gain * weight)[..., None]
    out = np.clip(rgb + noise, 0, 255)
    rep |= {"applied": True, "added_sigma": round(add, 2), "result_sigma": round(noise_sigma(out, sel), 2)}
    return out, rep


def _fallback_face_exclusion(c: np.ndarray, m: np.ndarray) -> np.ndarray | None:
    """Face refresh asked for but no face confirmed: keep any face either image shows out of the restore."""
    boxes = detect_faces(c) + detect_faces(m)
    if not boxes:
        return None
    ex = np.zeros(c.shape[:2], np.float32)
    for x, y, w, h in boxes:
        ex = np.maximum(ex, _ellipse(c.shape[:2], (x - w // 4, y - h // 3, w + w // 2, h + h // 2)))
    return np.clip(cv2.GaussianBlur(ex, (0, 0), 6.0), 0, 1)


def refine(
    master: Image.Image,
    candidate: Image.Image,
    *,
    region: np.ndarray | None,
    face_mask: np.ndarray | None,
    face_editable: bool,
    seed: int,
    skin: bool = True,
    grain: bool = True,
    restore_reference: bool = True,
) -> tuple[Image.Image, dict]:
    """candidate on the master grid -> (refined candidate, report). region: bool editable pixels (None = all).
    face_mask: the bundle's face mask, or None to detect. face_editable False: the face is restored from the
    master by the compositor, so it is not colour-matched here."""
    m = np.asarray(master.convert("RGB"), dtype=np.float32)
    c = np.asarray(candidate.convert("RGB"), dtype=np.float32)
    region = np.ones(c.shape[:2], bool) if region is None else region
    report: dict = {}
    # a finishing step never fails the image: any error skips that step and is recorded
    face = None
    if face_editable and (face_mask is not None or detector_available()):
        try:
            face = face_region(c, face_mask, None if face_mask is not None else m)
        except Exception as exc:
            log.exception("face detection skipped")
            report["face"] = {"error": type(exc).__name__}
    restored = np.zeros(c.shape[:2], np.float32)
    if restore_reference:
        try:
            # a refreshed face (grown a little: brows, jaw line) must never be restored from the master
            exclude = None
            if face is not None:
                exclude = np.clip(cv2.GaussianBlur(face.weight, (0, 0), max(2.0, face.box[2] * 0.12)) * 2.0, 0, 1)
            elif face_editable:
                exclude = _fallback_face_exclusion(c, m)
            c, restored, report["restore"] = restore_mod.restore(m, c, region, exclude, seed)
        except Exception as exc:
            log.exception("reference restore skipped")
            report["restore"] = {"applied": False, "reason": f"error: {type(exc).__name__}"}
    if skin:
        if not face_editable:
            report["skin"] = {"applied": False, "reason": "face_locked"}
        elif face is None:
            report["skin"] = {"applied": False, "reason": "no_face" if detector_available() or face_mask is not None
                              else "no_face_detector"}  # fmt: skip
        else:
            try:
                c, report["skin"] = match_skin(c, region, face, m)
            except Exception as exc:
                log.exception("skin match skipped")
                report["skin"] = {"applied": False, "reason": f"error: {type(exc).__name__}"}
    if grain:
        try:
            c, report["grain"] = match_grain(m, c, region * (1 - restored), seed)
        except Exception as exc:
            log.exception("grain match skipped")
            report["grain"] = {"applied": False, "reason": f"error: {type(exc).__name__}"}
    out = Image.fromarray(np.rint(c).astype(np.uint8), "RGB")
    return out, report
