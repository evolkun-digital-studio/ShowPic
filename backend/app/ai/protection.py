"""Protected renditions of generated images.

Browsers cannot block screenshots, so an image that has not been kept (paid for) is only ever sent to the browser as a
PREVIEW: small (PREVIEW_MAX_SIDE), JPEG, with a visible tiled watermark and an invisible forensic watermark that
names the output and the workspace owner. A capture of a preview is low quality, visibly marked and traceable.
Kept images get a clean DISPLAY copy (DISPLAY_MAX_SIDE, no watermark); full resolution stays behind the
metadata-cleaned download endpoint.

Forensic mark: invisible-watermark's "dwtDct" method (imwatermark.maxDct.EmbedMaxDct), 256 bits = output id (16 bytes)
+ owner user id (16 bytes), embedded in the luma channel. Two deliberate deviations from the package defaults:
  * the luma channel (scales=[28, 0, 0]) instead of chroma: chroma marks do not survive a 4:2:0 JPEG re-save, which
    is exactly what happens when a screenshot is shared;
  * encode() is overridden to work in float and to rebuild the DWT with the bands in the right order. The packaged
    encode() writes floats back into a uint8 YUV array (bright/dark pixels wrap around) and swaps the horizontal and
    vertical detail bands, which costs ~20 dB PSNR. The package's per-block embedding and decoding are used unchanged.
The package is imported without its __init__ (which imports torch for the unused rivaGan method); see _max_dct().

Decoding is soft: per-bit scores are correlated with the ids of known outputs, so a mark with some flipped bits
still matches (z-scores, see MATCH_Z). Heavy cropping, rotation, strong rescaling or heavy compression can destroy the
mark: tracing is evidence when it matches, never proof of absence.
"""

import importlib.util
import io
import logging
import uuid
from functools import cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

from app.ai import colour
from app.core.config import settings

log = logging.getLogger("protection")

ASSETS = Path(__file__).resolve().parent.parent / "assets"  # backend/app/assets
FONT_PATH = ASSETS / "fonts" / "DejaVuSans-Bold.ttf"  # bundled (Bitstream Vera licence): never a system font
LOGO_PATH = ASSETS / "showpic-logo.png"  # optional transparent PNG: tiled instead of WATERMARK_TEXT when present
# Bump when the look of previews changes: older previews are rebuilt lazily (on the next request) or by
# maintenance.build_previews. 1 = first release, 2 = SHOWPIC brand watermark, 1024 px, q80.
PREVIEW_VERSION = 3  # 3: the display copy keeps full chroma (4:4:4); older renditions are rebuilt on request
PREVIEW_QUALITY = 80
DISPLAY_QUALITY = 90
# JPEG chroma subsampling (Pillow: 2 = 4:2:0, 0 = 4:4:4). The display copy of a kept image is what the customer judges
# logos and prints by on screen, so it keeps full colour resolution; the watermarked preview stays 4:2:0 (small, and
# deliberately not the editorial asset).
PREVIEW_SUBSAMPLING = 2
DISPLAY_SUBSAMPLING = 0
GRID = (3, 4)  # watermark copies across x down
WATERMARK_ALPHA = round(255 * 0.28)
SHADOW_ALPHA = round(255 * 0.12)
BADGE_ALPHA = round(255 * 0.70)
PAYLOAD_BYTES = 32
PAYLOAD_BITS = PAYLOAD_BYTES * 8
LUMA_SCALE = 28  # embedding strength; ~46 dB PSNR, survives JPEG q70 + a q85 re-save (tests/test_previews)
MIN_PIXELS = 256 * 256  # the package refuses smaller images: too few blocks per bit
# Matching scores each half of the payload on its own: every output of a workspace shares the owner half, so only the
# output-id half tells them apart. Per half a random id scores N(0, 1); a clean mark ~10.7 (15 over all 256 bits).
MATCH_Z = 6.0  # output-id half: false match ~1e-9 per candidate and attempt
OWNER_Z = 3.0  # owner half must agree too: together ~1e-12 for an image that carries no mark


# ---------------------------------------------------------------- renditions
def _flatten(img: Image.Image) -> Image.Image:
    """RGB for JPEG. Transparent images (background removal) go on a light checkerboard so the cut-out stays visible."""
    if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
        rgba = img.convert("RGBA")
        board = Image.new("RGB", rgba.size, (255, 255, 255))
        d = ImageDraw.Draw(board)
        step = max(8, min(rgba.size) // 24)
        for y in range(0, rgba.height, step):
            for x in range((y // step) % 2 * step, rgba.width, step * 2):
                d.rectangle([x, y, x + step - 1, y + step - 1], fill=(226, 232, 240))
        board.paste(rgba, mask=rgba.getchannel("A"))
        return board
    return img.convert("RGB")


def _font(size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(FONT_PATH), size)


def tile_centers(w: int, h: int) -> list[tuple[int, int]]:
    """Centres of the GRID watermark copies (cols x rows), so tests can sample them."""
    cols, rows = GRID
    return [(round((i + 0.5) * w / cols), round((j + 0.5) * h / rows)) for j in range(rows) for i in range(cols)]


def _stamp(w: int) -> Image.Image:
    """One watermark copy, white at 28 %, rotated -30 deg (screen terms), on a transparent layer."""
    if LOGO_PATH.is_file():
        with Image.open(LOGO_PATH) as logo:
            mark = logo.convert("RGBA")
        mark.thumbnail((round(w * 0.30), round(w * 0.30)), Image.LANCZOS)
        white = Image.new("RGBA", mark.size, (255, 255, 255, 0))
        alpha = mark.getchannel("A").point(lambda a: a * WATERMARK_ALPHA // 255)
        white.putalpha(alpha)
        mark = white
    else:
        font = _font(max(14, round(w * 0.09)))
        text = settings.watermark_text or "SHOWPIC"
        left, top, right, bottom = font.getbbox(text)
        mark = Image.new("RGBA", (right - left + 4, bottom - top + 4), (255, 255, 255, 0))
        ImageDraw.Draw(mark).text((2 - left, 2 - top), text, font=font, fill=(255, 255, 255, WATERMARK_ALPHA))
    return mark.rotate(30, resample=Image.BICUBIC, expand=True)  # Pillow turns counter-clockwise


def visible_watermark(img: Image.Image) -> Image.Image:
    """SHOWPIC (or the logo) in a 3 x 4 diagonal grid, white 28 % over a soft 12 % dark shadow so it reads on light
    and dark photos, plus a "SHOWPIC · PREVIEW" pill in the bottom-right corner."""
    img = img.convert("RGB")
    w, h = img.size
    stamp = _stamp(w)
    pad = max(4, w // 100)
    marks = Image.new("RGBA", (w + 2 * stamp.width, h + 2 * stamp.height), (0, 0, 0, 0))
    for cx, cy in tile_centers(w, h):
        marks.alpha_composite(stamp, (stamp.width + cx - stamp.width // 2, stamp.height + cy - stamp.height // 2))
    marks = marks.crop((stamp.width, stamp.height, stamp.width + w, stamp.height + h))
    shadow = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    shadow.putalpha(marks.getchannel("A").point(lambda a: min(255, a * SHADOW_ALPHA // WATERMARK_ALPHA)))
    shadow = shadow.filter(ImageFilter.GaussianBlur(max(2, w // 220)))
    out = img.convert("RGBA")
    out.alpha_composite(shadow, (max(1, w // 400), max(1, w // 400)))
    out.alpha_composite(marks)

    badge = f"{settings.watermark_text or 'SHOWPIC'} · PREVIEW"
    font = _font(max(11, round(w * 0.028)))
    lx0, ly0, lx1, ly1 = font.getbbox(badge)
    bw, bh = lx1 - lx0 + pad * 4, ly1 - ly0 + pad * 2
    margin = max(8, w // 40)
    x0, y0 = w - bw - margin, h - bh - margin
    pill = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(pill)
    d.rounded_rectangle([x0, y0, x0 + bw, y0 + bh], radius=bh // 2, fill=(12, 12, 14, BADGE_ALPHA))
    d.text((x0 + pad * 2 - lx0, y0 + pad - ly0), badge, font=font, fill=(255, 255, 255, 255))
    out.alpha_composite(pill)
    return out.convert("RGB")


def _jpeg(img: Image.Image, quality: int, subsampling: int) -> bytes:
    buf = io.BytesIO()
    # Pillow writes no EXIF/XMP unless asked; the sRGB tag is colour data, not personal metadata
    img.save(buf, "JPEG", quality=quality, subsampling=subsampling, optimize=True, icc_profile=colour.srgb_icc())
    return buf.getvalue()


def payload(output_id: uuid.UUID, owner_id: uuid.UUID) -> bytes:
    return output_id.bytes + owner_id.bytes


def render_preview(raw: bytes, *, mark: bytes | None) -> bytes:
    """PREVIEW: <= PREVIEW_MAX_SIDE, visible (PREVIEW_WATERMARK) and forensic (FORENSIC_WATERMARK) marks, JPEG q80."""
    with Image.open(io.BytesIO(raw)) as src:
        img = _flatten(colour.to_srgb(ImageOps.exif_transpose(src)))
    img.thumbnail((settings.preview_max_side, settings.preview_max_side), Image.LANCZOS)
    if settings.preview_watermark:
        img = visible_watermark(img)
    if settings.forensic_watermark and mark is not None:
        if img.width * img.height >= MIN_PIXELS:
            img = embed(img, mark)
        else:
            log.warning("preview %sx%s too small for a forensic watermark", img.width, img.height)
    return _jpeg(img, PREVIEW_QUALITY, PREVIEW_SUBSAMPLING)


def render_display(raw: bytes) -> tuple[bytes, str, str]:
    """Clean on-screen copy of a kept image: <= DISPLAY_MAX_SIDE (downscaled only, never enlarged), metadata-free,
    JPEG q90 4:4:4. PNG when it has transparency."""
    with Image.open(io.BytesIO(raw)) as src:
        img = colour.to_srgb(ImageOps.exif_transpose(src))
    img.thumbnail((settings.display_max_side, settings.display_max_side), Image.LANCZOS)
    if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
        buf = io.BytesIO()
        img.convert("RGBA").save(buf, "PNG", optimize=True, icc_profile=colour.srgb_icc())
        return buf.getvalue(), "image/png", ".png"
    return _jpeg(img.convert("RGB"), DISPLAY_QUALITY, DISPLAY_SUBSAMPLING), "image/jpeg", ".jpg"


# ---------------------------------------------------------------- forensic watermark (invisible-watermark dwtDct)
@cache
def _max_dct():
    """imwatermark.maxDct.EmbedMaxDct without running imwatermark/__init__.py (it imports torch for rivaGan)."""
    import cv2
    import pywt

    spec = importlib.util.find_spec("imwatermark")  # locates the package without executing it
    if spec is None or not spec.submodule_search_locations:
        raise RuntimeError("invisible-watermark is not installed (pip install --no-deps -r requirements-nodeps.txt)")
    path = Path(next(iter(spec.submodule_search_locations))) / "maxDct.py"
    mod_spec = importlib.util.spec_from_file_location("imwatermark_maxdct", path)
    module = importlib.util.module_from_spec(mod_spec)
    mod_spec.loader.exec_module(module)

    class EmbedLuma(module.EmbedMaxDct):
        def encode(self, bgr):
            row, col = bgr.shape[0] // 4 * 4, bgr.shape[1] // 4 * 4
            yuv = cv2.cvtColor(bgr.astype(np.float32), cv2.COLOR_BGR2YUV)
            for channel in range(2):
                if self._scales[channel] <= 0:
                    continue
                ca, (h, v, d) = pywt.dwt2(yuv[:row, :col, channel], "haar")
                self.encode_frame(ca, self._scales[channel])
                yuv[:row, :col, channel] = pywt.idwt2((ca, (h, v, d)), "haar")
            return cv2.cvtColor(yuv, cv2.COLOR_YUV2BGR)

        def scores(self, bgr) -> np.ndarray:
            """Per-bit mean score in [0, 1] (the package's decode() before it thresholds them)."""
            row, col = bgr.shape[0] // 4 * 4, bgr.shape[1] // 4 * 4
            yuv = cv2.cvtColor(bgr.astype(np.float32), cv2.COLOR_BGR2YUV)
            per_bit = [[] for _ in range(self._wmLen)]
            for channel in range(2):
                if self._scales[channel] <= 0:
                    continue
                ca, _ = pywt.dwt2(yuv[:row, :col, channel], "haar")
                per_bit = self.decode_frame(ca, self._scales[channel], per_bit)
            return np.array([np.mean(s) if s else 0.5 for s in per_bit], dtype=np.float64)

    return EmbedLuma


def _bgr(img: Image.Image) -> np.ndarray:
    return np.asarray(img.convert("RGB"))[:, :, ::-1]


def embed(img: Image.Image, mark: bytes) -> Image.Image:
    if len(mark) != PAYLOAD_BYTES:
        raise ValueError(f"forensic payload must be {PAYLOAD_BYTES} bytes")
    bits = [int(b) for b in np.unpackbits(np.frombuffer(mark, dtype=np.uint8))]
    encoder = _max_dct()(bits, wmLen=PAYLOAD_BITS, scales=[LUMA_SCALE, 0, 0], block=4)
    bgr = encoder.encode(_bgr(img))
    return Image.fromarray(np.clip(np.rint(bgr[:, :, ::-1]), 0, 255).astype(np.uint8))


def _unit(v: np.ndarray) -> np.ndarray:
    centred = v - v.mean()
    norm = np.linalg.norm(centred)
    return centred / norm if norm > 0 else centred


def soft_bits(img: Image.Image) -> tuple[np.ndarray, np.ndarray]:
    """Per-bit evidence (positive = bit 1) for the output-id half and the owner half, each zero-mean and unit-length:
    the dot product with a candidate's +-1 bits is that candidate's z-score."""
    raw = _max_dct()(wmLen=PAYLOAD_BITS, scales=[LUMA_SCALE, 0, 0], block=4).scores(_bgr(img))
    half = PAYLOAD_BITS // 2
    return _unit(raw[:half]), _unit(raw[half:])


def candidate_signs(payloads: list[bytes]) -> np.ndarray:
    """(N, 256) matrix of +-1 for the given 32-byte payloads."""
    if not payloads:
        return np.zeros((0, PAYLOAD_BITS))
    bits = np.unpackbits(np.frombuffer(b"".join(payloads), dtype=np.uint8)).reshape(len(payloads), PAYLOAD_BITS)
    return bits.astype(np.float64) * 2 - 1


def load_upload(data: bytes) -> Image.Image:
    with Image.open(io.BytesIO(data)) as src:
        return _flatten(ImageOps.exif_transpose(src))


def _aspect_gap(a: tuple[int, int], b: tuple[int, int]) -> float:
    return abs(a[0] / a[1] - b[0] / b[1]) / (b[0] / b[1])


def _shifted(img: Image.Image, dx: int, dy: int) -> Image.Image:
    """Same size, content moved by (dx, dy): realigns a capture cropped a few pixels off the 8 px block grid."""
    out = Image.new("RGB", img.size)
    out.paste(img, (dx, dy))
    return out


def trace(img: Image.Image, groups: dict[tuple[int, int], tuple[np.ndarray, list]], *, max_aspect_gap: float = 0.04):
    """Find the output a capture came from. groups: preview size -> (+-1 candidate matrix, candidate rows).

    The block -> bit mapping depends on the exact image size, so the capture is resized to every known preview size
    with (nearly) its aspect ratio, first as is, then with small alignment shifts. Returns (row, z) or None."""
    sizes = sorted(
        (s for s in groups if _aspect_gap(img.size, s) <= max_aspect_gap), key=lambda s: _aspect_gap(img.size, s)
    )
    best = (None, 0.0)
    shifts = [(0, 0)] + [(dx, dy) for dy in range(-3, 4) for dx in range(-3, 4) if dx or dy]
    for shift in shifts:
        for size in sizes:
            signs, rows = groups[size]
            if not rows:
                continue
            sized = img if img.size == size else img.resize(size, Image.LANCZOS)
            ev_output, ev_owner = soft_bits(_shifted(sized, *shift) if shift != (0, 0) else sized)
            half = PAYLOAD_BITS // 2
            z = np.where(signs[:, half:] @ ev_owner >= OWNER_Z, signs[:, :half] @ ev_output, -np.inf)
            i = int(np.argmax(z))
            if z[i] > best[1]:
                best = (rows[i], float(z[i]))
            if best[1] >= MATCH_Z:
                return best
    return best if best[1] >= MATCH_Z else None
