"""Prompt building.

Two modes per shoot:
  realistic - our pre-written photographic prompt (realism rules + look options)  [default]
  custom    - the brand's own scene/model description
Every on-model shoot is also styled from one photo of the ShowPic style library (app.ai.style_library), sent as
the STYLE REFERENCE image. All modes always get the Apparel fidelity rules and the confirmed Apparel facts, so
accuracy never depends on what the user typed.

How closely the reference is followed is the shoot's style_strength (shoots.params["style_strength"]):
  match      - the reference's photography as hard directives (CAMERA / COLOUR GRADE / POSE) and its subject block as
               SUBJECT / STYLING / BACKGROUND (subject_lines: open look fields follow the reference, explicit picks
               win unless copy_look); the customer's camera and light picks are not sent, and the reference's grade
               replaces the neutral-grade rules [new default]
  light_only - the brand or preset sets scene, pose and camera; only the reference's light and grade are used
  loose      - the prompt as it was before style_strength existed (reference as mood, customer picks win). Shoots
               stored without style_strength are loose, so they regenerate exactly as before.
Custom mode keeps the brand's scene text, so match is treated as light_only there.
"""

import random

PROMPT_VERSION = "2026-12-23.3"
MAX_CUSTOM_PROMPT = 1000

FIDELITY_RULES = (
    "Apparel (most important): the first input image is the exact product being sold. Reproduce it exactly - "
    "same colour and shade, fabric and sheen, quilting or knit pattern, print and pattern scale, logo size, "
    "position and lettering, zips, buttons, pockets, stitching, collar, cuffs, length and fit. Do not redesign, "
    "recolour, simplify, add or remove any detail. The Apparel must fit the body naturally with real folds and "
    "creases where it bends."
)

# Anatomy and physical plausibility: every on-model image, whatever the grade
ANATOMY_RULES = (
    "PHOTO REALISM: this must look like an unretouched photograph from a real fashion shoot, not a render. "
    "Real human skin with visible pores, fine texture, slight redness and natural unevenness; no airbrushing, "
    "no beauty filter, no waxy or plastic skin. Natural, slightly asymmetric face with a relaxed, candid "
    "expression - not a perfect symmetrical stock-model face. Individual hair strands and a few flyaways. "
    "Anatomically correct hands with five fingers, relaxed and natural. Correct body proportions. Feet and "
    "shadows grounded on the floor with soft contact shadows. One consistent light direction on the model, "
    "Apparel and background. No CGI, no 3D render, no illustration, no doll-like features."
)
# Neutral grade: only when no style reference sets the grade (its COLOUR GRADE line replaces this entirely)
NEUTRAL_GRADE_RULES = (
    "COLOUR: true-to-life colours and white balance, moderate contrast, no HDR look, no oversaturation, no glow. "
    "Subtle natural lens depth of field and very fine film grain."
)


def realism_rules(styled: bool) -> list[str]:
    """ANATOMY_RULES always; NEUTRAL_GRADE_RULES only when no style reference supplies the grade."""
    return [ANATOMY_RULES] if styled else [ANATOMY_RULES, NEUTRAL_GRADE_RULES]


# The combined rules as they were before the split (PROMPT_VERSION 2026-12-18.1). Only the loose style strength
# uses them, so shoots stored before style_strength existed keep regenerating with exactly the same text.
LEGACY_REALISM_RULES = (
    "PHOTO REALISM: this must look like an unretouched photograph from a real fashion shoot, not a render. "
    "Real human skin with visible pores, fine texture, slight redness and natural unevenness; no airbrushing, "
    "no beauty filter, no waxy or plastic skin. Natural, slightly asymmetric face with a relaxed, candid "
    "expression - not a perfect symmetrical stock-model face. Individual hair strands and a few flyaways. "
    "Anatomically correct hands with five fingers, relaxed and natural. Correct body proportions. Feet and "
    "shadows grounded on the floor with soft contact shadows. One consistent light direction on the model, "
    "Apparel and background. True-to-life colours and white balance, moderate contrast, no HDR look, no "
    "oversaturation, no glow, no CGI, no 3D render, no illustration, no doll-like features. Subtle natural "
    "lens depth of field and very fine film grain."
)

# ---------------------------------------------------------------- look: outfit styling + model appearance
# Keys are the API values (ShootIn.look); texts go into the prompt. "any"/"auto" = not chosen.

STYLES = {
    "auto": "Style the rest of the outfit to suit the Apparel: current, wearable, not costume-like.",
    "korean_minimal": (
        "Korean street style: clean oversized silhouettes, neutral and muted tones, wide straight trousers or "
        "pleated trousers, minimal white or chunky sneakers, simple accessories, effortless and tidy."
    ),
    "baggy_streetwear": (
        "Gen Z baggy streetwear: very loose wide-leg or baggy jeans or cargo pants stacked at the ankle, chunky "
        "sneakers or skate shoes, beanie or cap, layered tee, relaxed slouchy fit."
    ),
    "goth_dark": (
        "Dark goth / 'gotham' aesthetic: all-black or charcoal palette, leather or distressed textures, silver "
        "rings and chains, combat or platform boots, moody styling."
    ),
    "hiphop": (
        "Hip-hop / rapper streetwear: oversized fit, statement sneakers, layered chains, fitted cap or durag-free "
        "hairstyle as chosen, baggy denim or track pants, confident stance."
    ),
    "y2k": (
        "Y2K revival: low-rise or baggy denim, small accessories, tinted sunglasses, playful colour accents, "
        "early-2000s energy."
    ),
    "old_money": (
        "Quiet luxury / old money: tailored trousers, loafers or clean leather shoes, knitwear, muted earth "
        "tones, polished and understated."
    ),
    "techwear": (
        "Techwear / gorpcore: technical fabrics, cargo trousers with straps, trail or hiking sneakers, crossbody "
        "bag, functional outdoor look."
    ),
    "athleisure": "Athleisure: joggers or leggings, performance sneakers, clean sporty layers, active and fresh.",
    "indo_western": (
        "Contemporary Indo-western: modern Indian silhouettes mixed with western pieces, kurta-style or "
        "straight-cut layers, juttis or clean sneakers, subtle traditional detail."
    ),
}
STYLE_LABELS = {
    "auto": "Auto",
    "korean_minimal": "Korean minimal",
    "baggy_streetwear": "Baggy streetwear",
    "goth_dark": "Goth / dark",
    "hiphop": "Hip-hop",
    "y2k": "Y2K",
    "old_money": "Quiet luxury",
    "techwear": "Techwear",
    "athleisure": "Athleisure",
    "indo_western": "Indo-western",
}
STYLE_RULE = (
    "Styling must never cover, hide, recolour or change the product Apparel; other pieces only complement it, "
    "and the product stays the hero of the image."
)
# Region and style are independent choices: a style never implies the model's ethnicity, and vice versa
STYLE_INDEPENDENT = "The styling is about clothing only and says nothing about the model's ethnicity or origin."

REGIONS = {
    "any": None,
    "south_asian": "South Asian",
    "east_asian": "East Asian",
    "southeast_asian": "Southeast Asian",
    "black": "Black / African or Afro-Caribbean descent",
    "middle_eastern": "Middle Eastern or North African",
    "latino": "Latino / Hispanic",
    "white": "White / European",
    "pacific_islander": "Pacific Islander",
    "mixed": "mixed heritage",
}
SKIN_TONES = {
    "any": None,
    "very_fair": "very fair",
    "fair": "fair",
    "light_medium": "light-medium",
    "medium": "medium / olive",
    "tan": "tan",
    "brown": "brown",
    "deep": "deep brown",
    "very_deep": "very deep",
}
SKIN_SWATCHES = {  # UI only, approximate
    "very_fair": "#F3DDCB",
    "fair": "#E8C4A6",
    "light_medium": "#D7A985",
    "medium": "#C08F67",
    "tan": "#A87A52",
    "brown": "#87573A",
    "deep": "#633F2A",
    "very_deep": "#3E2A1F",
}
GENDERS = {"any": None, "woman": "woman", "man": "man", "androgynous": "androgynous person"}
AGES = {
    "any": "adult aged 20-35",
    "18_24": "young adult aged 19-24",
    "25_34": "adult aged 25-34",
    "35_44": "adult aged 35-44",
    "45_plus": "adult aged 45-60",
}
AGE_LABELS = {"any": "Any adult", "18_24": "19-24", "25_34": "25-34", "35_44": "35-44", "45_plus": "45-60"}
BODY_TYPES = {
    "any": None,
    "slim": "slim build",
    "average": "average build",
    "athletic": "athletic build",
    "muscular": "muscular build",
    "curvy": "curvy build",
    "plus_size": "plus-size build",
    "tall": "tall, lean build",
}
HAIR = {
    "any": None,
    "buzz": "buzz cut",
    "textured_crop": "short textured crop",
    "wolf_cut": "wolf cut",
    "curtain_bangs": "curtain bangs",
    "long_straight": "long straight hair",
    "wavy": "shoulder-length wavy hair",
    "curly": "natural curly hair",
    "afro": "natural afro",
    "braids": "braids",
    "locs": "locs",
    "bob": "sleek bob",
    "bun": "slicked-back bun",
    "hijab": "wearing a hijab",
    "turban": "wearing a turban",
}
FACE_EXTRAS = {
    "freckles": "natural freckles",
    "stubble": "light stubble",
    "beard": "full groomed beard",
    "glasses": "wearing glasses",
    "piercings": "small facial piercings",
    "tattoos": "visible tattoos on arms or hands",
}
MAX_EXTRAS = 4

# Fields that vary_model randomises when left on "any". Religious head coverings are only used when chosen.
_VARY_POOLS = {
    "region": [k for k in REGIONS if k != "any"],
    "gender": [k for k in GENDERS if k != "any"],
    "body_type": [k for k in BODY_TYPES if k != "any"],
    "hair": [k for k in HAIR if k not in ("any", "hijab", "turban")],
}

FACE_RULES = (
    "Natural, believable face with individual features - not a generic model face. An ordinary-looking, "
    "approachable real person, minimal makeup; avoid the generic 'AI handsome' or 'AI beautiful' look. "
    "Render the skin tone accurately and naturally; never lighten or darken it."
)


def _label(key: str, text: str | None) -> str:
    if key == "any":
        return "Any"
    return (text or key)[0].upper() + (text or key)[1:]


def look_options() -> dict:
    """Keys + human labels for every look option, served by GET /v1/look-options."""

    def opts(table: dict, labels: dict | None = None) -> list[dict]:
        return [{"value": k, "label": (labels or {}).get(k) or _label(k, v)} for k, v in table.items()]

    return {
        "style": opts(STYLES, STYLE_LABELS),
        "region": opts(REGIONS),
        "skin_tone": [{**o, "swatch": SKIN_SWATCHES.get(o["value"])} for o in opts(SKIN_TONES)],
        "gender": opts(GENDERS),
        "age": opts(AGES, AGE_LABELS),
        "body_type": opts(BODY_TYPES),
        "hair": opts(HAIR),
        "extras": opts(FACE_EXTRAS),
        "max_extras": MAX_EXTRAS,
    }


# Camera and light per preset kind, appended in realistic mode
CAMERA = {
    "studio": (
        "CAMERA: shot on a full-frame DSLR, 85mm lens at f/5.6, ISO 100. Real photo studio: large softbox key "
        "light at 45 degrees with soft fill, seamless paper backdrop with a gentle floor shadow and faint paper "
        "texture."
    ),
    "lifestyle": (
        "CAMERA: shot on a full-frame mirrorless camera, 35mm lens at f/2.8, natural daylight (soft overcast or "
        "late-afternoon sun). Real location with ordinary imperfections - worn pavement, uneven walls, small "
        "details. Candid moment captured mid-movement, background softly out of focus."
    ),
    "flatlay": (
        "CAMERA: overhead product photo, 50mm lens at f/8, soft window light from one side. Real fabric "
        "surface texture and natural shadows under the Apparel. No model, no hands, no mannequin."
    ),
}

# Ordered catalogue shot list: each entry is one framing + camera angle + pose. The order is the catalogue
# priority, so a shoot of N images takes the first N - a 4-image shoot becomes hero / three-quarter / back /
# detail, a real product set rather than four random poses. build_prompt picks SHOTS[position].
SHOTS = [
    "SHOT: hero full-length catalogue frame. Camera straight-on at chest height, the whole body head to toe in "
    "frame, model facing camera with weight on one leg and arms relaxed. The apparel sharp, centred and the "
    "clear subject.",
    "SHOT: three-quarter view. Camera slightly above eye level, model turned about 45 degrees with one hand "
    "loosely in a pocket, showing the apparel's front and side together.",
    "SHOT: full-length back view. Camera straight-on at chest height, model facing away, showing the back "
    "seams, yoke and any back print or detail.",
    "SHOT: waist-up detail crop. Camera at chest height, model adjusting a cuff or collar; fabric texture, "
    "stitching, buttons and any logo clearly visible.",
    "SHOT: candid walking frame. Camera slightly low, model mid-step toward camera with a natural arm swing, "
    "the apparel caught in gentle motion.",
    "SHOT: side profile. Camera at eye level, model standing straight, showing the apparel's silhouette, "
    "length and fit from the side.",
    "SHOT: relaxed three-quarter back. Camera at eye level, model glancing over one shoulder, showing the "
    "side and back of the apparel together.",
    "SHOT: clean straight-on full-length. Camera at eye level, model standing tall with a soft natural "
    "expression, symmetrical framing, the apparel presented flat to camera.",
]


# Customer direction from the guided shoot flow. "auto" adds nothing. With style_strength loose these win over the
# style reference's angle and light (never over PRODUCT fidelity); see direction_lines_for.
CAMERA_ANGLES = {
    "auto": None,
    "front": "straight-on, eye level, model facing the camera, full garment front visible",
    "three_quarter": "three-quarter view, body turned about 45 degrees, eye level",
    "side": "side profile, body turned 90 degrees, eye level",
    "back": "from behind, model facing away (over-the-shoulder glance allowed), full garment back visible",
    "low_angle": "low angle, camera below waist height looking up at the model",
    "high_angle": "high angle, camera above head height looking down at the model",
    "wide_fisheye": "close, wide fisheye lens with strong edge curvature, garment centred and undistorted",
    "close_up": "tight crop from chest to waist on the garment, fabric texture and print sharp",
}
LIGHTS = {
    "auto": None,
    "studio_soft": "soft, even studio light from large softboxes, gentle shadows, clean colour",
    "daylight": "natural overcast daylight, soft shadows, true-to-life colour",
    "golden_hour": "warm low golden-hour sun, long soft shadows, warm film tone",
    "hard_sun": "bright midday sun, crisp hard shadows, saturated clean colour",
    "flash": "direct on-camera flash, crisp subject, darker falloff behind, editorial snapshot look",
    "night": "night, practical city lights and neon, model lit by a soft key, rich contrast",
}


def direction_lines(camera: str | None = None, light: str | None = None) -> list[str]:
    """CAMERA ANGLE / LIGHT lines for what the customer picked; empty for auto or unknown values."""
    out = []
    if CAMERA_ANGLES.get(camera or "auto"):
        out.append("CAMERA ANGLE (customer choice, overrides the style reference): " + CAMERA_ANGLES[camera] + ".")
    if LIGHTS.get(light or "auto"):
        out.append("LIGHT (customer choice, overrides the style reference): " + LIGHTS[light] + ".")
    return out


STYLE_STRENGTHS = ("match", "light_only", "loose")
DEFAULT_STYLE_STRENGTH = "match"  # new shoots (the API stores it); a stored shoot without one is "loose"


def style_strength_of(params: dict | None) -> str:
    """The shoot's style_strength; missing or unknown (shoots made before it existed) = loose."""
    value = (params or {}).get("style_strength")
    return value if value in STYLE_STRENGTHS else "loose"


def effective_style_strength(strength: str, mode: str) -> str:
    """Custom mode keeps the brand's own scene text, so the reference can set at most the light and grade."""
    return "light_only" if mode == "custom" and strength == "match" else strength


def direction_lines_for(strength: str, camera: str | None, light: str | None, styled: bool) -> list[str]:
    """The customer's camera/light lines for this style strength. With a style reference: match sends neither
    (the reference supplies both), light_only only the camera (the reference supplies the light), loose both.
    Without a style reference both are always sent."""
    if not styled or strength == "loose":
        return direction_lines(camera, light)
    if strength == "light_only":
        return direction_lines(camera, None)
    return []


def _Apparel_facts(Apparel: dict) -> list[str]:
    detected = Apparel.get("analysis") or {}
    confirmed = {
        "colour_names": [c for c in [detected.get("primary_colour"), *detected.get("secondary_colours", [])] if c],
        "material": detected.get("material"), "pattern": detected.get("pattern"),
        "must_keep": detected.get("distinctive_design_elements", []),
        **(Apparel.get("confirmed") or {}),
    }
    colours = confirmed.get("colour_names") or [c["hex"] for c in Apparel.get("colours", [])[:2]]
    facts = []
    if Apparel.get("category"):
        facts.append("type: " + Apparel["category"])
    if colours:
        facts.append("colour: " + ", ".join(colours))
    if confirmed.get("material"):
        facts.append("material: " + confirmed["material"])
    if confirmed.get("pattern"):
        facts.append("pattern: " + confirmed["pattern"])
    parts = []
    if facts:
        parts.append("Apparel facts: " + "; ".join(facts) + ".")
    if confirmed.get("must_keep"):
        parts.append("Must keep exactly: " + "; ".join(confirmed["must_keep"]) + ".")
    if confirmed.get("notes"):
        parts.append("Styling note from the brand: " + confirmed["notes"])
    return parts


def _brand_model_line(brand_model: dict) -> str:
    attrs = ", ".join(f"{k.replace('_', ' ')}: {v}" for k, v in (brand_model.get("attributes") or {}).items())
    line = "MODEL: the same real adult person as in the BRAND MODEL photos - keep their face, skin tone and hair."
    return line + (f" ({attrs})" if attrs else "")


# ---------------------------------------------------------------- provider input images
# Labels for each provider input image, in the fixed order the worker sends them
PRODUCT, BRAND_MODEL, STYLE_REFERENCE = "PRODUCT", "BRAND MODEL", "STYLE REFERENCE"
_LABEL_TEXT = {  # (one image, several images)
    PRODUCT: ("the PRODUCT Apparel", "the PRODUCT Apparel"),
    BRAND_MODEL: ("a BRAND MODEL photo", "BRAND MODEL photos"),
    STYLE_REFERENCE: ("the STYLE REFERENCE", "STYLE REFERENCES"),
}
STYLE_REFERENCE_RULE = (
    "STYLE REFERENCE: Copy only the photography from the style reference: pose, framing, camera angle, lens, "
    "location type, lighting, colour grade and film grain. Do NOT copy the person: generate a different adult "
    "model with a different face. Do NOT copy any clothing, logo, text or print from the style reference: the "
    "only garment graphics in the result come from the PRODUCT image. PRODUCT fidelity always wins over the "
    "style reference."
)
STYLE_MATCH_RULE = (
    "STYLE REFERENCE (image {n}): match its photography as closely as possible - lens compression, framing, crop, "
    "camera height and angle, pose and body language, light direction and quality, colour grade, contrast, fade, "
    "grain and vignette. The result should look like the same photographer shot it in the same session. Do NOT copy "
    "the person: a different adult model with a different face. Do NOT copy any clothing, logo, text or print from "
    "it. PRODUCT fidelity still wins over everything."
)
STYLE_LOOK_RULE = (  # match on an entry with match_strict false: the look, softened for product readability
    "STYLE REFERENCE (image {n}): take its photography as the look - framing, camera angle, pose, light and colour "
    "grade - but soften anything extreme (colour cast, distortion) so the PRODUCT stays fully readable and true to "
    "colour. Do NOT copy the person: a different adult model with a different face. Do NOT copy any clothing, logo, "
    "text or print from it. PRODUCT fidelity still wins over everything."
)
STYLE_REFERENCE_LIGHT_ONLY = (
    "From the style reference take only the light, colour grade and film look; the brand's scene sets the "
    "location, pose and framing."
)
ADULT_RULE = "Any person shown must be an adult."


# ---------------------------------------------------------------- photography directives (style_strength match)
GRADE_FIELD_ORDER = ("white_balance", "tint", "contrast", "fade", "saturation", "vignette", "grain", "film_stock")
_FADE = {
    "none": "clean deep blacks (no fade)",
    "slight lifted blacks": "slightly lifted blacks (matte fade)",
    "strong matte fade": "strongly lifted blacks (strong matte fade)",
}
_GRAIN = {"none": "no grain (clean digital)", "fine": "fine grain", "visible": "visible film grain",
          "heavy": "heavy film grain"}  # fmt: skip
_SATURATION = {"muted": "muted colours", "natural": "natural saturation", "saturated": "saturated colours"}
_SHUTTER = {
    "static": "",
    "slight motion blur": " Slight motion blur on moving background elements; the subject stays sharp.",
    "frozen flash": " Direct flash freezes the subject.",
}


def _grade_phrase(field: str, value: str) -> str | None:
    if field == "white_balance":
        return f"white balance {value}"
    if field == "tint":
        return f"{value} tint"
    if field == "contrast":
        return f"{value} contrast"
    if field == "fade":
        return _FADE[value]
    if field == "saturation":
        return _SATURATION[value]
    if field == "vignette":
        return "no vignette" if value == "none" else f"{value} vignette"
    if field == "grain":
        return _GRAIN[value]
    if field == "film_stock":  # "none" / "digital, ..." add nothing beyond the grain phrase
        return None if value == "none" or value.startswith("digital") else f"the look of {value}"
    raise KeyError(field)


def _depth_of_field(aperture: str) -> str:
    f = float(aperture.removeprefix("f/"))
    if f <= 2.8:
        return "Subject sharp, background softly out of focus."
    if f <= 5.6:
        return "Subject sharp, background slightly soft."
    return "Deep focus: subject and background both sharp."


# A pose transfers as it is unless the reference shows one gender, the customer chose another, AND the pose reads
# as strongly gendered. GENDERS maps the look value to the wording used in the prompt ("woman", "man", ...).
def pose_mode(entry: dict, look_gender: str | None) -> str:
    """"exact" (copy the reference's pose) or "adapted" (keep the framing, restage the stance)."""
    ref = entry.get("subject_gender", "none")
    if ref in ("androgynous", "none"):
        return "exact"
    if not look_gender or look_gender == "any" or look_gender == ref:
        return "exact"
    return "adapted" if entry["photography"].get("pose_gendered") else "exact"


def _gender_word(value: str) -> str:
    return GENDERS.get(value) or value


def pose_line(entry: dict, look_gender: str | None, how: str) -> str:
    """The POSE directive. Adapting keeps the photography and the body's orientation; only the stance changes."""
    ph = entry["photography"]
    if pose_mode(entry, look_gender) == "exact":
        return f"POSE ({how}): {ph['pose']}"
    ref, chosen = _gender_word(entry["subject_gender"]), _gender_word(look_gender or "person")
    return (
        f"POSE: the style reference shows a {ref} in a pose that reads as {ref}. Keep its framing, camera angle, "
        f"body orientation and energy, but adapt the stance and hand placement so they read naturally for a "
        f"{chosen}. Do not copy the reference's pose literally. Keep the Apparel fully visible and unobstructed. "
        f"For reference, the pose in the photo is: {ph['pose']}"
    )


def photography_lines(entry: dict, grade_only: bool = False, look_gender: str | None = None) -> list[str]:
    """The entry's photography block as hard CAMERA / COLOUR GRADE / POSE directives. grade_only: just COLOUR GRADE
    (light_only). Entries with match_strict false ask for the look, not an exact match."""
    ph = entry["photography"]
    strict = entry.get("match_strict", True)
    how = "match the style reference exactly" if strict else "follow the style reference, softened for the product"
    grade = ", ".join(p for f in GRADE_FIELD_ORDER if (p := _grade_phrase(f, ph[f])))
    keep = (
        "Reproduce this grade even though it is not neutral - it is the intended look, not a defect."
        if strict
        else "Keep the PRODUCT's true colours readable under this grade."
    )
    grade_line = f"COLOUR GRADE ({how}): {grade}. {keep}"
    if grade_only:
        return [grade_line]
    camera = (
        f"CAMERA ({how}): {ph['lens_mm']}mm lens at {ph['aperture']}; subject distance {ph['subject_distance']}; "
        f"crop {ph['crop']}. " + _depth_of_field(ph["aperture"]) + _SHUTTER[ph["shutter_feel"]]
    )
    return [camera, grade_line, pose_line(entry, look_gender, how)]


# ---------------------------------------------------------------- subject directives (style_strength match)
# The entry's `subject` block: how the person in the reference is presented. Each field is decided between the
# reference and the customer's look (see subject_source). The face and the person never come from the reference:
# region, skin tone, age, gender and body are the brand's choice (or left open), never the reference's.
SUBJECT_LINE_FIELDS = ("hair", "grooming", "expression", "gaze", "head", "body_orientation", "hands")
STYLING_LINE_FIELDS = ("other_garments", "footwear", "accessories", "props")
SUBJECT_FIELDS = (*SUBJECT_LINE_FIELDS, *STYLING_LINE_FIELDS, "background_detail")
# copy_look on: the reference wins these even over an explicit pick
COPY_LOOK_FIELDS = ("hair", "grooming", "accessories", "footwear", "other_garments")
# restaged rather than copied when the pose is gender-adapted (pose_mode "adapted")
ADAPTED_FIELDS = ("hair", "grooming", "hands")
PERSON_FIELDS = ("region", "skin_tone", "age", "gender", "body_type")  # never from the reference
_SUBJECT_WORD = {"hair": "hair", "grooming": "", "expression": "expression", "gaze": "gaze", "head": "head",
                 "body_orientation": "body", "hands": "hands", "other_garments": "other garments",
                 "footwear": "footwear", "accessories": "accessories", "props": "props"}  # fmt: skip
_OVERRIDE_LABEL = {"hair": "HAIR", "grooming": "GROOMING", "accessories": "ACCESSORIES", "footwear": "FOOTWEAR",
                   "other_garments": "OTHER GARMENTS"}  # fmt: skip
STYLING_REFERENCE_RULE = (
    "Shapes and colours only: no logo, lettering or print on any of these pieces. If any of them would cover or "
    "clash with the PRODUCT garment, leave it out - the PRODUCT wins."
)


def _customer_choice(field: str, look: dict) -> str | None:
    """What the customer's look says for this subject field, or None when it was left open."""
    style = look.get("style", "auto")
    extras = look.get("extras") or []
    styled = f"to suit the chosen {STYLE_LABELS[style]} styling (see the STYLING line)" if style != "auto" else None
    if field == "hair":
        return HAIR.get(look.get("hair", "any"))
    if field == "grooming":
        return ", ".join(FACE_EXTRAS[x] for x in extras if x != "glasses") or None
    if field == "accessories":
        parts = [FACE_EXTRAS["glasses"]] if "glasses" in extras else []
        return "; ".join([*parts, f"accessories {styled}"] if styled else parts) or None
    if field in ("footwear", "other_garments"):
        return f"{_SUBJECT_WORD[field]} {styled}" if styled else None
    return None  # expression, gaze, head, body, hands, props, background: no picker, the reference sets them


def subject_source(entry: dict, look: dict, *, copy_look: bool = False, brand_model: bool = False) -> dict:
    """Who sets each field, as recorded in generation_meta.subject_source. look is the resolved look
    (resolve_look / _resolve_look). Subject fields: "reference", "customer", "adapted" (the reference's, restaged
    for the chosen gender) or "brand_model" (hair and grooming come from the brand model's photos). Person fields
    (region, skin tone, age, gender, body): "customer", "open" or "brand_model" - never "reference"."""
    adapted = pose_mode(entry, None if brand_model else look.get("gender")) == "adapted"
    out = {}
    for f in SUBJECT_FIELDS:
        if brand_model and f in ("hair", "grooming"):
            out[f] = "brand_model"
        elif not (copy_look and f in COPY_LOOK_FIELDS) and _customer_choice(f, look):
            out[f] = "customer"
        else:
            out[f] = "adapted" if adapted and f in ADAPTED_FIELDS else "reference"
    for f in PERSON_FIELDS:
        out[f] = "brand_model" if brand_model else ("open" if look.get(f, "any") == "any" else "customer")
    return out


def subject_lines(entry: dict, look: dict, *, copy_look: bool, brand_model: bool = False) -> list[str]:
    """SUBJECT / STYLING / BACKGROUND directives from the entry's subject block (style_strength match only; the
    caller decides that). Where the customer's pick wins, the reference's value is still named and an override line
    follows it, so the later instruction is the operative one. A gender-adapted pose restages hair, grooming and
    hands instead of copying them."""
    sub = entry["subject"]
    strict = entry.get("match_strict", True)
    how = "match the style reference exactly" if strict else "follow the style reference, softened for the product"
    src = subject_source(entry, look, copy_look=copy_look, brand_model=brand_model)

    def phrase(f: str) -> str:
        return f"{_SUBJECT_WORD[f]} {sub[f]}".strip()

    subject = []
    if src["hair"] == "brand_model":
        subject.append("hair and grooming as in the BRAND MODEL photos")
    subject += [phrase(f) for f in SUBJECT_LINE_FIELDS if src[f] not in ("brand_model", "adapted")]
    lines = [f"SUBJECT ({how}): " + "; ".join(subject) + "."]
    if adapted := [f for f in ADAPTED_FIELDS if src[f] == "adapted"]:
        ref, chosen = _gender_word(entry["subject_gender"]), _gender_word(look["gender"])
        words = [_SUBJECT_WORD[f] or f for f in adapted]
        names = words[0] if len(words) == 1 else ", ".join(words[:-1]) + " and " + words[-1]
        lines.append(
            f"{names.upper()}: the style reference shows a {ref}. Keep the same mood and level of styling, "
            f"but restage the {names} so they read naturally for a {chosen}. Do not copy them literally. For "
            "reference, in the photo: " + "; ".join(f"{_SUBJECT_WORD[f] or f} {sub[f]}" for f in adapted) + "."
        )
    lines.append(f"STYLING ({how}): " + "; ".join(phrase(f) for f in STYLING_LINE_FIELDS) + ". "
                 + STYLING_REFERENCE_RULE)  # fmt: skip
    lines.append(f"BACKGROUND ({how}): {sub['background_detail']}.")
    for f, label in _OVERRIDE_LABEL.items():
        if src[f] == "customer":
            lines.append(
                f"{label}: {_customer_choice(f, look)} (the brand chose this; it replaces the style reference's "
                f"{_SUBJECT_WORD[f] or f})."
            )
    return lines


def style_reference_lines(
    style: dict | None,
    own_scene: bool = False,
    strength: str = "loose",
    image_no: int | None = None,
    look_gender: str | None = None,
) -> list[str]:
    """style = {"guide": str, "entry": library entry}. own_scene: the customer set scene/pose themselves.
    strength loose returns exactly the lines used before style_strength existed."""
    if not style:
        return []
    e = style["entry"]
    if strength == "match" and not own_scene:
        rule = STYLE_MATCH_RULE if e.get("match_strict", True) else STYLE_LOOK_RULE
        return [
            rule.format(n=image_no or "?"),
            "STYLE GUIDE: " + style["guide"],
            f"SCENE: {e['framing']}; camera {e['angle']}; {e['setting']}; {e['light']}.",
            *photography_lines(e, look_gender=look_gender),
        ]
    if strength == "light_only":
        return [
            STYLE_REFERENCE_RULE,
            "STYLE GUIDE: " + style["guide"],
            f"SCENE (light and film look only): {e['light']}.",
            STYLE_REFERENCE_LIGHT_ONLY,
            *photography_lines(e, grade_only=True),
        ]
    scene = (
        f"SCENE (light and film look only): {e['light']}."
        if own_scene
        else f"SCENE: {e['framing']}; camera {e['angle']}; {e['setting']}; {e['light']}."
    )
    light_only = STYLE_REFERENCE_LIGHT_ONLY if own_scene else ""
    return [STYLE_REFERENCE_RULE, "STYLE GUIDE: " + style["guide"], scene, light_only]


def _input_images_line(labels: list[str]) -> str:
    """'INPUT IMAGES: Image 1 is the PRODUCT Apparel. Images 2-3 are MODEL REFERENCES. ...'"""
    groups: list[list] = []  # [label, first, last], consecutive runs of one label
    for i, label in enumerate(labels, start=1):
        if groups and groups[-1][0] == label:
            groups[-1][2] = i
        else:
            groups.append([label, i, i])
    parts = []
    for label, first, last in groups:
        one, many = _LABEL_TEXT.get(label, (label, label))
        parts.append(f"Image {first} is {one}." if first == last else f"Images {first}-{last} are {many}.")
    return "INPUT IMAGES: " + " ".join(parts)


def _resolve_look(look: dict | None, position: int) -> dict:
    """Normalise a stored look (unknown/missing values fall back to 'any') and apply vary_model."""
    look = look or {}
    tables = {"region": REGIONS, "skin_tone": SKIN_TONES, "gender": GENDERS, "age": AGES,
              "body_type": BODY_TYPES, "hair": HAIR}  # fmt: skip
    out = {f: (look.get(f) if look.get(f) in t else "any") for f, t in tables.items()}
    out["style"] = look.get("style") if look.get("style") in STYLES else "auto"
    out["extras"] = [e for e in (look.get("extras") or []) if e in FACE_EXTRAS][:MAX_EXTRAS]
    out["vary_model"] = bool(look.get("vary_model"))
    if out["vary_model"]:
        # Each unset field walks its own fixed shuffle by image position, so neighbouring images are always
        # different people while the same shoot always regenerates the same people. Fixed choices stay fixed.
        for field, pool in _VARY_POOLS.items():
            if out[field] == "any":
                order = random.Random(field).sample(pool, len(pool))
                out[field] = order[position % len(order)]
    return out


APPEARANCE_FIELDS = ("region", "skin_tone", "gender", "age", "body_type", "hair")


def resolve_look(look: dict | None, position: int, *, brand_model: bool = False, flat: bool = False) -> dict:
    """The look actually used for the image at this position, as recorded in generation_meta.resolved_look:
    _resolve_look (vary_model applied, unknown values -> 'any'). Appearance fields are 'brand_model' when a brand
    model's photos set the person instead, and 'no_model' for flat lays. 'any' means the prompt left it open."""
    out = _resolve_look(look, position)
    if flat or brand_model:
        for f in APPEARANCE_FIELDS:
            out[f] = "no_model" if flat else "brand_model"
    return out


def _model_line(look: dict) -> str:
    subject = " ".join(p for p in (REGIONS[look["region"]], GENDERS[look["gender"]] or "person") if p)
    details = [
        AGES[look["age"]],  # always an adult age, even for "any"
        f"{SKIN_TONES[look['skin_tone']]} skin" if SKIN_TONES[look["skin_tone"]] else None,
        BODY_TYPES[look["body_type"]],
        HAIR[look["hair"]],
        *(FACE_EXTRAS[e] for e in look["extras"]),
    ]
    return f"MODEL: a real {subject}, " + ", ".join(d for d in details if d) + ". " + FACE_RULES


def _styling_line(style: str) -> str:
    line = "STYLING: " + STYLES[style] + " " + STYLE_RULE
    return line if style == "auto" else line + " " + STYLE_INDEPENDENT


def _model_explicitly_set(look: dict) -> bool:
    fields = ("region", "skin_tone", "gender", "age", "body_type", "hair")
    return any(look[f] != "any" for f in fields) or bool(look["extras"]) or look["vary_model"]


def build_prompt(
    preset: dict,
    Apparel: dict,
    brand_model: dict | None,
    mode: str = "realistic",
    custom_prompt: str | None = None,
    position: int = 0,
    look: dict | None = None,
    image_labels: list[str] | None = None,
    style: dict | None = None,
    style_strength: str = "loose",
    copy_look: bool = False,
) -> str:
    """position varies the pose (and, with look.vary_model, the person) between images of one shoot.
    A brand model overrides the look's appearance fields; the look's styling still applies.
    image_labels names each provider input image in order (PRODUCT first).
    style = {"guide": library style guide, "entry": chosen library entry} when a STYLE REFERENCE image is sent:
    in realistic mode it sets pose, framing, angle, setting and light; in custom mode only light and film look.
    style_strength (match / light_only / loose, see the module docstring) sets how closely the reference is followed;
    loose builds exactly the prompt of PROMPT_VERSION 2026-12-18.1.
    Under match (realistic mode) the reference's subject block adds SUBJECT / STYLING / BACKGROUND lines after the
    MODEL and STYLING lines (subject_lines). copy_look (shoots.params["copy_look"]) lets the reference's hair,
    grooming, accessories, footwear and other garments win over the customer's picks; the MODEL and STYLING lines
    then leave those picks out so the prompt does not contradict itself."""
    labels = image_labels or []
    kind = preset.get("kind", "studio")
    flat = kind == "flatlay"
    style = None if flat else style
    strength = effective_style_strength(style_strength, mode)
    image_no = labels.index(STYLE_REFERENCE) + 1 if STYLE_REFERENCE in labels else None
    # loose (incl. every shoot stored before style_strength existed) keeps the pre-split rules, with or without a
    # style reference, so old shoots regenerate with exactly the same text
    realism = [LEGACY_REALISM_RULES] if style_strength == "loose" else realism_rules(styled=bool(style))
    lk = _resolve_look(look, position)
    head = [_input_images_line(labels)] if len(labels) > 1 else []  # only worth saying with extra images

    if mode == "custom" and custom_prompt:
        # Only what the user explicitly chose is added; their scene text wins on scene and mood
        extra = []
        if not flat:
            if not brand_model and _model_explicitly_set(lk):
                extra.append(_model_line(lk))
            if lk["style"] != "auto":
                extra.append(_styling_line(lk["style"]))
            if extra:
                extra.append("If anything above conflicts with the brand's scene, the scene wins on setting and mood.")
        parts = [
            *head,
            "SCENE (from the brand): " + custom_prompt.strip(),
            *style_reference_lines(style, own_scene=True, strength=strength, image_no=image_no),
            *extra,
            FIDELITY_RULES,
            *_Apparel_facts(Apparel),
            STYLE_RULE if flat else "",
            # keep realism + adult model even for custom prompts; the user's scene wins on everything else
            *realism,
            "" if flat else ADULT_RULE,
        ]
    else:
        # A brand model's own photos set the person, so the reference's pose is never restaged for a gender
        gender = None if brand_model else lk["gender"]
        subject = (
            subject_lines(style["entry"], lk, copy_look=copy_look, brand_model=bool(brand_model))
            if style and strength == "match"
            else []
        )
        copying = bool(subject) and copy_look
        # copy_look: the reference sets hair, grooming and the outfit, so the customer's picks for those leave the
        # MODEL and STYLING lines (the person - region, skin tone, age, gender, body - always stays the brand's)
        model_look = dict(lk, hair="any", extras=[]) if copying else lk
        styling = "STYLING: " + STYLE_RULE if copying else _styling_line(lk["style"])
        if style and strength != "light_only":  # the library photo sets the scene, camera and pose
            scene = style_reference_lines(style, strength=strength, image_no=image_no, look_gender=gender)
            pose = ""
        elif style:  # light_only: the preset sets scene, camera and pose; the library photo only light and grade
            scene = [
                "SCENE: " + preset.get("prompt_template", "").strip(),
                CAMERA.get(kind, CAMERA["studio"]),
                *style_reference_lines(style, own_scene=True, strength=strength, image_no=image_no),
            ]
            pose = SHOTS[position % len(SHOTS)]
        else:
            scene = ["SCENE: " + preset.get("prompt_template", "").strip(), CAMERA.get(kind, CAMERA["studio"])]
            pose = "" if flat else SHOTS[position % len(SHOTS)]
        parts = [
            *head,
            *scene,
            "" if flat else (_brand_model_line(brand_model) if brand_model else _model_line(model_look)),
            STYLE_RULE if flat else styling,
            *subject,
            pose,
            FIDELITY_RULES,
            *_Apparel_facts(Apparel),
            *([] if flat else realism),
            "" if flat or not style else ADULT_RULE,
        ]
    return "\n".join(p for p in parts if p)
