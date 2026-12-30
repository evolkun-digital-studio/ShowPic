"""Give the library photograph back its own colour and camera detail wherever the edit did not change it.

Without an approved mask bundle the image model redraws every pixel: background, hair, hands and skin come back
at the provider's resolution (<= 1536 px, scaled up to the master grid), in its own grade (typically more
contrast and saturation than the photograph) and with its own texture. That is most of what reads as "AI" and as
"colours missing from the reference". Measured on a real output (lift_mirror): chroma 7.9 -> 11.6, luma
contrast 18.2 -> 23.0.

1. Grade fit. An affine colour transform (3x3 + offset, ridge-pulled towards "no change") maps the candidate's
   colours onto the master's, fitted (robust, Huber-weighted) on the low frequencies of pixels that clearly show
   the same thing in both. It is applied ONLY where the candidate still resembles the master (GRADE_DE), and each
   pixel moves at most GRADE_MAX_SHIFT: the new garment's colours are the customer's product and never pass
   through a transform learned from other pixels (a fit extrapolated onto an unseen colour can be far off).
2. Restore. Per pixel, a confidence that the candidate still shows what the master shows: the colours agree
   (CIE Lab, after the fit) and the structure agrees (local normalised cross-correlation in a mid frequency
   band, STRUCTURE_BAND; flat areas count as agreeing when both are flat). Eroded and feathered so it never
   reaches across an edge. Where it is high, the master's own pixels are used: real camera detail, grain, colour.
   The face is never restored when it is being refreshed (`exclude`): the original face must not come back.
3. Detail. Where the candidate is new (garment, face), it is sharpened by exactly how much softer than the
   master it measured on the restored areas (high-frequency energy ratio), capped at DETAIL_MAX_GAIN.

Before 2 and 3 the master is aligned to the candidate: the provider redraws everything a few pixels off (a real
ledge_seated output restored 11% of its pixels unaligned). Dense optical flow (OpenCV DIS) maps each candidate
pixel to where the master shows it; shifts above FLOW_MAX_PX are not followed (that pixel simply fails agreement).
The master's own pixels are resampled once (bicubic), so their camera detail survives.

Skipped (nothing changed) when too little of the image agrees to fit a grade: the provider moved or reframed it.

Known limit (audit 2026-12-28): the GRADE_DE / GRADE_MAX_SHIFT bounds do not keep the new garment out. A customer
garment within ~10 CIE76 of the library garment at the same place is pulled through the fit and then restored from
the master: its colour comes back as the library garment's. app.locked.engine therefore never runs this with a mask
bundle and, without one, only when settings.locked_restore_reference is turned on for evaluation.
"""

import cv2
import numpy as np

LOW_SIGMA = 2.0  # px: what counts as "low frequency" (colour) vs "detail"
FIT_MAX_DE = 20.0  # Lab distance under which a pixel may take part in the grade fit
FIT_MIN_SHARE = 0.05  # share of the image that must agree before anything is fitted or restored
FIT_SAMPLES = 200_000
RESTORE_DE = (4.0, 12.0)  # colour agreement: full confidence below the first, none above the second
NCC_RANGE = (0.35, 0.75)  # structure agreement
# Structure is compared in a mid band (detail between these blur radii, px), not the finest one: the provider
# repaints fine texture (stone, denim, skin) so it never correlates there (ledge_seated: median NCC 0.20), while
# the same objects still line up a little coarser (0.79). A changed garment or face differs in this band too.
STRUCTURE_BAND = (1.5, 4.0)
FLAT_STD = 2.0  # local luma std under which an area is flat
WINDOW = 7
ERODE_PX = 5
FEATHER_SIGMA = 2.0
DETAIL_SIGMA = 1.0
DETAIL_MAX_GAIN = 1.0  # unsharp amount cap
FLOW_MAX_SIDE = 1024  # flow is computed at this size and scaled up
FLOW_MAX_PX = 12.0  # master-grid pixels: larger shifts are not followed


def _smooth(x, lo, hi):
    t = np.clip((x - lo) / (hi - lo), 0, 1)
    return t * t * (3 - 2 * t)


def _lab(rgb):
    return cv2.cvtColor(np.clip(rgb, 0, 255).astype(np.float32) / 255.0, cv2.COLOR_RGB2LAB)


def _luma(rgb):
    return cv2.cvtColor(np.clip(rgb, 0, 255).astype(np.float32), cv2.COLOR_RGB2GRAY)


GRADE_DE = (8.0, 20.0)  # Lab distance from the master: full grade correction below, none above
GRADE_MAX_SHIFT = 15.0  # 0-255 per channel
GRADE_RIDGE = 0.05  # pull of the fit towards the identity transform


def _features(rgb: np.ndarray) -> np.ndarray:
    x = rgb.reshape(-1, 3) / 255.0
    return np.concatenate([x, np.ones((len(x), 1), np.float32)], axis=1)


def fit_grade(src: np.ndarray, dst: np.ndarray, weight: np.ndarray, seed: int = 0) -> np.ndarray | None:
    """(4, 3) coefficients mapping src colours to dst (robust least squares), or None if too few samples."""
    idx = np.flatnonzero(weight.reshape(-1) > 0.5)
    if len(idx) < 1000:
        return None
    if len(idx) > FIT_SAMPLES:
        idx = np.random.default_rng(seed).choice(idx, FIT_SAMPLES, replace=False)
    a = _features(src.reshape(-1, 3)[idx].reshape(-1, 1, 3))
    b = dst.reshape(-1, 3)[idx] / 255.0
    w = np.ones(len(idx), np.float32)
    identity = np.vstack([np.eye(3), np.zeros((1, 3))]).astype(np.float32)
    coef = None
    for _ in range(4):  # IRLS with Huber weights: pixels that do not agree after all lose their say
        aw = a * w[:, None]
        lam = GRADE_RIDGE * float(w.sum())
        ridge = lam * np.eye(a.shape[1], dtype=np.float32)
        coef = np.linalg.solve(aw.T @ a + ridge, aw.T @ b + lam * identity)
        r = np.linalg.norm(a @ coef - b, axis=1)
        k = 1.345 * (np.median(r) / 0.6745 + 1e-6)
        w = np.where(r <= k, 1.0, k / r).astype(np.float32)
    return coef


def apply_grade(rgb: np.ndarray, coef: np.ndarray, weight: np.ndarray | None = None) -> np.ndarray:
    """rgb through the fit, each pixel moved at most GRADE_MAX_SHIFT, in proportion to weight (0..1)."""
    graded = (_features(rgb) @ coef).reshape(rgb.shape) * 255.0
    delta = np.clip(graded - rgb, -GRADE_MAX_SHIFT, GRADE_MAX_SHIFT)
    if weight is not None:
        delta = delta * weight[..., None]
    return np.clip(rgb + delta, 0, 255).astype(np.float32)


def _ncc(a: np.ndarray, b: np.ndarray):
    k = (WINDOW, WINDOW)
    ma, mb = cv2.blur(a, k), cv2.blur(b, k)
    va = np.maximum(cv2.blur(a * a, k) - ma * ma, 0)
    vb = np.maximum(cv2.blur(b * b, k) - mb * mb, 0)
    cov = cv2.blur(a * b, k) - ma * mb
    return cov / np.sqrt(va * vb + 1e-6), np.sqrt(va), np.sqrt(vb)


def agreement(master: np.ndarray, cand: np.ndarray) -> np.ndarray:
    """0..1 per pixel: the candidate shows what the master shows (colour and structure)."""
    lm = cv2.GaussianBlur(master, (0, 0), LOW_SIGMA)
    lc = cv2.GaussianBlur(cand, (0, 0), LOW_SIGMA)
    de = np.linalg.norm(_lab(lm) - _lab(lc), axis=2)
    colour = 1 - _smooth(de, *RESTORE_DE)
    lo, hi = STRUCTURE_BAND

    def band(y):
        return cv2.GaussianBlur(y, (0, 0), lo) - cv2.GaussianBlur(y, (0, 0), hi)

    ncc, sm, sc = _ncc(band(_luma(master)), band(_luma(cand)))
    flat_m, flat_c = sm < FLAT_STD, sc < FLAT_STD
    structure = np.where(flat_m & flat_c, 1.0, np.where(flat_m | flat_c, 0.0, _smooth(ncc, *NCC_RANGE)))
    conf = (colour * structure).astype(np.float32)
    conf = cv2.erode(conf, np.ones((ERODE_PX, ERODE_PX), np.uint8))
    return np.clip(cv2.GaussianBlur(conf, (0, 0), FEATHER_SIGMA), 0, 1)


def align(master: np.ndarray, cand: np.ndarray) -> tuple[np.ndarray, dict]:
    """The master warped onto the candidate's geometry (dense optical flow), and a report."""
    h, w = cand.shape[:2]
    scale = min(1.0, FLOW_MAX_SIDE / max(h, w))
    size = (max(1, round(w * scale)), max(1, round(h * scale)))
    gc = cv2.resize(_luma(cand), size, interpolation=cv2.INTER_AREA).astype(np.uint8)
    gm = cv2.resize(_luma(master), size, interpolation=cv2.INTER_AREA).astype(np.uint8)
    dis = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_MEDIUM)
    flow = dis.calc(gc, gm, None)  # for each candidate pixel: where it is in the master
    flow = cv2.resize(flow, (w, h), interpolation=cv2.INTER_LINEAR) / scale
    mag = np.linalg.norm(flow, axis=2)
    flow[mag > FLOW_MAX_PX] = 0  # not followed: such pixels fail the agreement test instead
    xs, ys = np.meshgrid(np.arange(w, dtype=np.float32), np.arange(h, dtype=np.float32))
    warped = cv2.remap(master, xs + flow[..., 0], ys + flow[..., 1], cv2.INTER_CUBIC, borderMode=cv2.BORDER_REFLECT)
    return np.clip(warped, 0, 255).astype(np.float32), {
        "median_shift_px": round(float(np.median(mag)), 2), "p95_shift_px": round(float(np.percentile(mag, 95)), 2)}


def restore(
    master: np.ndarray, cand: np.ndarray, region: np.ndarray, exclude: np.ndarray | None = None, seed: int = 0
) -> tuple[np.ndarray, np.ndarray, dict]:
    """master, cand: float32 RGB on the same grid. region: bool editable pixels. exclude: 0..1 weight of pixels
    that must not be restored (the refreshed face). Returns (image, restored weight 0..1, report)."""
    zero = np.zeros(cand.shape[:2], np.float32)
    master, flow_rep = align(master, cand)
    lm, lc = cv2.GaussianBlur(master, (0, 0), LOW_SIGMA), cv2.GaussianBlur(cand, (0, 0), LOW_SIGMA)
    de_pre = np.linalg.norm(_lab(lm) - _lab(lc), axis=2)
    pre = (de_pre < FIT_MAX_DE) & region
    if exclude is not None:
        pre &= exclude < 0.1
    if pre.mean() < FIT_MIN_SHARE:
        return cand, zero, {"applied": False, "reason": "too_different", "agree_share": round(float(pre.mean()), 3)}
    coef = fit_grade(lc, lm, pre.astype(np.float32), seed)
    if coef is None:
        return cand, zero, {"applied": False, "reason": "too_few_samples"}
    grade_w = (1 - _smooth(de_pre, *GRADE_DE)) * region
    if exclude is not None:
        grade_w = grade_w * (1 - np.clip(exclude, 0, 1))
    graded = apply_grade(cand, coef, cv2.GaussianBlur(grade_w.astype(np.float32), (0, 0), 3.0))
    w = agreement(master, graded) * region
    if exclude is not None:
        w *= 1 - np.clip(exclude, 0, 1)
    # how much softer the candidate is than the photograph, measured where both show the same thing
    ym, yg = _luma(master), _luma(graded)
    hm = ym - cv2.GaussianBlur(ym, (0, 0), DETAIL_SIGMA)
    hg = yg - cv2.GaussianBlur(yg, (0, 0), DETAIL_SIGMA)
    sure = w > 0.8
    gain = 0.0
    if sure.sum() > 1000:
        ratio = float(hm[sure].std() / (hg[sure].std() + 1e-6))
        gain = float(np.clip(ratio - 1.0, 0.0, DETAIL_MAX_GAIN))
    sharp = graded
    if gain > 0.02:
        detail = graded - cv2.GaussianBlur(graded, (0, 0), DETAIL_SIGMA)
        sharp = np.clip(graded + gain * detail, 0, 255)
    out = w[..., None] * master + (1 - w[..., None]) * sharp
    sat = lambda rgb, m: float(np.hypot(*_lab(rgb)[..., 1:].transpose(2, 0, 1))[m].mean())  # noqa: E731
    report = {
        "applied": True,
        "alignment": flow_rep,
        "restored_share": round(float(w.mean()), 3),
        "detail_gain": round(gain, 2),
        "chroma_master": round(sat(master, pre), 2),
        "chroma_before": round(sat(cand, pre), 2),
        "chroma_after": round(sat(graded, pre), 2),
    }
    return out.astype(np.float32), w.astype(np.float32), report
