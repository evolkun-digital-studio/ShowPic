"""Top + bottom in one reference-locked shoot: an upper-body garment (top, hoodie, sweatshirt, knitwear, jacket,
coat) and a lower-body garment (trousers, jeans, skirt) replace both garments on the same library photograph.

Both garments are ordinary, separately uploaded and verified Apparel rows. The shoot keeps the top as its
Apparel_id and stores the bottom in params[PARAM] = {"bottom_apparel_id", "bottom_verification"}, so no schema
change is needed and single-garment shoots are untouched.

This module wraps app.locked.preflight and app.locked.engine instead of changing them:
- decide_pair()  both garments must fit the photo on their own, the top must replace an upper/outer slot and the
                 bottom the lower slot. Photos with an approved mask bundle are refused, because a bundle's editable
                 region was drawn for one garment and would copy the original bottom back.
- plan_pair()    the single-garment plan for the top, with the prompt extended to a third input image (the bottom).
"""

import dataclasses
import hashlib
from dataclasses import dataclass

from app.locked import engine as locked_engine
from app.locked import masks, preflight
from app.locked import prompt as locked_prompt

# the key inside Shoot.params
PARAM = "outfit"
# which single-garment slots may be combined
TOP_SLOTS = frozenset({"upper", "outer"})
BOTTOM_SLOT = "lower"

BOTTOM = "BOTTOM PRODUCT"

REASONS = {
    "outfit_top_required": "Add a bottom only with a top, hoodie, sweatshirt or jacket.",
    "outfit_bottom_required": "The second garment must be trousers, jeans or a skirt.",
    "outfit_masked_photo": "This photo can only change one garment. Choose another photo, or remove the bottom.",
    "outfit_locked_only": "A top and bottom together work only with a library photo.",
    # the bottom's own refusals (preflight reasons, prefixed)
    "bottom_category_unsupported": "We can't place this kind of bottom on a library photo yet.",
    "bottom_garment_cut_off": "This photo is cropped too tightly to show the whole bottom.",
    "bottom_back_view_unseen": "This photo shows the model from behind, and your bottom upload doesn't show its back.",
    "bottom_back_view_pending": "We haven't finished preparing the back of your bottom yet. Try again in a minute.",
    "bottom_front_view_unseen": "Your bottom upload shows its back; this photo shows the front.",
}


@dataclass(frozen=True)
class PairDecision:
    """Same shape as preflight.Decision, with messages for the outfit reasons too."""

    compatible: bool
    reason: str | None = None
    slot: str | None = None  # the top's slot (upper / outer) when allowed
    rules_version: str = preflight.RULES_VERSION

    @property
    def message(self) -> str | None:
        if not self.reason:
            return None
        return REASONS.get(self.reason) or preflight.REASONS.get(self.reason)


def has_mask_bundle(entry: dict) -> bool:
    return (masks.MASKS_DIR / str(entry.get("id", ""))).is_dir()


def decide_pair(
    top_category: str | None, top_meta: dict | None,
    bottom_category: str | None, bottom_meta: dict | None,
    entry: dict | None, top_count: int = 1, bottom_count: int = 1,
) -> PairDecision:  # fmt: skip
    """Whether this top and this bottom can be generated together on this library photo."""
    top = preflight.decide(top_category, top_meta, entry, top_count)
    if not top.compatible:
        return PairDecision(False, top.reason)
    if top.slot not in TOP_SLOTS:
        return PairDecision(False, "outfit_top_required")
    rule = preflight.CATEGORY_RULES.get((bottom_category or "").lower())
    if rule is None or rule[0] != BOTTOM_SLOT:
        return PairDecision(False, "outfit_bottom_required")
    bottom = preflight.decide(bottom_category, bottom_meta, entry, bottom_count)
    if not bottom.compatible:
        return PairDecision(False, f"bottom_{bottom.reason}")
    if has_mask_bundle(entry):
        return PairDecision(False, "outfit_masked_photo")
    return PairDecision(True, slot=top.slot)


def bottom_id(params: dict | None) -> str | None:
    """The bottom Apparel id a shoot was created with, None for a single-garment shoot."""
    o = (params or {}).get(PARAM)
    return o.get("bottom_apparel_id") if isinstance(o, dict) else None


# ---------------------------------------------------------------- prompt

BOTTOM_INPUT = (
    f"Image 3 is the {BOTTOM}: a photo of the customer's lower-body garment on its own. "
    f"The {locked_prompt.PRODUCT} (image 2) is the upper-body garment."
)

TWO_GARMENTS = (
    f"TWO GARMENTS CHANGE: dress the person in the {locked_prompt.PRODUCT} (image 2) on the upper body and in the "
    f"{BOTTOM} (image 3) in place of {locked_prompt.SLOT_TEXT[BOTTOM_SLOT]}. Wherever these instructions speak of "
    "the garment being replaced, they mean both of these garments; every rule to keep other pixels unchanged "
    "applies to everything except these two garments."
)

BOTTOM_FIT = (
    f"THE {BOTTOM}: remove every visible part of the original lower-body garment - waistband, legs, hem and any "
    f"belt loops - before dressing the person in the {BOTTOM}; nothing of it may remain visible. Keep the legs, "
    f"feet, shoes and their position exactly as in image 1. Where the two garments meet, the upper-body garment's "
    f"own length decides the layering: a hoodie, sweatshirt or jacket that reaches past the waist falls over the "
    f"{BOTTOM}'s waistband; a top is tucked in only if image 1 shows the original top tucked in."
)

OUTFIT_COMPLEMENTARY = (
    "Every shoe and accessory already in image 1 stays exactly as it is; the upper-body and lower-body garments are "
    "the two that change."
)

SINGLE_UPPER_LAST = "Keep the lower-body garment, shoes and accessories from image 1 exactly as they are."
SINGLE_UPPER_OUTFIT = (
    f"Keep the shoes and accessories from image 1 exactly as they are; the lower-body garment becomes the {BOTTOM}."
)


def _replace_once(text: str, old: str, new: str) -> str:
    if text.count(old) != 1:
        raise ValueError(f"outfit prompt: expected one occurrence of {old[:60]!r}")
    return text.replace(old, new)


def pair_prompt(single: str, bottom_meta: dict | None = None) -> str:
    """The top's single-garment locked prompt, extended to the bottom as image 3."""
    image2 = f"Image 2 is the {locked_prompt.PRODUCT}: a photo of the customer's garment on its own."
    text = _replace_once(single, image2, f"{image2} {BOTTOM_INPUT}")
    if locked_prompt.COMPLEMENTARY_RULE in text:
        text = _replace_once(text, locked_prompt.COMPLEMENTARY_RULE, OUTFIT_COMPLEMENTARY)
    else:
        text = _replace_once(text, SINGLE_UPPER_LAST, SINGLE_UPPER_OUTFIT)
    lines = text.split("\n")
    fmt = {"product": BOTTOM}
    bottom_rules = [
        TWO_GARMENTS,
        locked_prompt.GARMENT_RULES.format(**fmt),
        *locked_prompt.garment_shape(bottom_meta, BOTTOM_SLOT, BOTTOM),
        locked_prompt.HALLUCINATION_RULES.format(**fmt),
        BOTTOM_FIT,
    ]
    # after the task (and the face rule that follows it, if any), before every other rule
    at = 2 if len(lines) > 1 and lines[1].startswith("THE FACE:") else 1
    return "\n".join([*lines[:at], *bottom_rules, *lines[at:]])


def plan_pair(
    entry: dict | None,
    top_category: str | None, top_meta: dict | None, top_png: bytes,
    bottom_category: str | None, bottom_meta: dict | None, bottom_png: bytes,
) -> locked_engine.LockedPlan:  # fmt: skip
    """engine.plan() for the top, re-checked as a pair, with the outfit prompt. garment_sha256 stays the top's:
    verify's garment_bound gate compares it with the shoot's own (top) upload. The bottom's hash goes in meta."""
    decision = decide_pair(top_category, top_meta, bottom_category, bottom_meta, entry)
    if not decision.compatible:
        raise locked_engine.LockedRefused(f"incompatible_reference: {decision.reason}")
    lp = locked_engine.plan(entry, top_category, top_meta, top_png)
    if lp.bundle is not None:  # has_mask_bundle already refused it; never let a bundle copy the old bottom back
        raise locked_engine.LockedRefused("incompatible_reference: outfit_masked_photo")
    bottom_sha = hashlib.sha256(bottom_png).hexdigest()
    return dataclasses.replace(
        lp,
        prompt=pair_prompt(lp.prompt, bottom_meta),
        meta={**lp.meta, "outfit": True, "bottom_sha256": bottom_sha, "bottom_slot": BOTTOM_SLOT},
    )


def bottom_for(db, shoot):
    """The shoot's bottom Apparel (worker side), None for a single-garment shoot. Refused (never retried) when the
    bottom is gone or its verification no longer matches the one the shoot was created with."""
    from app.ai.garment_analysis import require_verified
    from app.db.models import Apparel

    bid = bottom_id(shoot.params)
    if not bid:
        return None
    bottom = db.get(Apparel, bid)
    try:
        if bottom is None or bottom.workspace_id != shoot.workspace_id:
            raise ValueError("bottom missing")
        if require_verified(bottom) != shoot.params[PARAM].get("bottom_verification"):
            raise ValueError("bottom verification changed")
    except Exception as exc:
        raise locked_engine.LockedRefused("garment_not_verified: scan the bottom again") from exc
    return bottom
