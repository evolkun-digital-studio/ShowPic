"""The closed vocabulary of corrections. Everything a customer can cause to be written into an image request is here.

The interpreter may only choose keys; the sentences are ours. So no feedback, however it is worded, can add its own
instruction to a prompt, and every correction means "match the original garment", never "make it different".
"""

# category -> the rating button (generation_feedback.signals) it corresponds to
SIGNAL = {
    "garment": "incorrect_garment", "colour": "wrong_colour", "logo": "incorrect_logo", "sleeves": "wrong_sleeves",
    "fit": "incorrect_fit", "body": "unnatural_body", "fabric": "unrealistic_fabric", "lighting": "poor_lighting",
    "sharpness": "blurry",
}  # fmt: skip
CATEGORY = {signal: category for category, signal in SIGNAL.items()}
LABEL = {
    "garment": "Garment details", "colour": "Colour", "logo": "Logo or text", "sleeves": "Sleeves", "fit": "Fit",
    "body": "Body or hands", "fabric": "Fabric", "lighting": "Lighting", "sharpness": "Sharpness",
}  # fmt: skip

GENERAL = "general"
CORRECTION = {
    "garment": {
        GENERAL: "Match the original garment's cut, seams, print, pockets and fastenings",
        "missing_detail": "Restore the detail of the original garment that is missing",
        "added_detail": "Remove the detail that the original garment does not have",
        "wrong_neckline": "Restore the original collar or neckline",
        "wrong_pattern": "Restore the original pattern with its scale and placement",
        "wrong_pockets": "Restore the original pockets in number, shape and position",
        "wrong_fastening": "Restore the original buttons, zips and other fastenings",
    },
    "colour": {
        GENERAL: "Match the original garment exposure and colour",
        "too_bright": "Bring the garment down to the depth of colour of the original; it came out too light",
        "too_dark": "Bring the garment up to the brightness of the original; it came out too dark",
        "too_saturated": "Bring the colour down to the saturation of the original; it came out too strong",
        "faded": "Restore the full colour strength of the original; it came out washed out",
        "wrong_hue": "Restore the original hue; it came out as a different colour",
    },
    "logo": {
        GENERAL: "Preserve original logo geometry and lettering",
        "blurry": "Render the logo and lettering as crisply as on the original garment",
        "wrong_text": "Copy the original lettering exactly, letter by letter",
        "missing": "Restore the original logo or print that is missing",
        "added": "Remove the logo or print that the original garment does not have",
        "wrong_size": "Restore the original size of the logo or print",
        "wrong_position": "Restore the original position of the logo or print",
        "distorted": "Restore the original shape of the logo or print, not stretched or bent",
    },
    "sleeves": {
        GENERAL: "Match the original sleeves in length, width and cuff",
        "too_short": "Restore original full sleeve length; the sleeves came out too short",
        "too_long": "Shorten the sleeves to their original length; they came out too long",
        "too_wide": "Restore the original, narrower sleeve width",
        "too_tight": "Restore the original, wider sleeve width",
        "wrong_cuff": "Restore the original cuffs",
    },
    "fit": {
        GENERAL: "Match the original garment's looseness, shoulder drop and length",
        "too_tight": "Restore the original looser cut; it came out too tight",
        "too_loose": "Restore the original closer cut; it came out too loose",
        "too_short": "Restore the original garment length; it came out too short",
        "too_long": "Restore the original garment length; it came out too long",
    },
    "fabric": {
        GENERAL: "Match the original weave, weight and texture",
        "too_smooth": "Show the real weave and texture of the original; it came out too smooth",
        "wrong_texture": "Restore the original texture; it came out as a different material",
        "wrong_sheen": "Restore the original sheen",
        "wrong_folds": "Give the fabric natural folds that follow gravity and its real weight",
    },
    "lighting": {
        GENERAL: "Light the garment like everything else in the photograph",
        "too_bright": "Light the garment no more strongly than the rest of the photograph",
        "too_dark": "Light the garment as clearly as the rest of the photograph",
        "mismatched": "Match the direction and warmth of the light on the garment to the photograph",
    },
    "sharpness": {GENERAL: "Keep the garment in crisp focus with its stitching and edges resolved"},
    "body": {
        GENERAL: "Correct unnatural anatomy without changing the person",
        "hands": "Correct the hands: five separate, natural fingers on each",
        "limbs": "Correct doubled, missing or merged limbs",
    },
}  # fmt: skip
PROBLEMS = sorted({p for group in CORRECTION.values() for p in group})

LOCATION = {
    "left_sleeve": "on the left sleeve", "right_sleeve": "on the right sleeve", "cuffs": "at the cuffs",
    "collar": "at the collar", "chest": "on the chest", "back": "on the reverse side", "shoulders": "at the shoulders",
    "waist": "at the waist", "hem": "at the hem", "pocket": "at the pocket", "front_opening": "at the front opening",
}  # fmt: skip

# What feedback can never change, and what the customer is told about it
PROTECTED = {
    "model": "the model and face", "hair": "the hair", "pose": "the pose", "body_shape": "the body proportions",
    "background": "the background", "framing": "the camera angle and framing",
    "garment_design": "the garment's own design and colour",
}  # fmt: skip


def correction(category: str, problem: str, location: str | None = None) -> str:
    text = CORRECTION[category].get(problem) or CORRECTION[category][GENERAL]
    return f"{text} ({LOCATION[location]})" if location in LOCATION else text
