"""Which (garment, library photograph) pairs may be generated, decided before any credit hold or provider call.

INTERIM RULES, owner P2 until P1-04 lands. The plan gives the compatibility engine and its rule tables to P1
(`backend/app/library/compat.py`, human-verified VisibilityRecord per template). Neither exists yet, so these rules
read visibility from the library's existing hand-written fields (`tags` front/back, `photography.crop`) and the
garment's category. When P1's engine lands it replaces `decide()`; callers only use `decide()` and REASONS.

A refusal is conservative on purpose: a pair is refused whenever the photo would need garment regions the upload
does not show (the back of a garment photographed from the front) or would cut the garment off at the frame edge
(trousers on a thigh-up photo). Nothing outside the frame is ever generated. Since 2026-12-26 a pair also needs the
garment's sleeve (or leg) length and the photo's prepared body geometry: without them there is no safe edit area.
"""

from dataclasses import dataclass

from app.locked import regions
from app.quality import structure

RULES_VERSION = "interim-2026-12-26"

# How far down the body the photo reaches, read from photography.crop / framing
REACH_ORDER = ("hip", "thigh", "knee", "full")

# The lowest point each garment needs to be fully in frame, and which slot it replaces
CATEGORY_RULES: dict[str, tuple[str, str]] = {
    "top": ("upper", "hip"),
    "shirt": ("upper", "hip"),
    "tshirt": ("upper", "hip"),
    "knitwear": ("upper", "hip"),
    "jacket": ("outer", "hip"),
    "coat": ("outer", "knee"),
    "dress": ("full", "knee"),
    "skirt": ("lower", "knee"),
    "trousers": ("lower", "full"),
    "jeans": ("lower", "full"),
    "gown": ("full", "full"),
    "lehenga": ("full", "full"),
    "saree": ("full", "full"),
}

REASONS = {
    "category_unsupported": "We can't place this kind of garment on a library photo yet. Choose a specific category.",
    "garment_cut_off": "This photo is cropped too tightly to show the whole garment.",
    "back_view_unseen": "This photo shows the model from behind, and your upload doesn't show the garment's back.",
    "front_view_unseen": "Your upload shows the garment's back; this photo shows the front.",
    "sleeve_length_unknown": "We couldn't read this garment's sleeve length. Choose it in the garment details.",
    "leg_length_unknown": "We couldn't read this garment's length. Choose it in the garment details.",
    "would_invent_arm": "This model's own sleeves are longer than your garment's, so we would have to invent the arms.",
    "would_invent_leg": "This model's own clothes are longer than your garment, so we would have to invent the legs.",
    "reference_not_prepared": "This photo isn't ready for garment fitting yet.",
    "no_editable_region": "Your garment can't be fitted naturally on this photo.",
    "unknown_reference": "This library photo is not available.",
}


@dataclass(frozen=True)
class Decision:
    compatible: bool
    reason: str | None = None  # a REASONS key when refused
    slot: str | None = None  # upper / outer / lower / full when allowed
    rules_version: str = RULES_VERSION

    @property
    def message(self) -> str | None:
        return REASONS.get(self.reason) if self.reason else None


def reach(entry: dict) -> str:
    """How far down the body the library photo reaches (hip / thigh / knee / full)."""
    # the crop note is the precise one; framing ("3/4 body") is only a fallback when it says nothing
    for text in (entry.get("photography", {}).get("crop", ""), entry.get("framing", "")):
        text = text.lower()
        if "head-to-toe" in text or "full body" in text or "feet" in text:
            return "full"
        if "knee" in text:
            return "knee"
        if "thigh" in text:
            return "thigh"
        if "hip" in text or "waist" in text:
            return "hip"
    return "hip"  # unknown: assume the tightest crop


def view(entry: dict) -> str:
    return "back" if "back" in entry.get("tags", []) else "front"


def garment_side(garment_meta: dict | None) -> str:
    """Which side of the garment the upload shows. Only an explicit back marking counts as back."""
    g = garment_meta or {}
    return "back" if g.get("view") == "back" or g.get("side") == "back" else "front"


def decide(category: str | None, garment_meta: dict | None, entry: dict | None) -> Decision:
    if entry is None:
        return Decision(False, "unknown_reference")
    rule = CATEGORY_RULES.get((category or "").lower())
    if rule is None:
        return Decision(False, "category_unsupported")
    slot, needs = rule
    side = garment_side(garment_meta)
    if view(entry) == "back" and side != "back":
        return Decision(False, "back_view_unseen")
    if view(entry) == "front" and side == "back":
        return Decision(False, "front_view_unseen")
    if REACH_ORDER.index(reach(entry)) < REACH_ORDER.index(needs):
        return Decision(False, "garment_cut_off")
    body = regions.load_body(entry["id"])
    if body is None:
        return Decision(False, "reference_not_prepared")
    try:
        regions.check_limbs(body, slot, structure.value(garment_meta, "sleeve_length"),
                            structure.value(garment_meta, "leg_length"))  # fmt: skip
    except regions.RegionError as exc:
        return Decision(False, exc.reason)
    return Decision(True, slot=slot)
