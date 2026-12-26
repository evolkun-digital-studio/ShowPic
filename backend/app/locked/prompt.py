"""The neutral prompt for reference-locked generation.

It names the two inputs, says which garment slot changes, and carries the garment-fidelity and anti-hallucination
rules. It never describes the person, their look, the pose, the camera, the light or the background: those come
from the library photograph's own pixels (and, with an approved mask bundle, are copied back by the compositor).
Describing them would invite the model to reconstruct them. `forbidden_terms()` is the lint the tests run.

The garment's construction comes from its structure record (app.quality.structure): only established attributes are
stated, so an unknown detail is never asserted. The masks and the checks enforce the same facts; the prompt alone is
never relied on.
"""

from app.ai import prompts
from app.quality import structure

PROMPT_VERSION = "locked-2026-12-26.2"

LIBRARY = "LIBRARY PHOTOGRAPH"
PRODUCT = "PRODUCT"

SLOT_TEXT = {
    "upper": "the top worn on the upper body (shirt, T-shirt, top or knit)",
    "outer": "the outer layer on the upper body; if the person wears none, put the PRODUCT on over what they wear",
    "lower": "the garment worn on the lower body (trousers, jeans or skirt)",
    "full": "the main garment the person wears (dress, gown or outfit covering the body)",
}

TASK = (
    "Image 1 is the {library}: the fixed photograph. Image 2 is the {product}: a photo of the customer's garment on "
    "its own. Edit image 1 so the person in it wears the {product} in place of {slot}. Change only the masked "
    "clothing area. Image 1 is otherwise final: the same person, face, hair, hands, limbs, background, viewpoint, "
    "image size and framing."
)

# settings.locked_face_variation: the same photograph, the same everything, but not the library's own model's face.
# Replaces the "same person, face" half of TASK; the head is in the mask for it (app.locked.regions.target).
TASK_FACE_VARIATION = (
    "Image 1 is the {library}: the fixed photograph. Image 2 is the {product}: a photo of the customer's garment on "
    "its own. Edit image 1 so the person in it wears the {product} in place of {slot}, and give that person a "
    "slightly different face. Change nothing else: the same hair, hands, limbs, background, viewpoint, image size "
    "and framing."
)
FACE_RULE = (
    "THE FACE: the finished image must not be a photograph of the same individual as image 1. Change the features "
    "of the face itself - and only those - just enough that it reads as a different person of the same apparent "
    "age. The head keeps its position, angle and size, the eyes look the same way, the mouth is open or closed as "
    "it is, the hair and any headwear stay exactly as photographed, and the light on the face is unchanged. Nothing "
    "below the chin changes. Make a real, photographic face: no smoothing, no retouching, no illustration."
)

ARCHITECTURE_RULE = (
    "GARMENT ARCHITECTURE: the {product} decides the new clothing's shape. Do not inherit the sleeve length, "
    "neckline, hem or construction of the clothing originally worn in image 1; remove that clothing completely. Do "
    "not redesign, shorten, simplify or reinterpret the {product}."
)

GARMENT_RULES = (
    "GARMENT FIDELITY: reproduce the {product} exactly - colour and shade, fabric, texture and sheen, print and "
    "pattern with their scale and placement, every external logo and piece of branding at its true position and "
    "size, stitching, pockets, buttons and zips, collar and neckline, cuffs, hem, length and construction, and its "
    "own loose or close fit."
)

DRAPING_RULE = (
    "WORN ON THE BODY: shoulder seams sit on the shoulders, the garment follows the existing stance, and the cloth "
    "folds at the joints with its real thickness and weight, lit by the light already in image 1. Edges are clean "
    "and natural: no cut-out outline, halo or blur, and no skin or background showing through solid cloth."
)

LIMB_RULE = (
    "Do not move, add or redraw an arm, hand or leg. A limb or hand that is hidden in image 1 stays hidden, and "
    "whatever is in front of the body in image 1 stays in front of the garment."
)

# One line per established attribute value; a class with no line needs no special instruction
SLEEVES = {
    "sleeveless": "The {product} is sleeveless: both arms stay bare from the shoulder.",
    "cap": "The {product} has cap sleeves that only cover the top of the shoulder.",
    "short": "The {product} has short sleeves that end above the elbow. Keep them short; the forearms stay bare.",
    "elbow": "The {product} has sleeves that end at the elbow. The forearms stay bare.",
    "three_quarter": "The {product} has three-quarter sleeves that end between elbow and wrist.",
    "full": "The {product} has FULL-LENGTH sleeves. Cover each arm that is in view with sleeve from the shoulder all "
            "the way to the wrist, following the arm as it is in image 1, with the cuff at the wrist. No bare "
            "forearm or upper arm may remain, even though the clothing in image 1 has shorter sleeves.",
}  # fmt: skip
LEGS = {
    "short": "It ends on the upper leg.", "knee": "It ends at the knee.",
    "midi": "It ends between knee and ankle.", "full": "It is full length, down to the ankle.",
}  # fmt: skip
FASTENINGS = {
    "zipper": "It closes with a front zip: keep the zip, never buttons.",
    "buttons": "It closes with front buttons: keep the same buttons, never a zip.",
    "snaps": "It closes with press studs: keep them.",
    "toggles": "It closes with front toggles: keep the same toggles.",
}
PHRASES = {
    "collar": "Collar: {}.", "neckline": "Neckline: {}.", "cuff": "Cuffs: {}.", "hem": "Hem: {}.",
    "surface": "Fabric surface: {}.", "pockets": "Pockets: {}.", "external_branding": "External branding: {}.",
    "pattern": "Pattern: {}.", "contrast_parts": "Contrasting parts: {}.",
}  # fmt: skip


def construction_lines(meta: dict | None, slot: str) -> list[str]:
    """What is known about this garment, as instructions. Unknown attributes are left out, not guessed."""

    def known(name):
        return structure.value(meta, name)

    out = []
    if slot != "lower" and known("sleeve_length"):
        out.append(SLEEVES[known("sleeve_length")])
    if slot in ("lower", "full") and known("leg_length"):
        out.append(LEGS[known("leg_length")])
    if known("front_opening") in FASTENINGS:
        out.append(FASTENINGS[known("front_opening")])
    if known("hood"):
        out.append("It has a hood: keep it." if known("hood") == "yes" else "It has no hood.")
    for name, phrase in PHRASES.items():
        v = known(name)
        if v and v not in ("none", "other"):
            out.append(phrase.format(" ".join(str(v).replace("_", " ").split())[:160]))
    return out


HALLUCINATION_RULES = (
    "WORN, NOT PHOTOGRAPHED: show only what is visible when the garment is worn. An inside neck label, care label, "
    "size tag or inner lining visible in the product photo stays hidden inside the garment - never on the neck, "
    "chest or outer surface. A chest logo stays on the chest; a back print never appears on the front. Do not "
    "invent pockets, buttons, zips, logos, text or details the {product} does not have, and do not invent garment "
    "areas the {product} photo does not show. Do not open, fold back or expose inner surfaces."
)

COMPLEMENTARY_RULE = "Every other garment, shoe and accessory already in image 1 stays exactly as it is."


def _format(lines: list[str], slot: str) -> str:
    fmt = {"library": LIBRARY, "product": PRODUCT, "slot": SLOT_TEXT[slot]}
    # attribute values may hold braces read off a print: only the templates are formatted
    return "\n".join(line.format(**fmt) if "{product}" in line or "{library}" in line else line for line in lines)


def build(slot: str, garment_meta: dict | None = None, *, face_variation: bool = False) -> str:
    return _format(
        [
            TASK_FACE_VARIATION if face_variation else TASK,
            *([FACE_RULE] if face_variation else []),
            ARCHITECTURE_RULE,
            *construction_lines(garment_meta, slot),
            GARMENT_RULES,
            DRAPING_RULE,
            LIMB_RULE,
            HALLUCINATION_RULES,
            COMPLEMENTARY_RULE,
            prompts.ADULT_RULE,
        ],
        slot,
    )


REPAIR_SLEEVES = (
    "Image 1 already shows the person wearing the {product} (image 2), but its sleeves are wrong. Change only the "
    "masked arm areas: complete the sleeves there so they join the existing garment without a visible seam, in the "
    "same cloth, colour and light. Everything outside the mask is final."
)
CORRECTIONS = {
    "GARMENT_EDGE_CUTTING": "The previous attempt drew the garment past the masked area, so it was cut off. Draw the "
                            "whole garment inside the masked area, ending in its own natural outline.",
    "COLOUR_MISMATCH": "The previous attempt changed the garment's colours. Match the colours of the {product}.",
    "FABRIC_TEXTURE_MISMATCH": "The previous attempt lost the fabric. Render the cloth's real weave and surface.",
    "INTERNAL_LABEL_HALLUCINATION": "The previous attempt showed the inside neck label. It must not be visible.",
    "LOGO_MISMATCH": "The previous attempt altered the logo or print. Copy it exactly from the {product}.",
}  # fmt: skip


def repair(slot: str, garment_meta: dict | None) -> str:
    return _format([REPAIR_SLEEVES, *construction_lines(garment_meta, slot), DRAPING_RULE, LIMB_RULE,
                    HALLUCINATION_RULES, prompts.ADULT_RULE], slot)  # fmt: skip


def retry(slot: str, garment_meta: dict | None, codes: list[str], *, face_variation: bool = False) -> str:
    """The full prompt again, plus what the previous attempt got wrong."""
    notes = [CORRECTIONS[c] for c in dict.fromkeys(codes) if c in CORRECTIONS]
    return "\n".join([build(slot, garment_meta, face_variation=face_variation),
                       *([_format(notes, slot)] if notes else [])])  # fmt: skip


def forbidden_terms() -> set[str]:
    """Look, camera, light and direction vocabulary that must never reach a locked prompt: every label of the
    legacy look options plus the photography directive headers the legacy path emits."""
    words: set[str] = set()
    for table in (prompts.REGIONS, prompts.SKIN_TONES, prompts.AGES, prompts.BODY_TYPES, prompts.HAIR,
                  prompts.FACE_EXTRAS, prompts.CAMERA_ANGLES, prompts.LIGHTS):  # fmt: skip
        for key, value in table.items():
            if key in ("any", "auto"):
                continue
            if isinstance(value, str) and len(value) > 3:
                words.add(value.lower())
    words |= {"skin tone", "hairstyle", "hair colour", "camera angle", "lighting:", "camera:", "pose:",
              "colour grade", "subject (", "background (", "model:", "expression", "ethnicity"}  # fmt: skip
    return words
