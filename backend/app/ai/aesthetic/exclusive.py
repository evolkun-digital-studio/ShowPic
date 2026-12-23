"""EXCLUSIVE V1: ShowPic's first signature look. Deterministic post-generation finishing, never a regeneration.

Pipeline (sRGB float in [0, 1]):

    raw candidate ──► base correction (adaptive exposure, white balance from neutral SCENE pixels)
                 ├──► environment grade: filmic tone curve (lifted blacks, highlight roll-off), restrained
                 │    saturation (skin protected), warm-highlight / cool-shadow split tone, vignette, optional bloom
                 └──► garment grade: same exposure and a softer tone curve only (no WB, saturation or split tone)
                 ──► blend by the feathered garment mask ──► luminance sharpening ──► seeded film grain
                 ──► garment colour guard (pulls the garment back towards raw if its colours moved too far)

Garment protection is measured, not assumed: for each of the garment's dominant raw colours (share >= 10%) the mean
Lab of exactly those pixels is compared before/after with the QA's lighting-tolerant distance (qa.weighted_delta_e:
lightness counts 0.35x, so exposure is allowed, hue/chroma drift - cream->yellow, blue->teal - is not). If the worst
cluster exceeds AESTHETIC_MAX_GARMENT_DELTA_E the garment layer is bisected back towards the raw pixels.

Reproducible from: input sha256 + PRESET_VERSION + PROCESSING_VERSION + params_hash(params) + mask version. Grain is
seeded from the input hash, so the same candidate always yields byte-identical output.
"""

from __future__ import annotations

import hashlib
import io
import json
import math
import time
from dataclasses import asdict, dataclass, replace

import cv2
import numpy as np
from PIL import Image

from app.ai import imaging
from app.ai.qa import weighted_delta_e

PRESET = "exclusive"
PRESET_VERSION = "exclusive-v1"
PROCESSING_VERSION = "aesthetic-engine-v1"
INSTAGRAM_SIZE = (1080, 1350)  # 4:5 portrait feed


@dataclass(frozen=True)
class ExclusiveParams:
    exposure_target: float = 0.44  # target median encoded luma
    exposure_strength: float = 0.5  # 0 = none, 1 = hit the target exactly
    exposure_min: float = 0.85
    exposure_max: float = 1.20
    wb_strength: float = 0.5
    wb_max_gain: float = 0.05
    contrast: float = 0.16  # smoothstep S-curve mix
    shadow_lift: float = 0.03
    black_fade: float = 0.022
    shoulder: float = 0.82  # highlight roll-off begins here
    saturation: float = 0.90  # environment
    skin_saturation: float = 0.97
    split_tone: float = 0.018
    vignette: float = 0.12
    bloom: float = 0.0  # optional restrained halation; off in V1 default
    sharpen_amount: float = 0.30
    sharpen_sigma: float = 1.0
    grain: float = 0.012
    garment_tone_strength: float = 0.5  # fraction of the environment tone curve applied to the garment
    garment_vignette: float = 0.5
    feather: float = 0.010  # mask feather sigma as a fraction of image width


DEFAULT = ExclusiveParams()


def params_hash(params: ExclusiveParams) -> str:
    return hashlib.sha256(json.dumps(asdict(params), sort_keys=True).encode()).hexdigest()[:12]


def identity(input_sha256: str, params: ExclusiveParams = DEFAULT, mask_version: str = "cloth-seg-v1") -> dict:
    return {"preset": PRESET, "preset_version": PRESET_VERSION, "processing_version": PROCESSING_VERSION,
            "params_hash": params_hash(params), "input_sha256": input_sha256, "mask_version": mask_version}


# ---------------------------------------------------------------- colour helpers
def _to_linear(x):
    return np.where(x <= 0.04045, x / 12.92, ((x + 0.055) / 1.055) ** 2.4)


def _to_srgb(x):
    x = np.clip(x, 0, None)
    return np.where(x <= 0.0031308, x * 12.92, 1.055 * np.power(x, 1 / 2.4) - 0.055)


def _luma(rgb):  # Rec.709 weights on encoded values (perceptual enough for grading masks)
    return rgb @ np.array([0.2126, 0.7152, 0.0722], dtype=np.float32)


def skin_map(rgb: np.ndarray) -> np.ndarray:
    """Soft skin likelihood from the classic YCrCb box (all skin tones fall in a Cr/Cb band; brightness free)."""
    u8 = (np.clip(rgb, 0, 1) * 255).astype(np.uint8)
    ycc = cv2.cvtColor(u8, cv2.COLOR_RGB2YCrCb).astype(np.float32)
    cr, cb = ycc[..., 1], ycc[..., 2]
    m = ((cr > 135) & (cr < 180) & (cb > 85) & (cb < 135)).astype(np.float32)
    return cv2.GaussianBlur(m, (0, 0), 2.0)


# ---------------------------------------------------------------- grading stages
def exposure_gain(rgb: np.ndarray, p: ExclusiveParams) -> float:
    med = float(np.median(_luma(rgb)))
    if med <= 1e-3:
        return 1.0
    return float(np.clip((p.exposure_target / med) ** p.exposure_strength, p.exposure_min, p.exposure_max))


def white_balance_gains(rgb: np.ndarray, env_weight: np.ndarray, p: ExclusiveParams) -> np.ndarray:
    """Per-channel linear gains from near-neutral SCENE pixels (garment and skin excluded). Capped and half-strength:
    a refinement, not a re-light. Returns ones when the scene has too few neutral pixels to judge."""
    if p.wb_strength <= 0:
        return np.ones(3, np.float32)
    step = max(1, int(math.sqrt(rgb.shape[0] * rgb.shape[1] / 60000)))
    px = rgb[::step, ::step].reshape(-1, 3)
    w = env_weight[::step, ::step].reshape(-1)
    lab = imaging.rgb_to_lab_array(px * 255)
    neutral = (np.hypot(lab[:, 1], lab[:, 2]) < 10) & (lab[:, 0] > 25) & (lab[:, 0] < 92) & (w > 0.9)
    if neutral.mean() < 0.02:
        return np.ones(3, np.float32)
    mean = _to_linear(px[neutral]).mean(0)
    gains = mean.mean() / np.clip(mean, 1e-4, None)
    gains = 1 + p.wb_strength * (gains - 1)
    return np.clip(gains, 1 - p.wb_max_gain, 1 + p.wb_max_gain).astype(np.float32)


def tone_curve(y: np.ndarray, p: ExclusiveParams, strength: float = 1.0) -> np.ndarray:
    """Filmic luma curve: S-curve contrast, shadow lift, highlight shoulder, black fade. strength scales it."""
    x = np.clip(y, 0, 1)
    s = x * x * (3 - 2 * x)
    out = x + p.contrast * (s - x)
    out = out + p.shadow_lift * (1 - x) ** 4
    sh = p.shoulder
    over = out > sh
    out = np.where(over, sh + (1 - sh) * np.tanh((out - sh) / (1 - sh)), out)
    out = p.black_fade + (1 - p.black_fade) * out
    return x + strength * (out - x)


def _apply_luma(rgb: np.ndarray, new_y: np.ndarray) -> np.ndarray:
    """Change luma while keeping chroma: add the luma delta to every channel (no hue shift, unlike ratio scaling)."""
    return rgb + (new_y - _luma(rgb))[..., None]


def vignette_map(h: int, w: int, amount: float) -> np.ndarray:
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    r = np.hypot((xx - w / 2) / (w / 2), (yy - h / 2) / (h / 2)) / math.sqrt(2)
    return 1 - amount * np.clip((r - 0.35) / 0.65, 0, 1) ** 2


def grain_field(shape: tuple[int, int], seed: int) -> np.ndarray:
    rng = np.random.default_rng(seed)
    g = rng.standard_normal(shape).astype(np.float32)
    return cv2.GaussianBlur(g, (0, 0), 0.7) * 1.6  # soft, film-like clumps; re-scaled to ~unit variance


def grade(rgb: np.ndarray, p: ExclusiveParams, *, garment: bool, wb: np.ndarray, gain: float,
          skin: np.ndarray) -> np.ndarray:
    """One grading pass. garment=True is the constrained pass (exposure + softer tone only)."""
    out = _to_srgb(_to_linear(rgb) * (gain ** 2.2) * (np.ones(3, np.float32) if garment else wb))
    y = _luma(out)
    out = _apply_luma(out, tone_curve(y, p, p.garment_tone_strength if garment else 1.0))
    if not garment:
        y = _luma(out)[..., None]
        sat = p.saturation + (p.skin_saturation - p.saturation) * skin[..., None]
        out = y + sat * (out - y)
        tone = p.split_tone * (1 - skin[..., None])
        out = out + tone * (y - 0.5) * np.array([1.0, 0.15, -1.0], np.float32)
        if p.bloom > 0:
            hi = np.clip((out - 0.8) / 0.2, 0, 1)
            blur = cv2.GaussianBlur(hi, (0, 0), max(2.0, out.shape[1] * 0.01))
            out = 1 - (1 - out) * (1 - p.bloom * blur * np.array([1.0, 0.85, 0.75], np.float32))
    return out


# ---------------------------------------------------------------- garment colour measurement
def garment_colour_shift(raw: np.ndarray, out: np.ndarray, core: np.ndarray) -> dict:
    """Worst per-dominant-colour shift of the garment (same pixels before/after). raw/out float sRGB [0,1]."""
    idx = np.flatnonzero(core.reshape(-1))
    if len(idx) < 50:
        return {"clusters": [], "max_weighted_delta_e": 0.0, "max_delta_e76": 0.0, "max_hue_shift_deg": 0.0}
    idx = idx[:: max(1, len(idx) // 40000)]
    rp = raw.reshape(-1, 3)[idx]
    op = np.clip(out.reshape(-1, 3)[idx], 0, 1)
    tile = Image.fromarray((rp * 255).astype(np.uint8).reshape(-1, 1, 3))
    labels = np.asarray(tile.quantize(colors=3, method=Image.Quantize.MEDIANCUT)).reshape(-1)
    clusters = []
    for c in np.unique(labels):
        sel = labels == c
        share = float(sel.mean())
        if share < 0.10:
            continue
        a = imaging.rgb_to_lab_array(rp[sel] * 255).mean(0)
        b = imaging.rgb_to_lab_array(op[sel] * 255).mean(0)
        hue_shift = 0.0
        if math.hypot(a[1], a[2]) > 8 and math.hypot(b[1], b[2]) > 8:
            d = math.degrees(math.atan2(b[2], b[1]) - math.atan2(a[2], a[1]))
            hue_shift = abs((d + 180) % 360 - 180)
        clusters.append({"share": round(share, 3), "raw_lab": [round(float(v), 2) for v in a],
                         "out_lab": [round(float(v), 2) for v in b],
                         "weighted_delta_e": round(weighted_delta_e(a, b), 3),
                         "delta_e76": round(float(np.linalg.norm(a - b)), 3), "hue_shift_deg": round(hue_shift, 2)})
    return {
        "clusters": clusters,
        "max_weighted_delta_e": max((c["weighted_delta_e"] for c in clusters), default=0.0),
        "max_delta_e76": max((c["delta_e76"] for c in clusters), default=0.0),
        "max_hue_shift_deg": max((c["hue_shift_deg"] for c in clusters), default=0.0),
    }


# ---------------------------------------------------------------- entry point
def finish(
    image: Image.Image,
    garment_mask: np.ndarray | None,
    *,
    input_sha256: str,
    params: ExclusiveParams = DEFAULT,
    max_garment_delta_e: float = 3.0,
    protect: bool = True,
) -> tuple[Image.Image, dict]:
    """Returns (finished RGB image, report). garment_mask: bool at any resolution.

    Modes: "garment_aware" (mask given: creative scene grade + constrained garment grade); "safe_global" (no reliable
    mask: the constrained grade everywhere, so nothing that shifts hue touches an unlocated garment); "unprotected"
    (protect=False, experiments only: creative grade everywhere, shift still measured inside the mask)."""
    started = time.perf_counter()
    raw = np.asarray(image.convert("RGB"), dtype=np.float32) / 255.0
    h, w = raw.shape[:2]
    has_mask = garment_mask is not None and bool(garment_mask.any())
    if has_mask:
        m = cv2.resize(garment_mask.astype(np.float32), (w, h), interpolation=cv2.INTER_LINEAR)
        core = cv2.erode((m > 0.5).astype(np.uint8), np.ones((5, 5), np.uint8), iterations=2).astype(bool)
    if not protect:
        mode = "unprotected"
        alpha = np.zeros((h, w), np.float32)
        core = core if has_mask else np.zeros((h, w), bool)
    elif has_mask:
        mode = "garment_aware"
        alpha = np.clip(cv2.GaussianBlur(m, (0, 0), max(1.0, params.feather * w)), 0, 1)
    else:
        mode = "safe_global"
        alpha, core = np.ones((h, w), np.float32), np.ones((h, w), bool)
    skin = skin_map(raw) * (1 - alpha)
    gain = exposure_gain(raw, params)
    wb = white_balance_gains(raw, (1 - alpha) * (1 - skin), params)

    env = grade(raw, params, garment=False, wb=wb, gain=gain, skin=skin)
    gar = grade(raw, params, garment=True, wb=wb, gain=gain, skin=skin)

    vig = vignette_map(h, w, params.vignette)
    vig_g = vignette_map(h, w, params.vignette * params.garment_vignette)
    seed = int(hashlib.sha256(f"{input_sha256}:{PRESET_VERSION}:{params_hash(params)}".encode()).hexdigest()[:8], 16)
    grain = grain_field((h, w), seed)

    def compose(t: float) -> np.ndarray:
        """t in [0, 1]: how much of the garment grade survives (1 = full, 0 = raw garment pixels)."""
        g = raw + t * (gar * vig_g[..., None] - raw)
        out = env * vig[..., None] * (1 - alpha[..., None]) + g * alpha[..., None]
        y = _luma(out)
        detail = y - cv2.GaussianBlur(y, (0, 0), params.sharpen_sigma)
        out = out + (params.sharpen_amount * detail)[..., None]
        y = np.clip(_luma(out), 0, 1)
        out = out + (params.grain * grain * 4 * y * (1 - y))[..., None]  # zero-mean, strongest in midtones
        return np.clip(out, 0, 1)

    out = compose(1.0)
    shift = garment_colour_shift(raw, out, core)
    before_guard = shift["max_weighted_delta_e"]
    strength = 1.0
    if before_guard > max_garment_delta_e:
        lo, hi = 0.0, 1.0
        for _ in range(8):
            mid = (lo + hi) / 2
            if garment_colour_shift(raw, compose(mid), core)["max_weighted_delta_e"] > max_garment_delta_e:
                hi = mid
            else:
                lo = mid
        strength = lo
        out = compose(strength)
        shift = garment_colour_shift(raw, out, core)
    result = Image.fromarray((out * 255 + 0.5).astype(np.uint8))
    report = {
        **identity(input_sha256, params),
        "mode": mode,
        "params": asdict(params),
        "exposure_gain": round(gain, 4),
        "white_balance_gains": [round(float(v), 4) for v in wb],
        "garment_protected": mode == "garment_aware",
        "garment_mask_coverage": round(float(alpha.mean()), 4),
        "garment_grade_strength": round(strength, 4),
        "garment_shift_before_guard": before_guard,
        "garment_shift": shift,
        "max_garment_delta_e": max_garment_delta_e,
        "within_limit": shift["max_weighted_delta_e"] <= max_garment_delta_e + 1e-6,
        "processing_ms": int((time.perf_counter() - started) * 1000),
    }
    return result, report


def instagram_portrait(image: Image.Image, garment_mask: np.ndarray | None, size=INSTAGRAM_SIZE) -> Image.Image:
    """4:5 crop that keeps the garment inside the frame (centred on it when the crop must cut), then resize."""
    w, h = image.size
    target = size[0] / size[1]
    if w / h > target:  # too wide: crop width
        cw, ch = int(round(h * target)), h
    else:
        cw, ch = w, int(round(w / target))
    cx, cy = w / 2, h / 2
    if garment_mask is not None and garment_mask.any():
        ys, xs = np.nonzero(garment_mask)
        sy, sx = h / garment_mask.shape[0], w / garment_mask.shape[1]
        cx, cy = (xs.min() + xs.max()) / 2 * sx, (ys.min() + ys.max()) / 2 * sy
    x0 = int(np.clip(cx - cw / 2, 0, w - cw))
    y0 = int(np.clip(cy - ch / 2, 0, h - ch))
    return image.crop((x0, y0, x0 + cw, y0 + ch)).resize(size, Image.LANCZOS)


def encode_jpeg(image: Image.Image, quality: int = 92) -> bytes:
    buf = io.BytesIO()
    image.save(buf, format="JPEG", quality=quality, subsampling=0, optimize=True)  # no EXIF: nothing to leak
    return buf.getvalue()


def with_params(**changes) -> ExclusiveParams:
    return replace(DEFAULT, **changes)
