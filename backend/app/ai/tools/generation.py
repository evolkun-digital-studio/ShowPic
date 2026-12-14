import uuid
from typing import Literal

from pydantic import Field, model_validator

from app.ai import prompts
from app.core.errors import AppError
from app.scripts.seed import PRESETS

from .base import GarmentTool, Look, Params, PhotoParams, Tool, TryParams


class TryOn(GarmentTool):
    name, label = "ai_model_tryon", "AI model try-on"
    Params = TryParams
    preserve = "Exact garment, construction, print, logos and colours."


class Dress(GarmentTool):
    name, label = "dress_tryon", "Dress & gown try-on"
    credits_per_image = 2
    preserve = (
        "Hem length, train, slit, neckline, sleeves, embellishment, sequins and embroidery placement, "
        "sheer and layered fabric, drape and flow."
    )

    class Params(Params):
        length: Literal["mini", "midi", "maxi", "floor", "with_train"]
        occasion: Literal["evening", "wedding", "red_carpet", "cocktail", "festive", "studio"]
        look: Look = Look()

    def validate(self, shoot, params):
        super().validate(shoot, params)
        if shoot.preset_snapshot["category"] not in {"dress", "gown", "lehenga", "saree", "skirt", "other"}:
            raise AppError("invalid_category", "Choose a dress, gown, lehenga, saree, skirt or other", 422)

    def instruction(self, shoot, p):
        look = prompts._resolve_look(p.look.model_dump(), self.position)
        return (
            f"Full-body fashion photo, feet visible, {p.length} dress, {p.occasion}. "
            + prompts._model_line(look)
            + prompts._styling_line(p.look.style)
        )


class Pose(Tool):
    name, label = "change_pose", "Change pose"
    reference = "pose_reference_key"
    preserve = "Same person (face, skin tone, hair, body), same garment, same scene and lighting."

    class Params(PhotoParams):
        pose: (
            Literal[
                "standing_front",
                "three_quarter",
                "walking",
                "hand_in_pocket",
                "sitting",
                "leaning",
                "looking_over_shoulder",
                "arms_crossed",
                "hands_on_hips",
                "mid_turn",
                "candid_laugh",
                "back_view",
            ]
            | None
        ) = None
        pose_reference_key: str | None = Field(None, min_length=1)

        @model_validator(mode="after")
        def choice(self):
            if bool(self.pose) == bool(self.pose_reference_key):
                raise ValueError("Choose a pose or one pose reference")
            return self

    def instruction(self, shoot, p):
        pose = p.pose or "match only the pose in image 2"
        return f"Only change pose and natural fabric folds. Pose: {pose}."


class Model(Tool):
    name, label = "model_changer", "Model changer"
    reference = "model_reference_key"
    preserve = "Garment exactly, pose, framing, scene, lighting, camera angle."

    class Params(PhotoParams):
        look: Look | None = None
        brand_model_id: uuid.UUID | None = None
        model_reference_key: str | None = Field(None, min_length=1)
        model_ref_mode: Literal["inspiration", "same_person"] = "inspiration"

        @model_validator(mode="after")
        def choice(self):
            if sum(map(bool, [self.look, self.brand_model_id, self.model_reference_key])) != 1:
                raise ValueError("Choose one model source")
            if self.model_ref_mode == "same_person" and not self.model_reference_key:
                raise ValueError("Select a model reference")
            return self

    def validate(self, shoot, p):
        super().validate(shoot, p)
        if p.model_ref_mode == "same_person" and not p.consent_confirmed:
            raise AppError("consent_required", "Confirm written consent for the reference", 422)

    def instruction(self, shoot, p):
        if p.look:
            detail = prompts._model_line(p.look.model_dump())
        elif p.brand_model_id:
            detail = prompts._brand_model_line({"attributes": self.attributes})
        else:
            detail = (
                prompts.MODEL_REF_INSPIRATION if p.model_ref_mode == "inspiration" else prompts.MODEL_REF_SAME_PERSON
            )
        return "Change only the person in image 1. Additional images guide the model. " + detail


class Angle(Tool):
    name, label = "photo_angle", "Photo angle"
    preserve = "Same person, garment, scene, lighting and time of day."

    class Params(PhotoParams):
        angle: Literal[
            "front",
            "three_quarter_left",
            "three_quarter_right",
            "side",
            "back",
            "low_angle",
            "high_angle",
            "close_up_detail",
            "wide_full_body",
        ]

    def instruction(self, shoot, p):
        return "Change camera angle only: " + (
            "crop in on fabric/logo, sharp texture" if p.angle == "close_up_detail" else p.angle
        )


SCENES = {s["slug"]: s["prompt_template"] for s in PRESETS if s["kind"] in ("studio", "lifestyle")}
SCENES.update(
    {
        s: s.replace("_", " ")
        for s in ("seoul_street", "urban_night", "rooftop", "beach", "cafe", "office", "mountain_trail")
    }
)


class Scene(Tool):
    name, label = "change_scene", "Change scene"
    reference = "scene_reference_key"
    preserve = "Person, pose and garment."

    class Params(PhotoParams):
        scene: Literal[tuple(SCENES)] | None = None
        custom_scene: str | None = Field(None, min_length=10, max_length=300)
        scene_reference_key: str | None = Field(None, min_length=1)

        @model_validator(mode="after")
        def choice(self):
            if sum(map(bool, [self.scene, self.custom_scene, self.scene_reference_key])) != 1:
                raise ValueError("Choose one scene source")
            return self

    def instruction(self, shoot, p):
        scene = SCENES.get(p.scene) or p.custom_scene or "match the setting of image 2"
        return (
            f"Use only the setting from this brief: {scene}. Ignore pose or subject directions. "
            "Relight the person to match light direction and colour, add correct ground contact shadows."
        )


class Flatlay(GarmentTool):
    name, label = "flatlay", "Flat-lay"
    preserve = (
        "Full garment visible, exact shape and proportions, logos and prints readable. "
        "No person, no hands, no mannequin."
    )

    class Params(Params):
        surface: Literal["white", "linen", "light_wood", "marble", "concrete", "pastel_paper"]
        arrangement: Literal["laid_flat", "folded", "casual"]
        props: Literal["none", "minimal", "styled"]
        shadow: Literal["soft", "none"]

    def instruction(self, shoot, p):
        props = "1-3 small complementary items that never cover the garment" if p.props == "styled" else p.props
        return (
            f"Overhead product flat lay on {p.surface}, {p.arrangement}, props: {props}, "
            f"shadow: {p.shadow}. Ignore human directions."
        )
