"""The neutral prompt for reference-locked generation.

It names the two inputs, says which garment slot changes, and carries the garment-fidelity and anti-hallucination
rules. It never describes the person, their look, the pose, the camera, the light or the background: those come
from the library photograph's own pixels (and, with an approved mask bundle, are copied back by the compositor).
Describing them would invite the model to reconstruct them. `forbidden_terms()` is the lint the tests run.

With face refresh (settings.locked_face_refresh) the face is the one other region that changes: FACE_RULES ask for
a new, natural face that keeps the photo's own expression, gaze and head angle, with the same colour as the body's
skin and real photographic texture. They still describe no look: no age, ethnicity, colour or style is named, only
"keep what image 1 shows". The word "expression" is the one lint term FACE_RULES may use (FACE_ALLOWED_TERMS).

With scene variation (settings.locked_scene_variation) the surroundings are rebuilt as a closely related place.
SCENE_RULES describe no particular place either: type, mood, light and viewpoint are "the same as image 1".
"""

from app.ai import prompts

PROMPT_VERSION = "locked-2026-12-30.1"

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

# The same reason applies to the surroundings: with scene variation the task may not call them final. The last
# sentence scopes the "stays exactly as it is" wording of the garment and face rules to the person.
TASK_SCENE_VARIATION = (
    "Image 1 is the {library}. Image 2 is the {product}: a photo of the customer's garment on its own. "
    "Edit image 1 so the person in it wears the {product} in place of {slot}, {face}and rebuild the surroundings as "
    "described under SCENE VARIATION. Everything else about the person and the photograph is final: keep it exactly "
    "as it is, and keep the image size and framing. Every instruction below to leave something unchanged is about "
    "the person, the framing, the viewpoint and the light, not about the surroundings."
)
TASK_SCENE_FACE = "repaint their face as described below, "

# Why: the library photograph is an existing picture. Without this every customer's image shows its exact location.
SCENE_RULES = (
    "SCENE VARIATION: rebuild the surroundings behind and around the person as a different but closely related real "
    "location, as if the same photoshoot had moved a few metres along the same street, building or studio. Keep the "
    "same type of place, mood, colour palette, time of day and level of clutter as image 1.",
    "CHANGE, all clearly visible: the wall, fence or facade design and its material pattern; the arrangement of "
    "background objects; the ground's cracks, stains, joints and wear; the small secondary details such as pipes, "
    "cables, signs without readable text, plants, doors or windows. Change at least four of these together. "
    "Recolouring, blurring or mirroring the original surroundings is not enough. If image 1 has a plain studio "
    "backdrop, keep it plain and vary only its tone slightly, its surface texture and its natural falloff.",
    "KEEP exactly as in image 1: the person's position, size, stance, hands, hair and accessories; anything they "
    "hold, touch, sit on or lean against; the framing and crop; the viewpoint, horizon, vanishing points and lens "
    "distortion; the direction, hardness, colour and strength of the light. The {product} is decided only by image 2 "
    "and is not affected by the new surroundings.",
    "PERFECT FIT: the person must look photographed in this place, not pasted onto it. Feet and any point of contact "
    "rest on the surface with correct contact shadows. Cast shadows fall in the same direction and with the same "
    "softness as in image 1. The new objects follow the same perspective and have believable real-world scale. "
    "Reflections and bounced colour on the person stay consistent with the surroundings. Edges around hair, fingers "
    "and fabric stay natural, with no halo, cut-out line, glow or leftover pieces of the old surroundings.",
    "REAL DETAIL: true material texture - concrete grain, brick and mortar, scratched metal, wood fibre, dust, "
    "chipped paint, uneven wear - with natural irregularity. Match image 1's depth of field, sharpness falloff, noise "
    "and film grain across the whole frame. No repeated or tiled patterns, melted or impossible objects, bent "
    "straight lines, invented lettering or logos, extra people, smooth plastic surfaces, artificial haze or CGI look.",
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
    "same skin texture. The hair, the hairline, every strand and any hat stay exactly as photographed, covering "
    "exactly what they covered. A hood belongs to the garment, not the face: reproduce or remove it according to "
    "the garment replacement rules, and never preserve the original garment's hood as a second layer. Nothing "
    "below the chin changes except the garment being replaced."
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

SINGLE_UPPER_GARMENT_RULE = (
    "ONE UPPER-BODY GARMENT ONLY: image 1 contains a visible upper-body layer underneath the garment being "
    "replaced. Remove every visible part of all original upper-body garments before dressing the person in the "
    "PRODUCT. No original hood, collar, neckline, sleeve, cuffs, waistband or hem may remain visible inside, "
    "behind or around the PRODUCT, and do not stack the PRODUCT over an old garment. The PRODUCT is the only "
    "visible upper-body garment in the finished image. Keep the lower-body garment, shoes and accessories from "
    "image 1 exactly as they are."
)

FACE_TASK = (
    "The face is the one other area that changes: see FACE. Everything else that is not that garment stays exactly "
    "as it is."
)
FACE_TASK_SCENE = (
    "The face changes as well: see FACE. Everything else about the person that is not that garment stays exactly as "
    "it is."
)

FACE_RULES = (
    "FACE: the person in image 1 must become a different individual - someone who knows them would not recognise "
    "them - while the moment stays the same. Redesign the facial structure itself, not only the surface: a "
    "different eye shape and spacing, a different nose (bridge, width and tip), different lips (shape and "
    "fullness), a different jaw and chin, different cheekbones and brow shape, a different face shape overall. "
    "Do not reuse the original features with small touch-ups; no mole, mark, stubble pattern or proportion of the "
    "original face may give them away. "
    "Keep exactly the same facial expression: the same mouth shape and openness, the same eye openness and "
    "eyelid position, the same brow position, gaze direction, head angle and tilt, with the face at the same "
    "position and size in the frame. Keep the hair, hairline, ears, jewellery and anything in front of the face "
    "(hands, strands of hair, eyewear frames and lenses) as they are. The new face is well balanced and "
    "photogenic, with natural bone structure and features in proportion, and still a real person: never "
    "idealised, doll-like or retouched."
)

SKIN_MATCH_RULES = (
    "SKIN MATCH: the face, ears and neck are exactly the same colour, undertone and brightness as the hands, arms, "
    "chest and every other visible area of this person's skin, under the same light, shadows and colour cast as "
    "the rest of image 1. No colour step or blend line at the jaw, hairline or neck; no face lighter, pinker, "
    "greyer or more orange than the body."
)

PHOTO_REAL_RULES = (
    "PHOTOGRAPHIC, NOT RENDERED: real skin with visible pores, fine texture, tiny natural asymmetries and minor "
    "imperfections; the same focus, depth of field, sharpness, noise and film grain as the rest of image 1. No "
    "airbrushed, plastic, waxy or glowing skin, no over-sharpened or glossy eyes, no perfectly symmetrical face, "
    "no added makeup, no beauty filter, no CGI look."
)


def build(
    slot: str,
    *,
    face_refresh: bool = False,
    face_variation: bool = False,
    scene_variation: bool = False,
    remove_reference_upper_layers: bool = False,
) -> str:
    fmt = {"library": LIBRARY, "product": PRODUCT, "slot": SLOT_TEXT[slot]}
    if scene_variation:
        lines = [TASK_SCENE_VARIATION.format(**fmt, face=TASK_SCENE_FACE if face_variation or face_refresh else "")]
    else:
        lines = [(TASK_FACE_VARIATION if face_variation else TASK).format(**fmt)]
    if face_variation:
        lines += [FACE_RULE]
    if face_refresh:
        lines += [FACE_TASK_SCENE if scene_variation else FACE_TASK]
    complementary = SINGLE_UPPER_GARMENT_RULE if remove_reference_upper_layers else COMPLEMENTARY_RULE
    lines += [GARMENT_RULES.format(**fmt), HALLUCINATION_RULES.format(**fmt), complementary]
    if face_refresh:
        lines += [FACE_RULES, SKIN_MATCH_RULES, PHOTO_REAL_RULES]
    if scene_variation:
        lines += [rule.format(**fmt) for rule in SCENE_RULES]
    lines += [prompts.ADULT_RULE]
    return "\n".join(lines)


# The only forbidden_terms() FACE_RULES may contain: it names the photo's own expression to keep, not a look
FACE_ALLOWED_TERMS = {"expression"}


def face_blocks() -> tuple[str, ...]:
    return (FACE_TASK, FACE_TASK_SCENE, FACE_RULES, SKIN_MATCH_RULES, PHOTO_REAL_RULES)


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
