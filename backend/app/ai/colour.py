"""Colour management: every decoded image is converted into sRGB, and every image we write is tagged sRGB.

Without this, an embedded ICC profile is silently dropped by `Image.convert("RGB")` and the raw numbers are read
as if they were sRGB. Phone photos are usually Display P3 and camera exports often Adobe RGB, so a garment
uploaded from an iPhone or Lightroom lost saturation and shifted hue before the provider ever saw it, and QA
compared against the shifted colour. Here the profile is applied once, on decode:

- RGB / RGBA with a non-sRGB profile (Display P3, Adobe RGB, ProPhoto, ...) -> sRGB, relative colorimetric with
  black-point compensation (the standard photographic intent; matrix profiles have no perceptual table anyway)
- CMYK with a profile -> sRGB through that profile; CMYK without one -> Pillow's naive conversion (logged)
- Grey with a grey profile -> sRGB
- no profile, or a profile that is sRGB already (by its colorants, not its name) -> left as is: untagged = sRGB

Written files carry a compact sRGB profile (`SRGB_ICC`) so Photoshop, Lightroom and print workflows do not assign
their own working space (Adobe RGB) to our numbers and oversaturate them. Browsers treat untagged as sRGB already;
the tag makes that explicit. The profile carries no personal data.
"""

import io
import logging
from functools import cache

import numpy as np
from PIL import Image, ImageCms

log = logging.getLogger("colour")

INTENT = ImageCms.Intent.RELATIVE_COLORIMETRIC
FLAGS = ImageCms.Flags.BLACKPOINTCOMPENSATION
# sRGB primaries (D50-adapted colorants, as stored in ICC v2/v4 matrix profiles) and the tolerance that still
# counts as sRGB (compact sRGB profiles such as "c2ci" round them slightly)
SRGB_COLORANTS = np.array(
    [[0.4361, 0.2225, 0.0139], [0.3851, 0.7169, 0.0971], [0.1431, 0.0606, 0.7141]], dtype=np.float64
)
SRGB_TOLERANCE = 0.004


@cache
def _srgb() -> ImageCms.ImageCmsProfile:
    return ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB"))


@cache
def srgb_icc() -> bytes:
    """The sRGB profile embedded in every PNG / JPEG we write."""
    return _srgb().tobytes()


def _colorants(profile: ImageCms.ImageCmsProfile) -> np.ndarray | None:
    p = profile.profile
    try:
        rows = [p.red_colorant[0], p.green_colorant[0], p.blue_colorant[0]]
    except (TypeError, IndexError, AttributeError):
        return None
    if any(r is None for r in rows):
        return None
    return np.array(rows, dtype=np.float64)


def describe(icc: bytes | None) -> str | None:
    """Human-readable profile name ("Display P3", "sRGB IEC61966-2.1"), or None."""
    if not icc:
        return None
    try:
        return ImageCms.getProfileDescription(ImageCms.ImageCmsProfile(io.BytesIO(icc))).strip() or None
    except (ImageCms.PyCMSError, OSError):
        return "unreadable"


def is_srgb(profile: ImageCms.ImageCmsProfile) -> bool:
    """True for an RGB profile whose primaries are sRGB's (whatever it is called)."""
    if profile.profile.xcolor_space.strip() != "RGB":
        return False
    c = _colorants(profile)
    if c is None:
        return "srgb" in (profile.profile.profile_description or "").lower()
    return bool(np.abs(c - SRGB_COLORANTS).max() <= SRGB_TOLERANCE)


def to_srgb(img: Image.Image) -> Image.Image:
    """img converted into sRGB using its embedded ICC profile, as RGB (or RGBA when it has transparency).
    An image without a profile is assumed to be sRGB (the web's and the camera-JPEG default)."""
    icc = img.info.get("icc_profile")
    has_alpha = img.mode in ("RGBA", "LA", "PA") or (img.mode == "P" and "transparency" in img.info)
    if icc:
        try:
            src = ImageCms.ImageCmsProfile(io.BytesIO(icc))
        except (ImageCms.PyCMSError, OSError):
            log.warning("unreadable ICC profile ignored (%d bytes)", len(icc))
            src = None
        if src is not None and not is_srgb(src):
            space = src.profile.xcolor_space.strip()
            alpha = img.convert("RGBA").getchannel("A") if has_alpha else None
            if space == "CMYK":
                base, out_mode = img.convert("CMYK"), "RGB"
            elif space == "GRAY":
                base, out_mode = img.convert("L"), "RGB"
            else:
                base, out_mode = img.convert("RGB"), "RGB"
            try:
                out = ImageCms.profileToProfile(base, src, _srgb(), renderingIntent=INTENT, outputMode=out_mode,
                                                flags=FLAGS)  # fmt: skip
            except ImageCms.PyCMSError as exc:
                log.warning("ICC conversion from %r failed (%s); colours read as sRGB", describe(icc), exc)
                out = base.convert("RGB")
            if alpha is not None:
                out = out.convert("RGBA")
                out.putalpha(alpha)
            return out
    elif img.mode == "CMYK":
        log.info("CMYK image without a profile: naive conversion, colours approximate")
    return img.convert("RGBA" if has_alpha else "RGB")
