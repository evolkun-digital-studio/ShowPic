"""Tag vocabulary, scenario rules and reference selection for the scenario shoot.

One source of truth: the indexing script validates vision output against `ReferenceTags`, builds scenarios with
`SCENARIOS`, and the API and worker choose references with `choose_reference`. The frontend hard-codes none of it.
"""

import random
from dataclasses import dataclass
from typing import Literal, get_args

from pydantic import BaseModel, ConfigDict, Field

Gender = Literal["male", "female"]
Setting = Literal["studio", "outdoor", "street", "staircase", "terrace", "indoor", "plain_background"]
TimeOfDay = Literal["day", "golden_hour_sunset", "night", "studio_light"]
CameraAngle = Literal["front", "three_quarter", "side", "back", "low_angle", "high_angle"]
Framing = Literal["full_body", "three_quarter_body", "half_body", "close_up"]

GENDERS: tuple[str, ...] = get_args(Gender)
TIMES: tuple[str, ...] = get_args(TimeOfDay)
ANGLES: tuple[str, ...] = get_args(CameraAngle)
FRAMINGS: tuple[str, ...] = get_args(Framing)

# Short labels the UI shows for each tag value (the API returns them so the frontend needs no copy of its own)
LABELS = {
    "male": "Male",
    "female": "Female",
    "day": "Day",
    "golden_hour_sunset": "Sunset",
    "night": "Night",
    "studio_light": "Studio light",
    "front": "Front",
    "three_quarter": "3/4",
    "side": "Side",
    "back": "Back",
    "low_angle": "Low angle",
    "high_angle": "High angle",
    "full_body": "Full body",
    "three_quarter_body": "3/4 body",
    "half_body": "Half body",
    "close_up": "Close-up",
}


class ReferenceTags(BaseModel):
    """Strict schema for one vision-model answer."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    file: str = Field(min_length=1, max_length=300)
    gender: Gender
    setting: Setting
    time_of_day: TimeOfDay
    camera_angle: CameraAngle
    framing: Framing
    pose: str = Field(min_length=2, max_length=300)
    background: str = Field(min_length=2, max_length=300)
    lighting: str = Field(min_length=2, max_length=300)
    mood: str = Field(min_length=2, max_length=200)
    quality_score: int = Field(ge=1, le=10)


@dataclass(frozen=True)
class ScenarioDef:
    slug: str
    title: str
    description: str
    settings: frozenset[str] = frozenset()  # empty = any setting
    times: frozenset[str] = frozenset()  # empty = any time of day

    def matches(self, tags) -> bool:
        return (not self.settings or tags.setting in self.settings) and (
            not self.times or tags.time_of_day in self.times
        )


RANDOM = "random"
OUTSIDE = frozenset({"outdoor", "street", "staircase", "terrace"})
SCENARIOS: list[ScenarioDef] = [
    ScenarioDef("studio", "Studio shoot", "Clean studio lighting, seamless backdrop.", frozenset({"studio"})),
    ScenarioDef("plain", "Plain background", "Simple, distraction-free background.", frozenset({"plain_background"})),
    ScenarioDef("outdoor-daylight", "Outdoor daylight", "Natural daylight outside.", OUTSIDE, frozenset({"day"})),
    ScenarioDef("street", "Street style", "Urban streets and sidewalks.", frozenset({"street"})),
    ScenarioDef("staircase", "Staircase", "Posed on steps and railings.", frozenset({"staircase"})),
    ScenarioDef("terrace", "Terrace / rooftop", "Open terrace or rooftop views.", frozenset({"terrace"})),
    ScenarioDef("indoor", "Indoor lifestyle", "Homes, cafés and interiors.", frozenset({"indoor"})),
    ScenarioDef(
        "golden-hour", "Golden hour / sunset", "Warm sunset backlight.", times=frozenset({"golden_hour_sunset"})
    ),
    ScenarioDef("night", "Night shoot", "City lights and evening mood.", times=frozenset({"night"})),
    ScenarioDef(RANDOM, "Surprise me", "Any look from our library."),
]
SCENARIO_BY_SLUG = {s.slug: s for s in SCENARIOS}

# Optional filters, in the order they are relaxed when nothing matches. Gender and scenario are never relaxed.
RELAX_ORDER = ("framing", "camera_angle", "time_of_day")


def choose_reference(candidates, filters: dict, avoid=(), rng: random.Random | None = None, surprise=False):
    """Pick one reference from `candidates` (already limited to the gender + scenario).

    Returns (reference, applied_filters) or (None, {}). Filters are relaxed framing -> camera_angle -> time_of_day
    until something matches. Within the first level that matches, `avoid` (a list of id sets, strictest first)
    skips references while others remain, so a redo gets a different reference without loosening the filters;
    best quality_score wins, ties are random.
    With surprise=True any match is equally likely.
    """
    rng = rng or random.Random()
    active = {k: v for k, v in filters.items() if v}
    levels = [dict(active)]
    for key in RELAX_ORDER:
        if key in active:
            active.pop(key)
            levels.append(dict(active))
    tiers = [{str(x) for x in ids} for ids in avoid] + [set()]
    for applied in levels:
        pool = [c for c in candidates if all(getattr(c, k) == v for k, v in applied.items())]
        if not pool:
            continue
        fresh = next(f for f in ([c for c in pool if str(c.id) not in t] for t in tiers) if f)
        if surprise:
            return rng.choice(fresh), applied
        best = max(c.quality_score for c in fresh)
        return rng.choice([c for c in fresh if c.quality_score == best]), applied
    return None, {}


def human(value: str | None) -> str:
    return LABELS.get(value or "", (value or "").replace("_", " "))
