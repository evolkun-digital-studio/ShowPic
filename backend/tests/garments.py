"""Synthetic garment product photos: a torso with sleeves of a given length on a plain background."""

import io

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

SLEEVE = {"short": 0.34, "full": 0.98}


def garment_image(sleeve: str = "full", colour=(20, 40, 120), size=(900, 1200), label: bool = False) -> Image.Image:
    w, h = size
    img = Image.new("RGB", size, (241, 241, 239))
    mask = Image.new("L", size, 0)
    d = ImageDraw.Draw(mask)
    top, bottom = 0.2 * h, 0.8 * h
    d.polygon([(0.4 * w, top), (0.6 * w, top), (0.7 * w, 0.25 * h), (0.68 * w, bottom), (0.32 * w, bottom),
               (0.3 * w, 0.25 * h)], fill=255)  # fmt: skip
    reach = SLEEVE.get(sleeve, 0)
    if reach:
        for s in (-1, 1):
            x0, y0 = w * (0.5 + s * 0.19), 0.25 * h
            x1, y1 = x0 + s * 0.23 * w * max(reach, 0.7), y0 + reach * (bottom - 0.24 * h)
            d.line([(x0, y0 + 0.03 * h), (x1, y1)], fill=255, width=int(0.115 * w))
    noise = np.random.default_rng(3).normal(0, 9, (h, w, 1))
    cloth = np.clip(np.array(colour, float)[None, None] + noise, 0, 255).astype(np.uint8)
    out = Image.composite(Image.fromarray(cloth), img, mask.filter(ImageFilter.GaussianBlur(1)))
    if label:
        ImageDraw.Draw(out).rectangle([0.46 * w, 0.225 * h, 0.54 * w, 0.247 * h], fill=(238, 236, 230))
    return out


def garment_photo(sleeve: str = "full", **kw) -> bytes:
    buf = io.BytesIO()
    garment_image(sleeve, **kw).save(buf, "JPEG", quality=94)
    return buf.getvalue()
