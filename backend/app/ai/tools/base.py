"""Job definitions shared by the HTTP API and the worker."""

import uuid
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.ai import imaging, prompts, qa
from app.ai.prompts import MAX_CUSTOM_PROMPT
from app.ai.providers.base import GenerationRequest, GenerationResult
from app.core.config import settings
from app.core.errors import AppError
from app.identity import MODEL_IDENTITY_REFERENCE, MODES, REFERENCE_LOCKED

LEGACY_FIELDS = ("references", "reference_note", "model_ref_mode")
REFERENCE_MODE_REMOVED = (
    "Reference photos are no longer supported: every shoot is now styled from the ShowPic editorial library"
)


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


class ReferenceOut(BaseModel):
    """Read-only: reference photos stored on shoots made before the style library replaced them."""

    key: str
    role: str
    url: str | None


class TryParams(Params):
    preset_id: uuid.UUID
    brand_model_id: uuid.UUID | None = None
    priority: Literal["realtime", "batch"] = "realtime"
    # realistic = our prompt + look options; custom = the brand's scene text. Both are styled from the library.
    prompt_mode: Literal["realistic", "custom"] = "realistic"
    custom_prompt: str | None = Field(default=None, max_length=MAX_CUSTOM_PROMPT)
    look: Look = Look()
    consent_confirmed: bool = False
    # Guided flow: a library photo id sets the scene ("none" = use the preset's own scene, no library photo;
    # unset = the worker picks one). camera / light override the angle and light; "auto" leaves them as they are.
    style_id: str | None = Field(default=None, max_length=100)
    camera: Literal[tuple(prompts.CAMERA_ANGLES)] = "auto"  # type: ignore[valid-type]
    light: Literal[tuple(prompts.LIGHTS)] = "auto"  # type: ignore[valid-type]
    # How closely the library photo is followed (prompts module docstring). match: its photography is copied and
    # camera / light are ignored; loose: the reference is mood only and camera / light win. Stored shoots without
    # it are treated as loose, so they regenerate exactly as before.
    style_strength: Literal[prompts.STYLE_STRENGTHS] = prompts.DEFAULT_STYLE_STRENGTH  # type: ignore[valid-type]
    # Under match: the library photo's hair, grooming, accessories, footwear and other garments win over the look's
    # picks. Never the face or the person (region, skin tone, age, gender, body). Missing (older shoots) = off.
    copy_look: bool = False
    # Reference-locked (app.locked): the chosen library photograph is edited and only the garment changes. The
    # person, pose, background, camera and light all come from that photo, so every customisation field below is
    # reset to its neutral default here, whatever the client sent, and the worker never reads them. Missing
    # (every shoot made before it) = the legacy path, unchanged.
    reference_locked: bool = False
    # Which /shoot workflow this is. REFERENCE_LOCKED is the same as reference_locked = true;
    # MODEL_IDENTITY_REFERENCE (app.identity) puts the selected model into the library photo. Missing = the older
    # requests, unchanged. The two fields are left out of stored params when unused (stored_params).
    generation_mode: Literal[MODES] | None = None  # type: ignore[valid-type]
    model_identity_id: uuid.UUID | None = None
    auto_styling: bool = False
    styling_color: Literal['black', 'white', 'cream', 'grey', 'navy', 'blue', 'brown', 'beige', 'olive',
                          'green', 'red', 'pink', 'purple', 'yellow', 'orange', 'silver', 'gold'] | None = None

    def stored_params(self, **kwargs) -> dict:
        unused = {k for k in ("generation_mode", "model_identity_id", "styling_color") if getattr(self, k) is None}
        if not self.auto_styling:
            unused.add('auto_styling')
        return self.model_dump(mode="json", exclude={*kwargs.pop("exclude", ()), *unused}, **kwargs)

    @model_validator(mode="after")
    def _lock_to_reference(self):
        if self.styling_color and not self.auto_styling:
            raise AppError('styling_disabled', 'Enable automatic styling to choose a supporting colour.', 409)
        if self.auto_styling and (self.reference_locked or self.generation_mode is not None
                                 or self.style_id != 'none' or self.prompt_mode != 'realistic'):
            raise AppError('styling_preservation_required',
                           'Automatic styling is currently available only for an unreferenced studio shoot.', 409)
        if self.generation_mode == MODEL_IDENTITY_REFERENCE:
            if self.reference_locked:
                raise AppError("mode_conflict", "Choose one generation mode", 422)
            if self.model_identity_id is None:
                raise AppError("model_required", "Choose a model", 422)
        elif self.model_identity_id is not None:
            raise AppError("mode_conflict", "A model can only be chosen in the model shoot", 422)
        if self.generation_mode == REFERENCE_LOCKED:
            self.reference_locked = True
        if not self.reference_locked and self.generation_mode is None:
            return self
        if self.style_id in (None, "none"):
            raise AppError("reference_required", "Choose a library photo", 422)
        if self.brand_model_id is not None:
            raise AppError("brand_model_not_allowed", "The library photo sets the model: no brand model", 422)
        if self.prompt_mode != "realistic" or (self.custom_prompt or "").strip():
            raise AppError("custom_prompt_not_allowed", "The library photo sets the scene: no custom text", 422)
        self.look = Look()
        self.camera = "auto"
        self.light = "auto"
        self.copy_look = False
        self.style_strength = prompts.DEFAULT_STYLE_STRENGTH
        self.custom_prompt = None
        return self

    @field_validator("style_id")
    @classmethod
    def _known_style(cls, v):
        from app.ai import style_library

        if v is not None and v != "none" and style_library.get_entry(v) is None:
            raise ValueError("unknown style library entry")
        return v

    @model_validator(mode="before")
    @classmethod
    def _no_reference_mode(cls, data):
        """Old clients may still send reference mode: a clear 400 instead of a generic validation error.
        AppError is not a ValueError, so pydantic lets it through to the API's error handler."""
        if isinstance(data, dict):
            if data.get("prompt_mode") == "reference" or data.get("references") or data.get("reference_note"):
                raise AppError("reference_mode_removed", REFERENCE_MODE_REMOVED, 400)
            # empty leftovers from old clients, and model_ref_mode (only meant something with model references)
            data = {k: v for k, v in data.items() if k not in LEGACY_FIELDS}
        return data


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
    # Set by the worker when the tool uses a style library photo: {"guide", "entry", "image": 1-based index}
    style = None

    def wants_style(self, params) -> bool:
        """True when no preset option was chosen and the style library supplies the pose or scene."""
        return False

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
                *self.style_lines(),
                prompts.FIDELITY_RULES,
                *prompts.realism_rules(styled=bool(self.style)),  # a style reference sets the grade itself
                "PRESERVE: " + self.preserve,
            ]
        )

    def style_lines(self) -> list[str]:
        if not self.style:
            return []
        return [
            f"Image {self.style['image']} is the STYLE REFERENCE.",
            prompts.STYLE_REFERENCE_RULE,
            "STYLE GUIDE: " + self.style["guide"],
        ]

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
                nonce=output.attempt_nonce,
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
