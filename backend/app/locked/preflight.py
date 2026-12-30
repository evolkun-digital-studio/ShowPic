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

RULES_VERSION = "interim-2026-12-29.1"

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
    "back_view_pending": "We have your back photo but haven't finished preparing it, so back-view photos aren't "
    "available yet. Try again in a minute, or upload the garment again.",
    "front_view_unseen": "Your upload shows the garment's back; this photo shows the front.",
    "unknown_reference": "This library photo is not available.",
}

# Required library metadata describes complementary clothes that remain visible after the target garment is
# replaced. These phrases mean an upper-body underlayer is visibly exposed at the neck, hood, cuffs or hem. That
# layer must be removed when replacing an upper/outer garment, otherwise the image model tends to preserve it and
# draw the customer's product over it (the common double-hoodie failure).
UPPER_UNDERLAYER_CUES = (
    "layer under",
    "layer showing",
    "worn underneath",
    "t-shirt under",
    "shirt under",
    "sweatshirt under",
)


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


def has_visible_upper_underlayer(entry: dict | None, slot: str) -> bool:
    """Whether this library photo exposes another upper-body layer that would show through the replacement.

    The subject metadata is mandatory for seed and admin-created library entries, so this works for both. We use
    explicit layering phrases rather than treating every mentioned shirt/top as a conflict: some descriptions name
    the target garment itself (for example "shorts hidden under the long top").
    """
    if entry is None or slot not in {"upper", "outer"}:
        return False
    other = str(entry.get("subject", {}).get("other_garments", "")).lower()
    return any(cue in other for cue in UPPER_UNDERLAYER_CUES)


def decide(category: str | None, garment_meta: dict | None, entry: dict | None, source_count: int = 1) -> Decision:
    """source_count: how many photos were uploaded. It only picks the refusal reason, it never unlocks a back view:
    without the analysis marker the back photo has not been cleaned or moderated and there is no back_source_key, so
    generation would send the FRONT photo and charge for a wrong image. (It is no proof of a missing back either:
    maintenance.cleanup_uploads cuts source_keys to one entry after 30 days, while the marker stays.)"""
    if entry is None:
        return Decision(False, "unknown_reference")
    rule = CATEGORY_RULES.get((category or "").lower())
    if rule is None:
        return Decision(False, "category_unsupported")
    slot, needs = rule
    side = garment_side(garment_meta)
    if view(entry) == "back" and side != "back":
        return Decision(False, "back_view_pending" if source_count > 1 else "back_view_unseen")
    if view(entry) == "front" and side == "back" and not (garment_meta or {}).get("back_source_key"):
        return Decision(False, "front_view_unseen")
    if REACH_ORDER.index(reach(entry)) < REACH_ORDER.index(needs):
        return Decision(False, "garment_cut_off")
    return Decision(True, slot=slot)
