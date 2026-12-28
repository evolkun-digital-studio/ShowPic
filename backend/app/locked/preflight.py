"""Which (garment, library photograph) pairs may be generated, decided before any credit hold or provider call.

INTERIM RULES, owner P2 until P1-04 lands. The plan gives the compatibility engine and its rule tables to P1
(`backend/app/library/compat.py`, human-verified VisibilityRecord per template). Neither exists yet, so these rules
read visibility from the library's existing hand-written fields (`tags` front/back, `photography.crop`) and the
garment's category. When P1's engine lands it replaces `decide()`; callers only use `decide()` and REASONS.

A refusal is conservative on purpose: a pair is refused whenever the photo would need garment regions the upload
does not show (the back of a garment photographed from the front) or would cut the garment off at the frame edge
(trousers on a thigh-up photo). Nothing outside the frame is ever generated.
"""

from dataclasses import dataclass

RULES_VERSION = "interim-2026-12-24"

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
    if view(entry) == "front" and side == "back" and not (garment_meta or {}).get("back_source_key"):
        return Decision(False, "front_view_unseen")
    if REACH_ORDER.index(reach(entry)) < REACH_ORDER.index(needs):
        return Decision(False, "garment_cut_off")
    return Decision(True, slot=slot)
