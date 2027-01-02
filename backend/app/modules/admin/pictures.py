"""Pictures an administrator uploads for a screen: which file, and how it is cropped (focal point and zoom)."""

import io
import uuid
from typing import Annotated

from PIL import Image, ImageOps
from pydantic import AfterValidator, BaseModel, ConfigDict, Field

MAX_SIDE = 2000  # px: sharp on a high-density screen at half a card's width, still quick to load
BUILT_IN = ("default", "none")


def _picture_id(value: str) -> str:
    return value if value in BUILT_IN else str(uuid.UUID(value))


class Picture(BaseModel):
    """`image` is "default" (bundled with the web app), "none", or the id of an upload."""

    model_config = ConfigDict(extra="forbid")
    image: Annotated[str, AfterValidator(_picture_id)]
    focus_x: float = Field(ge=0, le=100)
    focus_y: float = Field(ge=0, le=100)
    zoom: float = Field(ge=1, le=3)


def prepare(data: bytes) -> bytes:
    """Upright, at most MAX_SIDE, WebP, without the camera's metadata (it can hold a location)."""
    with Image.open(io.BytesIO(data)) as source:
        image = ImageOps.exif_transpose(source)
        image.thumbnail((MAX_SIDE, MAX_SIDE), Image.Resampling.LANCZOS)
        if image.mode in ("RGBA", "LA", "PA") or "transparency" in image.info:
            image = image.convert("RGBA")
            white = Image.new("RGBA", image.size, "white")
            image = Image.alpha_composite(white, image)
        out = io.BytesIO()
        image.convert("RGB").save(out, "WEBP", quality=84, method=5)
        return out.getvalue()
