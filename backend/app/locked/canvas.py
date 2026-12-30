"""Fit the library master onto a provider canvas and map the result back, never stretching or reframing.

The image provider only renders a few fixed sizes. The master is scaled uniformly to fit inside the chosen size
and centred; the bands left over are padding. The provider's image is cropped back to exactly the master's area
and scaled uniformly to the master's dimensions, so the result has the master's framing, aspect ratio and pixel
grid. Padding is never part of the output: an edit that "extends the scene" into it is thrown away.
"""

from dataclasses import dataclass
from typing import Literal

from PIL import Image

PROVIDER_SIZES = ((1024, 1024), (1024, 1536), (1536, 1024))
PAD_COLOUR = (128, 128, 128)

# "native" canvas (settings.locked_canvas): the master is sent at its own pixel size, padded to the next multiple of
# NATIVE_MULTIPLE, so nothing is scaled on the way to the provider or back. The standard sizes cap the render at
# 1024 px wide: a 1440x1920 master is rendered at 1024x1365 and scaled back up 1.41x (audit 2026-12-28: about a third
# of the photograph's finest detail does not survive that). The OpenAI SDK documents arbitrary WIDTHxHEIGHT sizes
# (multiples of 16, aspect 1:3..3:1, experimental above 2560x1440) for gpt-image-2 / 2.5; that the configured model
# accepts them is NOT verified here - native is opt-in until one authorised call confirms it.
NATIVE_MULTIPLE = 16
NATIVE_MAX_PIXELS = 2560 * 1440  # above this the provider calls sizes experimental: fall back to standard
CanvasMode = Literal["standard", "native"]


@dataclass(frozen=True)
class Placement:
    master_size: tuple[int, int]  # (w, h) of the library master
    canvas_size: tuple[int, int]  # (w, h) sent to and expected from the provider
    box: tuple[int, int, int, int]  # where the master sits on the canvas: left, top, right, bottom

    @property
    def size_str(self) -> str:
        return f"{self.canvas_size[0]}x{self.canvas_size[1]}"


def best_size(master_size: tuple[int, int]) -> tuple[int, int]:
    """The provider size whose aspect ratio is closest to the master's (least padding)."""
    w, h = master_size
    aspect = w / h
    return min(PROVIDER_SIZES, key=lambda s: abs(s[0] / s[1] - aspect))


def native_size(master_size: tuple[int, int]) -> tuple[int, int] | None:
    """The smallest provider size that holds the master unscaled, or None when the provider would not accept it."""
    w, h = master_size
    cw = -(-w // NATIVE_MULTIPLE) * NATIVE_MULTIPLE
    ch = -(-h // NATIVE_MULTIPLE) * NATIVE_MULTIPLE
    if cw * ch > NATIVE_MAX_PIXELS or not (1 / 3 <= cw / ch <= 3):
        return None
    return cw, ch


def place(master_size: tuple[int, int], mode: CanvasMode = "standard") -> Placement:
    """Where the master sits on the provider canvas. native: unscaled when the standard canvas would shrink it (a
    master smaller than the standard canvas is rendered larger and scaled down there, which loses nothing) and
    native_size allows it; otherwise standard."""
    w, h = master_size
    sw, sh = best_size(master_size)
    shrinks = min(sw / w, sh / h) < 1
    native = native_size(master_size) if mode == "native" and shrinks else None
    if native is not None:
        cw, ch = native
        left, top = (cw - w) // 2, (ch - h) // 2
        return Placement(master_size, native, (left, top, left + w, top + h))
    cw, ch = best_size(master_size)
    scale = min(cw / w, ch / h)
    pw, ph = max(1, round(w * scale)), max(1, round(h * scale))
    left, top = (cw - pw) // 2, (ch - ph) // 2
    return Placement(master_size, (cw, ch), (left, top, left + pw, top + ph))


def to_canvas(master: Image.Image, p: Placement, *, fill=PAD_COLOUR) -> Image.Image:
    """The master as sent to the provider: uniformly scaled into p.box on a padded canvas of p.canvas_size."""
    mode = master.mode
    canvas = Image.new(mode, p.canvas_size, fill if mode != "L" else 0)
    left, top, right, bottom = p.box
    canvas.paste(master.resize((right - left, bottom - top), Image.Resampling.LANCZOS), (left, top))
    return canvas


def from_canvas(result: Image.Image, p: Placement) -> Image.Image:
    """The provider's image mapped back onto the master grid: crop the master's box, scale to master size.

    A result of a different size than requested is first scaled to the canvas size (uniformly when the aspect
    matches; the provider only returns the requested sizes, so a mismatch in aspect is a provider error and is
    refused rather than stretched)."""
    if result.size != p.canvas_size:
        rw, rh = result.size
        cw, ch = p.canvas_size
        if abs(rw / rh - cw / ch) > 0.01:
            raise ValueError(f"provider returned {rw}x{rh} for a {cw}x{ch} canvas: refusing to stretch it")
        result = result.resize(p.canvas_size, Image.Resampling.LANCZOS)
    return result.crop(p.box).resize(p.master_size, Image.Resampling.LANCZOS)
