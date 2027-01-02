"""Instructions for Shoot Option 2. Built fresh for every request from the actual scene; no stored prompt, name or text
found on an upload ever enters it. The garment rules are the ones Option 1 uses (app.locked.prompt), unchanged.

The person is never described in words (no age, skin or hair wording): the model's own photos define them.
"""

from app.ai import prompts
from app.locked import prompt as locked

PROMPT_VERSION = "identity-prompt-1"
LIBRARY = "REFERENCE PHOTOGRAPH"
PRODUCT = locked.PRODUCT
MODEL = "SELECTED MODEL"

TASK = (
    "Image 1 is the {library}: it decides the scene. Image 2 is the {product}: the customer's garment on its own. "
    "{model_images} Edit image 1 so that the {model} is the person in it, wearing the {product} in place of {slot}. "
    "Everything about image 1 that is not the person's identity or that garment is final: keep it exactly as it is, and "
    "keep the image size and framing."
)
ONE_IMAGE = "Image 3 shows the head of the {model}: it decides who the person is."
TWO_IMAGES = "Images 3 and 4 show the head of one and the same person, the {model}, from two angles: they decide who the person is."
BACK_IMAGE = "Image 3 shows the head of the {model} from behind: it decides their hair."
SKIN_IMAGE = "Image 3 shows the head of the {model}: it decides their skin and hair. Their face is not visible in image 1."

IDENTITY = (
    "IDENTITY: the face in the finished image is the {model}'s and nobody else's. Take from their images the shape of the "
    "face and skull, forehead, eyes and eyelids, brows, nose, lips, cheekbones, jaw, chin and ears, their natural "
    "asymmetries, freckles, moles, marks and facial hair, and their skin colour and texture. Do not blend them with the "
    "person of image 1, do not idealise them and do not invent another person. The face in image 1 is blurred on purpose: "
    "it only shows where the face is, how it is lit and which way it points. Never reproduce the blur."
)
HAIR = (
    "HAIR: the {model}'s own hair colour, texture, length, parting and hairline, arranged naturally for this head angle and "
    "this scene's wind and light. A hat, cap, hood of another garment, glasses or headphones in image 1 stay, worn over it."
)
SCENE = (
    "FROM IMAGE 1, NOT FROM THE MODEL'S IMAGES: the pose, body position and build, the head's position, size, tilt and "
    "direction, the camera, crop, background, objects and light. {moment}Never turn the head or body towards the camera. "
    "Nothing from the model's images other than the person themself may appear: not their backdrop, expression, pose, light "
    "or clothing. Show no more of the body than image 1 shows and extend nothing beyond its frame."
)
SKIN = (
    "SKIN: face, ears, neck, chest, arms, hands and every other visible part of the body are one person's skin, in the "
    "{model}'s skin colour, under image 1's light and colour cast. No colour step, edge or blend line at the jaw, hairline or "
    "neck. Keep every hand, finger and limb exactly where it is, and whatever they hold or touch in front of or behind them."
)
HIDDEN = (
    "THE FACE STAYS HIDDEN: it cannot be seen in image 1 and must not be seen in the finished image. Keep the head turned, "
    "covered or outside the frame exactly as it is."
)


def _moment(entry: dict) -> str:
    """The photo's own reviewed description of the head, so a blurred face keeps its expression."""
    s = entry.get("subject", {})
    parts = [f"{label}: {str(s[key]).strip()}" for key, label in
             (("head", "head"), ("gaze", "gaze"), ("expression", "expression")) if s.get(key)]  # fmt: skip
    return f"In image 1 the person has this {'; '.join(parts)}. Keep that. " if parts else ""


def build(entry: dict, slot: str, *, views: list[str], hidden: bool, remove_upper_layers: bool,
          garment_meta: dict | None = None) -> str:
    """views: the viewing angles of the model images sent, in order."""
    if hidden:
        model_images = BACK_IMAGE if views == ["back"] else SKIN_IMAGE
    else:
        model_images = ONE_IMAGE if len(views) == 1 else TWO_IMAGES
    fmt = {"library": LIBRARY, "product": PRODUCT, "model": MODEL, "slot": locked.SLOT_TEXT[slot]}
    lines = [TASK.format(**fmt, model_images=model_images.format(**fmt))]
    lines += [HIDDEN] if hidden else [IDENTITY.format(**fmt)]
    lines += [HAIR.format(**fmt), SCENE.format(**fmt, moment="" if hidden else _moment(entry)), SKIN.format(**fmt)]
    lines += [locked.GARMENT_RULES.format(**fmt), *locked.garment_shape(garment_meta, slot),
              locked.HALLUCINATION_RULES.format(**fmt)]
    lines += [locked.SINGLE_UPPER_GARMENT_RULE if remove_upper_layers else locked.COMPLEMENTARY_RULE]
    lines += [locked.PHOTO_REAL_RULES, prompts.ADULT_RULE]
    return "\n".join(lines)
