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

    def validate(self, shoot, params):
        super().validate(shoot, params)
        if params.auto_styling:
            raise AppError('styling_unavailable', 'Use the Studio White shoot workflow for automatic styling.', 409)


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
        ) = None  # None: the style library supplies the pose

    def wants_style(self, p):
        return not p.pose

    def instruction(self, shoot, p):
        if p.pose:
            pose = p.pose
        elif self.style:
            pose = f"match only the pose and framing in image {self.style['image']} (the STYLE REFERENCE)"
        else:
            pose = "a relaxed, natural editorial pose"
        return f"Only change pose and natural fabric folds. Pose: {pose}."


class Model(Tool):
    name, label = "model_changer", "Model changer"
    preserve = "Garment exactly, pose, framing, scene, lighting, camera angle."

    class Params(PhotoParams):
        look: Look | None = None
        brand_model_id: uuid.UUID | None = None

        @model_validator(mode="after")
        def choice(self):
            if sum(map(bool, [self.look is not None, self.brand_model_id])) != 1:
                raise ValueError("Choose one model source")
            return self

    def instruction(self, shoot, p):
        if p.look is not None:
            detail = prompts._model_line(p.look.model_dump())
        else:
            detail = prompts._brand_model_line({"attributes": self.attributes})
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
    preserve = "Person, pose and garment."

    class Params(PhotoParams):
        scene: Literal[tuple(SCENES)] | None = None
        custom_scene: str | None = Field(None, min_length=10, max_length=300)

        @model_validator(mode="after")
        def choice(self):
            if self.scene and self.custom_scene:
                raise ValueError("Choose one scene source")
            return self

    def wants_style(self, p):
        return not (p.scene or p.custom_scene)

    def instruction(self, shoot, p):
        scene = SCENES.get(p.scene) or p.custom_scene
        if not scene and self.style:
            e = self.style["entry"]
            scene = f"{e['setting']}, {e['light']} (the setting of image {self.style['image']}, the STYLE REFERENCE)"
        scene = scene or "a real outdoor street location in natural daylight"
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
