from functools import lru_cache
from threading import Lock
from typing import Annotated, Literal, Protocol

import numpy as np
from PIL import Image, ImageColor, ImageFilter
from pydantic import Field, model_validator

from app.ai import imaging
from app.ai.providers.base import PermanentProviderError
from app.core.config import settings

from .base import Params, PhotoParams, Tool

_cutout_lock = Lock()

Hex = Annotated[str, Field(pattern="^#[A-Fa-f0-9]{6}$")]


class Colour(Tool):
    name, label = "colour_changer", "Colour changer"
    local = accepts_garment = True
    max_images = 1
    preserve = "Fabric texture, shading, folds, logos and everything outside the mask."

    class Params(PhotoParams):
        target_hex: Hex
        colour_name: str | None = Field(None, max_length=60)
        item: Literal["product", "top", "bottom", "full_outfit"]

    def process(self, image, p):
        import cv2

        masks = imaging._cloth_seg_session().predict(image)
        indices = {"top": [0], "bottom": [1], "full_outfit": [0, 1, 2], "product": [0, 1, 2]}[p.item]
        if p.item == "product" and getattr(self, "category", None) in imaging.CATEGORY_REGION:
            region = imaging.CATEGORY_REGION[self.category]
            indices = [imaging.CLOTH_MASK_INDEX[region]]
        mask = np.maximum.reduce([np.asarray(masks[i].resize(image.size)) for i in indices]) > 127
        if mask.mean() < 0.005 and p.item == "product":
            mask = np.asarray(Image.fromarray(imaging.Apparel_mask(image)).resize(image.size))
        if mask.mean() < 0.005:
            raise PermanentProviderError("No matching clothing detected. Choose another item or photo.")
        rgb = np.array(image)
        lab = cv2.cvtColor(rgb, cv2.COLOR_RGB2LAB).astype(float)
        base = np.median(lab[mask], axis=0)
        target = cv2.cvtColor(np.uint8([[ImageColor.getrgb(p.target_hex)]]), cv2.COLOR_RGB2LAB)[0, 0].astype(float)
        # Protect contrasting graphics. Retain luminance variation and fine fabric detail.
        self.mask = mask & (np.linalg.norm(lab[:, :, 1:] - base[1:], axis=2) < 32) & (abs(lab[:, :, 0] - base[0]) < 95)
        lab[self.mask] += target - base
        rgb[self.mask] = cv2.cvtColor(lab.clip(0, 255).astype("uint8"), cv2.COLOR_LAB2RGB)[self.mask]
        return Image.fromarray(rgb)

    def qa(self, shoot, image, p):
        pixels = np.asarray(image)[self.mask]
        if not len(pixels):
            return {"score": 0}
        actual = imaging.rgb_to_lab(np.median(pixels, axis=0))
        target = imaging.rgb_to_lab(ImageColor.getrgb(p.target_hex))
        distance = float(np.linalg.norm(np.subtract(actual[1:], target[1:])))
        return {"score": float(distance <= 12), "ab_distance": distance}


@lru_cache(maxsize=2)
def session(name):
    from rembg import new_session

    if name == "isnet-general-use":
        from onnxruntime import SessionOptions
        from rembg.sessions.dis_general_use import DisSession

        opts = SessionOptions()
        opts.enable_cpu_mem_arena = False
        opts.enable_mem_pattern = False
        opts.intra_op_num_threads = 2
        return DisSession(name, opts)
    return new_session(name)


class Background(Tool):
    name, label = "remove_background", "Remove background"
    local = accepts_garment = True
    max_images = 1
    credits_per_image = settings.remove_bg_credits

    class Params(Params):
        subject: Literal["person", "product"]
        background: Literal["transparent", "white", "solid_hex", "soft_shadow_white"]
        solid_hex: Hex | None = None

        @model_validator(mode="after")
        def colour(self):
            if self.background == "solid_hex" and not self.solid_hex:
                raise ValueError("Choose a background colour")
            return self

    def process(self, image, p):
        from rembg import remove

        model = "u2net_human_seg" if p.subject == "person" else "isnet-general-use"
        # Bound matting memory and avoid concurrent full-resolution ISNet passes in threaded workers.
        preview = image.copy()
        preview.thumbnail((768, 768))
        with _cutout_lock:
            matte = remove(preview, session=session(model), alpha_matting=True, alpha_matting_erode_size=4)
        cut = image.convert("RGBA")
        cut.putalpha(matte.getchannel("A").resize(image.size, Image.Resampling.LANCZOS))
        self.alpha = cut.getchannel("A").filter(ImageFilter.GaussianBlur(0.7))
        cut.putalpha(self.alpha)
        if p.background == "transparent":
            return cut
        bg = Image.new("RGB", image.size, p.solid_hex if p.background == "solid_hex" else "white")
        if p.background == "soft_shadow_white":
            shadow = self.alpha.filter(ImageFilter.GaussianBlur(image.width * 0.02)).point(lambda a: a * 0.23)
            bg.paste("black", (0, image.height // 80, image.width, image.height + image.height // 80), shadow)
        bg.paste(cut, (0, 0), self.alpha)
        return bg

    def qa(self, shoot, image, p):
        coverage = float((np.asarray(self.alpha) > 127).mean())
        return {"score": float(0.01 < coverage < 0.99), "mask_coverage": coverage}


Level = Literal["off", "low", "medium"]


class Enhancer(Protocol):
    def enhance(self, image: Image.Image, params) -> Image.Image: ...


def resize(image, size):
    import cv2

    return Image.fromarray(cv2.resize(np.asarray(image), size, interpolation=cv2.INTER_LANCZOS4))


class LocalEnhancer:
    def enhance(self, image, p):
        import cv2

        rgb = np.array(image)
        if p.denoise != "off":
            h = 4 if p.denoise == "low" else 8
            rgb = cv2.fastNlMeansDenoisingColored(rgb, None, h, h)
        if p.fix_lighting:
            lab = cv2.cvtColor(rgb, cv2.COLOR_RGB2LAB)
            lab[:, :, 0] = cv2.createCLAHE(clipLimit=1.5).apply(lab[:, :, 0])
            rgb = cv2.cvtColor(lab, cv2.COLOR_LAB2RGB)
        result = resize(Image.fromarray(rgb), output_size(image, p))
        if p.sharpen != "off":
            result = result.filter(ImageFilter.UnsharpMask(1, 60 if p.sharpen == "low" else 110))
        return result


def output_size(image, p):
    factor = min(int(p.upscale[0]), 4096 / max(image.size))
    return tuple(max(1, round(n * factor)) for n in image.size)


class Enhance(Tool):
    name, label = "enhance_image", "Enhance image"
    local = settings.enhancer == "local"
    max_images = 1
    preserve = "All image content, identity, framing, colours and detail."
    enhancer: Enhancer = LocalEnhancer()

    class Params(PhotoParams):
        upscale: Literal["1x", "2x", "4x"]
        denoise: Level = "off"
        sharpen: Level = "off"
        fix_lighting: bool = False

    def instruction(self, shoot, p):
        return (
            f"Do not change any content, only improve clarity. Denoise {p.denoise}, sharpen {p.sharpen}, "
            f"fix lighting: {p.fix_lighting}."
        )

    def process(self, image, p):
        return self.enhancer.enhance(image, p)

    def run(self, shoot, output, params):
        png, result = super().run(shoot, output, params)
        if not self.local:
            size = output_size(imaging.load(self.png), params)
            result.image_png = imaging.to_png(resize(imaging.load(png), size))
        return result.image_png, result

    def qa(self, shoot, image, p):
        from skimage.metrics import structural_similarity

        source = imaging.load(self.png)
        source.thumbnail((512, 512))
        size = tuple(max(7, d) for d in source.size)
        score = structural_similarity(np.asarray(source.resize(size)), np.asarray(image.resize(size)), channel_axis=2)
        return {"score": float(score >= 0.9), "ssim": float(score)}
