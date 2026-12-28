"""The neutral prompt for reference-locked generation.

It names the two inputs, says which garment slot changes, and carries the garment-fidelity and anti-hallucination
rules. It never describes the person, their look, the pose, the camera, the light or the background: those come
from the library photograph's own pixels (and, with an approved mask bundle, are copied back by the compositor).
Describing them would invite the model to reconstruct them. `forbidden_terms()` is the lint the tests run.
"""

from app.ai import prompts

PROMPT_VERSION = "locked-2026-12-26.1"

LIBRARY = "LIBRARY PHOTOGRAPH"
PRODUCT = "PRODUCT"

SLOT_TEXT = {
    "upper": "the top worn on the upper body (shirt, T-shirt, top or knit)",
    "outer": "the outer layer on the upper body; if the person wears none, put the PRODUCT on over what they wear",
    "lower": "the garment worn on the lower body (trousers, jeans or skirt)",
    "full": "the main garment the person wears (dress, gown or outfit covering the body)",
}

TASK = (
    "Image 1 is the {library}. Image 2 is the {product}: a photo of the customer's garment on its own. "
    "Edit image 1 so the person in it wears the {product} in place of {slot}. Image 1 is otherwise final: "
    "keep every pixel that is not that garment exactly as it is, and keep the image size and framing."
)

# With face variation the face is the one other region that may change, so the task cannot claim every other pixel
# is final: a prompt that both forbids and requires the change produces the reference face back.
TASK_FACE_VARIATION = (
    "Image 1 is the {library}. Image 2 is the {product}: a photo of the customer's garment on its own. "
    "Edit image 1 so the person in it wears the {product} in place of {slot}, and repaint their face as described "
    "below. Image 1 is otherwise final: apart from that garment and the face, keep every pixel exactly as it is, "
    "and keep the image size and framing."
)

# Why: the library photograph is a real person. Without this the finished image is that individual's likeness
# wearing a garment they never wore. The face changes; nothing else about them does.
FACE_RULE = (
    "THE FACE: the finished image must not show the same individual as image 1. Repaint the face inside the "
    "hairline - brow line to chin, ear to ear - with a different bone structure: the set and spacing of the eyes, "
    "the width and length of the nose, the shape of the mouth, the line of the jaw and chin. Keep the apparent "
    "age, the build of the head and the colouring as they are, and keep it an ordinary face, no smoother or "
    "better looking than the one it replaces. Fit it to the photograph already there: the head the same size, at "
    "the same angle and in the same place, the eyes on the same line and looking the same way, the mouth as open "
    "or closed as it was, the brows set as they were, the light from the same direction, the same grain and the "
    "same skin texture. The hair, the hairline, every strand and any hat or hood stay exactly as photographed, "
    "covering exactly what they covered. Nothing below the chin changes."
)

GARMENT_RULES = (
    "GARMENT FIDELITY: reproduce the {product} exactly - colour and shade, fabric, texture and sheen, print and "
    "pattern with their scale and placement, every external logo and piece of branding at its true position and "
    "size, stitching, pockets, buttons and zips, collar and neckline, sleeve length, length and construction. "
    "Fit it to the person's existing pose and body with natural folds and the light already in image 1."
)

HALLUCINATION_RULES = (
    "WORN, NOT PHOTOGRAPHED: show only what is visible when the garment is worn. An inside neck label, care label, "
    "size tag or inner lining visible in the product photo stays hidden inside the garment - never on the neck, "
    "chest or outer surface. A chest logo stays on the chest; a back print never appears on the front. Do not "
    "invent pockets, buttons, zips, logos, text or details the {product} does not have, and do not invent garment "
    "areas the {product} photo does not show. Do not open, fold back or expose inner surfaces."
)

COMPLEMENTARY_RULE = "Every other garment, shoe and accessory already in image 1 stays exactly as it is."


def build(slot: str, *, face_variation: bool = False) -> str:
    fmt = {"library": LIBRARY, "product": PRODUCT, "slot": SLOT_TEXT[slot]}
    return "\n".join(
        [
            (TASK_FACE_VARIATION if face_variation else TASK).format(**fmt),
            *([FACE_RULE] if face_variation else []),
            GARMENT_RULES.format(**fmt),
            HALLUCINATION_RULES.format(**fmt),
            COMPLEMENTARY_RULE,
            prompts.ADULT_RULE,
        ]
    )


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
