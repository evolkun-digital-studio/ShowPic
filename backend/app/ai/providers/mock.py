"""Mock provider: no API key, no cost. Composes the real Apparel onto a studio backdrop so the whole
pipeline (QA, keep, redo, credits) can be exercised locally. Every 5th nonce shifts the hue on purpose,
so you can watch QA catch a colour error and retry."""

import io
import random
import time

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from app.ai import imaging
from app.ai.providers.base import GenerationRequest, GenerationResult, ImageProvider, OnPartial

BACKDROPS = {"studio": (236, 234, 230), "lifestyle": (205, 214, 200), "flatlay": (245, 240, 232)}


class MockProvider(ImageProvider):
    name = "mock"

    def generate_stream(self, req: GenerationRequest, on_partial: OnPartial) -> GenerationResult:
        """Streams req.partial_images blurred, smaller frames of the final image (like a render resolving)."""
        start = time.perf_counter()
        result = self.generate(req)
        if req.partial_images > 0:
            final = imaging.load(result.image_png)
            for i in range(req.partial_images):
                blur = 12 * (req.partial_images - i)
                frame = final.reduce(2).filter(ImageFilter.GaussianBlur(blur))
                if result.first_partial_ms is None:
                    result.first_partial_ms = int((time.perf_counter() - start) * 1000)
                on_partial(i, imaging.to_png(frame))
        return result

    def generate(self, req: GenerationRequest) -> GenerationResult:
        start = time.perf_counter()
        rng = random.Random(req.nonce)
        time.sleep(rng.uniform(0.5, 1.5))
        w, h = (int(v) for v in req.size.split("x"))
        if req.base_png is not None:
            return self._edit_base(req, rng, start, (w, h))
        bg = BACKDROPS.get(req.preset_kind, BACKDROPS["studio"])
        canvas = Image.new("RGB", (w, h), bg)
        draw = ImageDraw.Draw(canvas)
        for y in range(h):  # soft floor gradient
            shade = int(18 * y / h)
            draw.line([(0, y), (w, y)], fill=tuple(max(0, c - shade) for c in bg))

        Apparel = imaging.load(req.Apparel_png)
        mask = imaging.Apparel_mask(Apparel)
        alpha = Image.fromarray((mask * 255).astype(np.uint8)).resize(Apparel.size).filter(ImageFilter.GaussianBlur(2))
        if req.nonce % 5 == 0:
            Apparel = _shift_hue(Apparel, 0.18)  # deliberate error for QA to catch
        scale = min(w * 0.7 / Apparel.width, h * 0.7 / Apparel.height)
        size = (int(Apparel.width * scale), int(Apparel.height * scale))
        Apparel, alpha = Apparel.resize(size), alpha.resize(size)
        jitter = rng.randint(-w // 20, w // 20)
        canvas.paste(Apparel, ((w - size[0]) // 2 + jitter, (h - size[1]) // 2), alpha)
        draw.text((24, 24), f"MOCK - {req.preset_kind} - nonce {req.nonce}", fill=(90, 90, 90))

        return GenerationResult(
            image_png=imaging.to_png(canvas),
            provider=self.name,
            model="mock-1",
            latency_ms=int((time.perf_counter() - start) * 1000),
            meta={"nonce": req.nonce},
        )

    def _edit_base(self, req: GenerationRequest, rng: random.Random, start: float, size) -> GenerationResult:
        """Reference-locked mock: the base image with the editable area dressed in the garment's own fabric, ending a
        little inside the mask like a garment drawn whole. Like a real model it also disturbs pixels outside the
        edit area (a faint global tint), so the compositor's protection is actually exercised."""
        base = imaging.load(req.base_png).resize(size)
        tinted = Image.blend(base, Image.new("RGB", size, (255, 0, 0)), 0.03)
        garment = imaging.load(req.Apparel_png)
        w, h = size
        if req.mask_png is not None:
            with Image.open(io.BytesIO(req.mask_png)) as m:
                area = Image.eval(m.convert("RGBA").getchannel("A").resize(size), lambda a: 255 - a)
        else:
            area = Image.new("L", size, 0)
            area.paste(255, (int(w * 0.3), int(h * 0.3), int(w * 0.7), int(h * 0.7)))
        inset = 2 * (max(size) // 220) + 1
        area = area.filter(ImageFilter.MinFilter(inset)).filter(ImageFilter.GaussianBlur(1.5))
        gw, gh = garment.size  # a swatch from the garment's chest, repeated
        swatch = garment.crop((int(gw * 0.36), int(gh * 0.36), int(gw * 0.46), int(gh * 0.44)))
        fabric = Image.new("RGB", size)
        for y in range(0, h, swatch.height):
            for x in range(0, w, swatch.width):
                fabric.paste(swatch, (x, y))
        return GenerationResult(
            image_png=imaging.to_png(Image.composite(fabric, tinted, area)),
            provider=self.name,
            model="mock-1",
            latency_ms=int((time.perf_counter() - start) * 1000),
            meta={"nonce": req.nonce, "edited_base": True},
        )


def _shift_hue(img: Image.Image, amount: float) -> Image.Image:
    hsv = np.asarray(img.convert("HSV"), dtype=np.uint16).copy()
    hsv[..., 0] = (hsv[..., 0] + int(amount * 255)) % 256
    hsv[..., 1] = np.maximum(hsv[..., 1], 60)  # make sure greys visibly change too
    return Image.fromarray(hsv.astype(np.uint8), mode="HSV").convert("RGB")
