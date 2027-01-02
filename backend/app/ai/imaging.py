"""Deterministic image analysis used for input checks, Apparel reading and QA.

These are dependency-light baselines (Pillow + numpy). They are deliberately simple and swappable:
replace Apparel_mask() with a segmentation model and signature() with a learned embedding (DINOv2/CLIP)
when you have GPU budget. Everything downstream only depends on these function signatures.
"""

import io
import logging
import threading

import numpy as np
from PIL import Image, ImageOps

from app.ai import colour
from app.core.config import settings

log = logging.getLogger("imaging")

MAX_SIDE = 2048
SIGNATURE_BINS = 4  # 4x4x4 RGB histogram = 64-dim signature
AB_BINS = 8  # 8x8 a*b* histogram = 64-dim lightness-independent signature (fits the same Vector(64) columns)
AB_CENTRE_MAX = 56.0  # bin centres at -56, -40, ..., 56; colours beyond are clipped into the edge bins


def load(data: bytes, *, jpeg_decode_max_side: int | None = None) -> Image.Image:
    """Decoded, upright and in sRGB: an embedded ICC profile (Display P3, Adobe RGB, CMYK...) is applied, not
    dropped (app.ai.colour)."""
    img = Image.open(io.BytesIO(data))
    if jpeg_decode_max_side and img.format == "JPEG" and max(img.size) > jpeg_decode_max_side:
        scale = jpeg_decode_max_side / max(img.size)
        img.draft(None, tuple(max(1, round(side * scale)) for side in img.size))
    img = ImageOps.exif_transpose(img)
    return colour.to_srgb(img).convert("RGB")


def reencode(data: bytes) -> tuple[bytes, Image.Image]:
    """Re-encode every upload (strips metadata and anything hiding in the file) and cap its size. The pixels are
    converted to sRGB first and the PNG is tagged sRGB, so colour survives the metadata strip."""
    img = load(data)
    img.thumbnail((MAX_SIDE, MAX_SIDE), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True, icc_profile=colour.srgb_icc())
    return buf.getvalue(), img


PROVIDER_MIME = {"png": "image/png", "jpeg": "image/jpeg", "webp": "image/webp"}


def provider_image(data: bytes, max_side: int, fmt: str = "png") -> tuple[bytes, str]:
    """An input image as sent to the image provider: at most max_side px on its long side, encoded as fmt.
    A PNG already within max_side is returned unchanged (byte-identical to what was sent before)."""
    img = Image.open(io.BytesIO(data))
    icc = img.info.get("icc_profile")
    tagged_srgb = not icc or icc == colour.srgb_icc()
    if fmt == "png" and img.format == "PNG" and max(img.size) <= max_side and tagged_srgb:
        return data, PROVIDER_MIME["png"]
    img = load(data)
    img.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    icc = colour.srgb_icc()
    if fmt == "jpeg":
        img.save(buf, format="JPEG", quality=85, optimize=True, icc_profile=icc)
    elif fmt == "webp":
        img.save(buf, format="WEBP", quality=85, method=4, icc_profile=icc)
    else:
        img.save(buf, format="PNG", icc_profile=icc)
    return buf.getvalue(), PROVIDER_MIME[fmt]


def to_png(img: Image.Image) -> bytes:
    """img (already sRGB: decoded through load()) as a PNG tagged sRGB."""
    buf = io.BytesIO()
    img.save(buf, format="PNG", icc_profile=colour.srgb_icc())
    return buf.getvalue()


def input_quality(img: Image.Image) -> dict:
    """Resolution, sharpness (variance of Laplacian) and exposure.

    "issues" are hard problems that make accurate output impossible (the upload is rejected);
    "warnings" are soft problems: the upload is accepted but the user is told accuracy may be lower.
    Thresholds come from settings (input_min_side_*, input_blur_*)."""
    w, h = img.size
    gray = np.asarray(img.convert("L"), dtype=np.float32)
    lap = gray[1:-1, 1:-1] * -4 + gray[:-2, 1:-1] + gray[2:, 1:-1] + gray[1:-1, :-2] + gray[1:-1, 2:]
    sharpness = float(lap.var())
    brightness = float(gray.mean())
    clipped = float(((gray < 5) | (gray > 250)).mean())
    issues: list[str] = []
    warnings: list[str] = []
    short_side = min(w, h)
    if short_side < settings.input_min_side_hard:
        issues.append("too_small")
    elif short_side < settings.input_min_side_warn:
        warnings.append("low_resolution")
    if sharpness < settings.input_blur_hard:
        issues.append("very_blurry")
    elif sharpness < settings.input_blur_warn:
        warnings.append("blurry")
    if brightness < 50:
        warnings.append("too_dark")
    if brightness > 225:
        warnings.append("too_bright")
    if clipped > 0.35:
        warnings.append("clipped_exposure")
    return {
        "width": w,
        "height": h,
        "sharpness": round(sharpness, 1),
        "brightness": round(brightness, 1),
        "clipped_ratio": round(clipped, 3),
        "issues": issues,
        "warnings": warnings,
        "ok": not issues,
    }


def Apparel_mask(img: Image.Image) -> np.ndarray:
    """Baseline segmentation: pixels that differ from the border (background) colour.
    Works for product shots on plain backgrounds; swap for a segmentation model for lifestyle outputs."""
    arr = np.asarray(img.resize((256, int(256 * img.height / img.width))), dtype=np.float32)
    border = np.concatenate([arr[0], arr[-1], arr[:, 0], arr[:, -1]])
    bg = np.median(border, axis=0)
    dist = np.linalg.norm(arr - bg, axis=2)
    mask = dist > 40
    if mask.mean() < 0.05:  # nothing stands out: fall back to the centre region
        h, w = mask.shape
        mask[:] = False
        mask[h // 4 : 3 * h // 4, w // 4 : 3 * w // 4] = True
    return mask


def _masked_pixels(img: Image.Image, mask: np.ndarray | None = None) -> np.ndarray:
    mask = Apparel_mask(img) if mask is None else mask
    arr = np.asarray(img.resize((mask.shape[1], mask.shape[0])), dtype=np.float32)
    return arr[mask]


def dominant_colours(img: Image.Image, k: int = 3, mask: np.ndarray | None = None) -> list[dict]:
    px = _masked_pixels(img, mask).astype(np.uint8)
    if len(px) == 0:
        return []
    tile = Image.fromarray(px.reshape(-1, 1, 3))
    q = tile.quantize(colors=k, method=Image.Quantize.MEDIANCUT)
    palette = q.getpalette()[: k * 3]
    counts = sorted(q.getcolors(), reverse=True)
    total = sum(c for c, _ in counts)
    out = []
    for count, idx in counts:
        r, g, b = palette[idx * 3 : idx * 3 + 3]
        out.append({"hex": f"#{r:02x}{g:02x}{b:02x}", "share": round(count / total, 3), "lab": rgb_to_lab((r, g, b))})
    return out


def signature(img: Image.Image) -> list[float]:
    """64-dim normalised colour histogram of the Apparel region (stored in pgvector)."""
    px = _masked_pixels(img)
    bins = (px // (256 / SIGNATURE_BINS)).astype(int).clip(0, SIGNATURE_BINS - 1)
    idx = bins[:, 0] * SIGNATURE_BINS**2 + bins[:, 1] * SIGNATURE_BINS + bins[:, 2]
    hist = np.bincount(idx, minlength=SIGNATURE_BINS**3).astype(np.float32)
    norm = np.linalg.norm(hist)
    return (hist / norm if norm else hist).round(6).tolist()


def ab_signature(img: Image.Image, mask: np.ndarray | None = None) -> list[float]:
    """64-dim normalised histogram of the Apparel region on a*b* only (hue/chroma, no lightness), so the same
    Apparel under brighter or darker scene light gives a similar signature. Soft (bilinear) binning: neutral
    colours sit on the a=0/b=0 bin edge and would otherwise flip between bins."""
    px = _masked_pixels(img, mask)
    hist = np.zeros((AB_BINS, AB_BINS), dtype=np.float64)
    if len(px):
        lab = rgb_to_lab_array(px)
        step = 2 * AB_CENTRE_MAX / (AB_BINS - 1)
        pos = (np.clip(lab[:, 1:], -AB_CENTRE_MAX, AB_CENTRE_MAX) + AB_CENTRE_MAX) / step  # [0, AB_BINS-1]
        i0 = np.floor(pos).astype(int).clip(0, AB_BINS - 2)
        f = pos - i0
        for da, wa in ((0, 1 - f[:, 0]), (1, f[:, 0])):
            for db, wb in ((0, 1 - f[:, 1]), (1, f[:, 1])):
                np.add.at(hist, (i0[:, 0] + da, i0[:, 1] + db), wa * wb)
    hist = hist.ravel()
    norm = np.linalg.norm(hist)
    return (hist / norm if norm else hist).round(6).tolist()


# ---------------------------------------------------------------- colour grade (style match, qa.style_match)
LUMA_BINS = 32
GRADE_WIDTH = 256  # same working width as Apparel_mask / output_Apparel_mask, so their masks line up
MIN_REGION_PX = 200  # fewer masked pixels than this in a region: measure that region unmasked instead


def _grade_arrays(img: Image.Image, mask: np.ndarray | None) -> tuple[np.ndarray, np.ndarray]:
    """(Lab image H x W x 3 at the mask's size, boolean mask of the same size; all True when mask is None)."""
    if mask is None:
        size = (GRADE_WIDTH, max(1, int(GRADE_WIDTH * img.height / img.width)))
        mask = np.ones((size[1], size[0]), dtype=bool)
    else:
        size = (mask.shape[1], mask.shape[0])
    arr = np.asarray(img.convert("RGB").resize(size), dtype=np.float64)
    lab = rgb_to_lab_array(arr.reshape(-1, 3)).reshape(arr.shape)
    return lab, mask.astype(bool)


def luma_histogram(img: Image.Image, mask: np.ndarray | None = None) -> list[float]:
    """32-bin histogram of CIE L* (0-100) over the masked pixels, normalised to sum 1."""
    lab, m = _grade_arrays(img, mask)
    values = lab[..., 0][m]
    hist, _ = np.histogram(values, bins=LUMA_BINS, range=(0.0, 100.0))
    total = hist.sum()
    return (hist / total if total else hist.astype(np.float64)).round(6).tolist()


def grade_stats(img: Image.Image, mask: np.ndarray | None = None) -> dict:
    """The colour grade of the masked pixels, in CIE Lab units (L* 0-100, a*/b* roughly -100..100):
    black_point / white_point = 5th / 95th percentile L*; contrast = their difference; mean_saturation = mean
    chroma sqrt(a*^2 + b*^2); warmth_a / warmth_b = mean a* (+ magenta, - green) and b* (+ warm/yellow, - cool/blue);
    vignette_ratio = mean L* of the centre box / mean L* of the four corner boxes (> 1 = darker corners).
    Pass ~garment_mask to measure the scene without the garment."""
    lab, m = _grade_arrays(img, mask)
    pix = lab[m] if m.sum() >= MIN_REGION_PX else lab.reshape(-1, 3)  # mask nearly empty: whole frame
    L = pix[:, 0]
    p5, p95 = np.percentile(L, [5, 95])
    h, w = m.shape
    ch, cw = max(1, h // 5), max(1, w // 5)
    corners = np.zeros_like(m)
    for ys in (slice(0, ch), slice(h - ch, h)):
        for xs in (slice(0, cw), slice(w - cw, w)):
            corners[ys, xs] = True
    centre = np.zeros_like(m)
    centre[h // 4 : 3 * h // 4, w // 4 : 3 * w // 4] = True
    if (centre & m).sum() < MIN_REGION_PX // 4:  # the subject fills the centre: use the frame inside the corners
        centre = ~corners

    def region_mean(region: np.ndarray) -> float | None:
        sel = region & m  # never pixels outside the mask: that is what keeps the garment out of the grade
        return float(lab[..., 0][sel].mean()) if sel.sum() >= MIN_REGION_PX // 4 else None

    centre_l, corner_l = region_mean(centre), region_mean(corners)
    vignette = round(centre_l / corner_l, 3) if centre_l is not None and corner_l and corner_l > 1e-6 else None
    return {
        "black_point": round(float(p5), 2),
        "white_point": round(float(p95), 2),
        "contrast": round(float(p95 - p5), 2),
        "mean_saturation": round(float(np.hypot(pix[:, 1], pix[:, 2]).mean()), 2),
        "warmth_a": round(float(pix[:, 1].mean()), 2),
        "warmth_b": round(float(pix[:, 2].mean()), 2),
        "vignette_ratio": vignette,  # None when the masked frame has too little centre or corner left
    }


def rgb_to_lab_array(px: np.ndarray) -> np.ndarray:
    """Vectorised sRGB (N x 3, 0-255) -> CIE Lab (N x 3), same maths as rgb_to_lab()."""
    c = np.asarray(px, dtype=np.float64) / 255.0
    c = np.where(c > 0.04045, ((c + 0.055) / 1.055) ** 2.4, c / 12.92)
    m = np.array([[0.4124, 0.3576, 0.1805], [0.2126, 0.7152, 0.0722], [0.0193, 0.1192, 0.9505]])
    xyz = c @ m.T / np.array([0.95047, 1.0, 1.08883])
    f = np.where(xyz > 0.008856, np.cbrt(xyz), 7.787 * xyz + 16 / 116)
    return np.stack([116 * f[:, 1] - 16, 500 * (f[:, 0] - f[:, 1]), 200 * (f[:, 1] - f[:, 2])], axis=1)


def rgb_to_lab(rgb) -> list[float]:
    c = np.asarray(rgb, dtype=np.float64) / 255.0
    c = np.where(c > 0.04045, ((c + 0.055) / 1.055) ** 2.4, c / 12.92)
    m = np.array([[0.4124, 0.3576, 0.1805], [0.2126, 0.7152, 0.0722], [0.0193, 0.1192, 0.9505]])
    xyz = m @ c / np.array([0.95047, 1.0, 1.08883])
    f = np.where(xyz > 0.008856, np.cbrt(xyz), 7.787 * xyz + 16 / 116)
    lab = [116 * f[1] - 16, 500 * (f[0] - f[1]), 200 * (f[1] - f[2])]
    return [round(float(v), 2) for v in lab]


def delta_e(lab1, lab2) -> float:
    """CIE76 colour difference. ~2 is barely visible, >10 is clearly a different colour."""
    return float(np.linalg.norm(np.asarray(lab1) - np.asarray(lab2)))


def cosine(a, b) -> float:
    a, b = np.asarray(a, dtype=np.float32), np.asarray(b, dtype=np.float32)
    denom = np.linalg.norm(a) * np.linalg.norm(b)
    return float(a @ b / denom) if denom else 0.0


# ---------------------------------------------------------------- output Apparel segmentation (worker only)
# Generated images have real scenes behind the model, so the border-colour baseline above would measure the
# whole street. rembg's u2net_cloth_seg model separates upper-body, lower-body and full-body clothing.
# The model file is baked into the image at build time (U2NET_HOME); it is never downloaded at runtime.

CLOTH_MODEL = "u2net_cloth_seg"
CLOTH_MASK_INDEX = {"upper": 0, "lower": 1, "full": 2}  # order of the masks rembg's cloth session returns
CATEGORY_REGION = {
    "top": "upper",
    "shirt": "upper",
    "tshirt": "upper",
    "jacket": "upper",
    "coat": "upper",
    "knitwear": "upper",
    "other": "upper",
    "trousers": "lower",
    "jeans": "lower",
    "skirt": "lower",
    "dress": "full",
    "gown": "full",
    "lehenga": "full",
    "saree": "full",
}
MIN_MASK_COVERAGE = 0.02  # below this the model found no matching clothing: use the baseline mask

_cloth_session = None
_cloth_lock = threading.Lock()
# One segmentation at a time per process (settings.qa_segmentation_concurrency): each peaks at ~1.2 GB, and parallel
# runs contend for the same CPUs (measured 2026-12-23: 2 at once took longer than 2 in a row; 4 at once were OOM-killed)
_segment_slots = threading.BoundedSemaphore(max(1, settings.qa_segmentation_concurrency))


def _cloth_seg_session():
    """One shared ONNX session per process (the worker runs a thread pool; session.run is thread-safe)."""
    global _cloth_session
    if _cloth_session is None:
        with _cloth_lock:
            if _cloth_session is None:
                from onnxruntime import SessionOptions
                from rembg.sessions.u2net_cloth_seg import Unet2ClothSession

                # Avoid retaining large ONNX buffers between tools on the same worker.
                opts = SessionOptions()
                opts.enable_cpu_mem_arena = False
                opts.enable_mem_pattern = False
                opts.intra_op_num_threads = 2
                _cloth_session = Unet2ClothSession(CLOTH_MODEL, opts)
    return _cloth_session


def output_Apparel_mask(img: Image.Image, category: str | None) -> tuple[np.ndarray, str]:
    """Clothing mask of a GENERATED image for the Apparel's category, at the same 256-px width as
    Apparel_mask(). Returns (mask, source) where source is "cloth_seg" or "fallback".
    Plain sync code: called from the Celery worker only."""
    region = CATEGORY_REGION.get(category or "other", "upper")
    try:
        session = _cloth_seg_session()
        with _segment_slots:
            masks = session.predict(img.convert("RGB"))
        m = masks[CLOTH_MASK_INDEX[region]].resize((256, int(256 * img.height / img.width)))
        mask = np.asarray(m) > 127
        if mask.mean() >= MIN_MASK_COVERAGE:
            return mask, "cloth_seg"
    except Exception:  # model missing or broken: never fail QA because of it
        log.exception("cloth segmentation failed; using the baseline mask")
    return Apparel_mask(img), "fallback"
