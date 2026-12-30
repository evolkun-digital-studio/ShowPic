"""Download renditions of a kept output.

The stored output (`outputs.image_key`) is the lossless master: a PNG at the library photograph's full size, sRGB
tagged (app.locked.composite / the provider's PNG). Downloads come from it:

- PNG (default): the master itself, metadata-stripped by the cleaner. Lossless, pixel-identical.
- JPEG (on request): ONE lossy encode of the master at its full size - never from another JPEG/WebP (no generation
  loss) and never resized. Quality 95 with 4:4:4 chroma: at the default 4:2:0 a JPEG halves colour resolution,
  which shows first at the edges of coloured logos, prints and stitching.
"""

import io

from PIL import Image

from app.ai import colour

EXPORT_JPEG_QUALITY = 95
EXPORT_JPEG_SUBSAMPLING = 0  # Pillow: 0 = 4:4:4 (no chroma subsampling), 2 = 4:2:0
LOSSLESS_FORMATS = frozenset({"PNG"})


class NotLossless(ValueError):
    """The JPEG export was asked for from an image that is already lossy."""


def jpeg_export(master: bytes) -> bytes:
    """The lossless master as a high-quality JPEG: same pixel size, sRGB tagged, no other metadata."""
    with Image.open(io.BytesIO(master)) as src:
        if src.format not in LOSSLESS_FORMATS:
            raise NotLossless(f"JPEG export needs the lossless master, got {src.format}")
        img = colour.to_srgb(src)
    if img.mode != "RGB":  # outputs are opaque; a stray alpha channel is flattened onto white, not dropped to black
        base = Image.new("RGB", img.size, (255, 255, 255))
        base.paste(img, mask=img.getchannel("A") if "A" in img.getbands() else None)
        img = base
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=EXPORT_JPEG_QUALITY, subsampling=EXPORT_JPEG_SUBSAMPLING, optimize=True,
             icc_profile=colour.srgb_icc())  # fmt: skip
    return buf.getvalue()
