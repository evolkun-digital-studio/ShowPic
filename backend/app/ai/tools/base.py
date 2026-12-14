"""Job definitions shared by the HTTP API and the worker."""

import uuid
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.ai import imaging, prompts, qa
from app.ai.prompts import MAX_CUSTOM_PROMPT, MAX_REFERENCE_NOTE
from app.ai.providers.base import GenerationRequest, GenerationResult
from app.core.config import settings
from app.core.errors import AppError

ReferenceRole = Literal["model", "outfit", "pose"]
MAX_REFS_TOTAL = 6


class Params(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Look(Params):
    style: Literal[tuple(prompts.STYLES)] = "auto"  # type: ignore[valid-type]
    region: Literal[tuple(prompts.REGIONS)] = "any"  # type: ignore[valid-type]
    skin_tone: Literal[tuple(prompts.SKIN_TONES)] = "any"  # type: ignore[valid-type]
    gender: Literal[tuple(prompts.GENDERS)] = "any"  # type: ignore[valid-type]
    age: Literal[tuple(prompts.AGES)] = "any"  # type: ignore[valid-type]
    body_type: Literal[tuple(prompts.BODY_TYPES)] = "any"  # type: ignore[valid-type]
    hair: Literal[tuple(prompts.HAIR)] = "any"  # type: ignore[valid-type]
    extras: list[Literal[tuple(prompts.FACE_EXTRAS)]] = Field(  # type: ignore[valid-type]
        default_factory=list, max_length=prompts.MAX_EXTRAS
    )
    vary_model: bool = False


class ReferenceIn(Params):
    key: str = Field(min_length=1, max_length=500)
    role: ReferenceRole


class ReferenceOut(BaseModel):
    key: str
    role: str
    url: str | None


class TryParams(Params):
    preset_id: uuid.UUID
    brand_model_id: uuid.UUID | None = None
    priority: Literal["realtime", "batch"] = "realtime"
    # realistic = our prompt + look options; custom = the brand's scene text; reference = from reference images
    prompt_mode: Literal["realistic", "custom", "reference"] = "realistic"
    custom_prompt: str | None = Field(default=None, max_length=MAX_CUSTOM_PROMPT)
    look: Look = Look()  # realistic and custom only; ignored (stored as {}) in reference mode
    # Reference mode only: optional short instruction, e.g. "same vibe but in daylight" (stored in custom_prompt)
    reference_note: str | None = Field(default=None, max_length=MAX_REFERENCE_NOTE)
    # Reference mode only: photos uploaded via POST /v1/uploads/sign. See validate_references for the rules.
    references: list[ReferenceIn] = Field(default_factory=list, max_length=MAX_REFS_TOTAL)
    model_ref_mode: Literal["inspiration", "same_person"] = "inspiration"
    consent_confirmed: bool = False


class ShootIn(TryParams):
    Apparel_id: uuid.UUID
    num_images: int = Field(default=4, ge=1)


class PhotoParams(Params):
    consent_confirmed: bool = False
    real_person: bool = True


class Tool:
    position = 0
    category = None
    attributes = None
    text = ""
    png: bytes
    refs: list[bytes]
    credits_per_image = 1
    max_images = settings.max_images_per_shoot
    needs_garment = False
    needs_source_photo = True
    accepts_garment = False
    local = False
    reference = None

    def validate(self, shoot, params):
        if self.needs_garment and not shoot.Apparel_id:
            raise AppError("garment_required", "Choose a garment", 422)
        if self.needs_source_photo and not shoot.source_keys:
            raise AppError("source_required", "Choose a photo", 422)
        if (
            isinstance(params, PhotoParams)
            and shoot.preset_snapshot.get("uploaded")
            and params.real_person
            and not params.consent_confirmed
        ):
            raise AppError("consent_required", "Confirm the person's consent", 422)

    def prompt(self, shoot, params):
        return "\n".join(
            [
                self.instruction(shoot, params),
                "Use image 2 for back details." if shoot.preset_snapshot.get("back") else "",
                prompts.FIDELITY_RULES,
                prompts.REALISM_RULES,
                "PRESERVE: " + self.preserve,
            ]
        )

    def run(self, shoot, output, params):
        from app.workers.pipeline import _generate_with_fallback

        if self.local:
            png = imaging.to_png(self.process(imaging.load(self.png), params))
            result = GenerationResult(png, "local", self.name)
        else:
            self.text = self.prompt(shoot, params)
            req = GenerationRequest(
                prompt=self.text,
                Apparel_png=self.png,
                reference_pngs=self.refs,
                seed=output.seed,
                size=settings.image_size,
                quality=settings.image_quality,
                preset_kind=self.name,
            )
            result = _generate_with_fallback(shoot, req)
        return result.image_png, result

    def qa(self, shoot, output_img, params):
        src = imaging.load(self.png)
        return qa.score(
            {"colours": imaging.dominant_colours(src)},
            imaging.ab_signature(src),
            output_img.convert("RGB"),
            category=shoot.preset_snapshot.get("category"),
        )


class GarmentTool(Tool):
    needs_garment = True
    needs_source_photo = False
