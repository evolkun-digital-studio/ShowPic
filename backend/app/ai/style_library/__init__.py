"""ShowPic's built-in style library: editorial streetwear photos used as style references.

Nothing is trained. On every on-model generation the worker sends one library photo as an extra input image
(labelled STYLE REFERENCE) and adds the written style guide plus that photo's scene and photography to the prompt.

Every entry carries a `photography` block (lens, distance, grade, pose, crop) that prompts.photography_lines turns
into CAMERA / COLOUR GRADE / POSE directives, and `match_strict` (false = the look is extreme enough that copying it
exactly would hurt product readability: the prompt then asks for the look, not an exact match). The values were
read by eye from each photo, helped by imaging.grade_stats for the grade; none come from EXIF (the files have none).
A `subject` block (hair, grooming, expression, gaze, head, body, hands, accessories, footwear, other garments,
props, background) describes how the subject is presented; prompts.subject_lines turns it into SUBJECT / STYLING /
BACKGROUND directives under style_strength match. It was read by eye from each photo, in frame-left / frame-right
terms, and describes a look, never the person.
The library is validated at import: a bad entry stops the API and the worker from starting, not one image.
"""

import io
import json
import re
from functools import cache
from pathlib import Path

from app.ai import imaging

LIBRARY_DIR = Path(__file__).parent
IMAGES_DIR = LIBRARY_DIR / "images"
SETTINGS = ("studio", "outdoor", "indoor", "night")
BACK_POSES = {"back", "back_view", "looking_over_shoulder"}

ENTRY_KEYS = {"id", "file", "framing", "angle", "setting", "light", "tags", "photography", "subject",
              "match_strict", "subject_gender"}  # fmt: skip
# Who the reference photo shows. "none" = no person in frame. prompts.pose_lines compares this with the shoot's
# chosen gender: same (or androgynous/none, or the customer left gender open) copies the pose, different adapts it.
SUBJECT_GENDERS = {"woman", "man", "androgynous", "none"}
# Closed vocabularies: prompts.photography_lines phrases these, so a new value needs a prompt change too
PHOTOGRAPHY_CHOICES = {
    "shutter_feel": {"static", "slight motion blur", "frozen flash"},
    "grain": {"none", "fine", "visible", "heavy"},
    "tint": {"green", "neutral", "magenta"},
    "contrast": {"low, flat", "medium", "high, punchy"},
    "fade": {"none", "slight lifted blacks", "strong matte fade"},
    "saturation": {"muted", "natural", "saturated"},
    "vignette": {"none", "soft", "deep"},
}
PHOTOGRAPHY_TEXT = ("subject_distance", "film_stock", "white_balance", "pose", "crop")  # free text
# true = the pose reads as strongly feminine or masculine (hands in the hair, lying propped on one elbow) and has to
# be adapted when the chosen model is another gender; false = it transfers as it is (standing, walking, hands in
# pockets). Only consulted when the genders differ at all.
PHOTOGRAPHY_BOOL = ("pose_gendered",)
PHOTOGRAPHY_KEYS = {"lens_mm", "aperture", *PHOTOGRAPHY_CHOICES, *PHOTOGRAPHY_TEXT, *PHOTOGRAPHY_BOOL}
# How the subject is presented, read by eye from the photo (prompts.subject_lines). All free text, all required:
# "none" / "not in frame" are written out, never left null. Describes a look, never the person: no ethnicity, skin
# tone, age or body, and garments by shape and colour only (no logos or lettering).
SUBJECT_KEYS = ("hair", "grooming", "expression", "gaze", "head", "body_orientation", "hands", "accessories",
                "footwear", "other_garments", "props", "background_detail")  # fmt: skip


class LibraryError(ValueError):
    pass


def validate_entry(e: dict) -> None:
    """Raise LibraryError naming the entry and the problem."""
    name = e.get("id", "?")

    def fail(msg: str):
        raise LibraryError(f"style library entry {name!r}: {msg}")

    if unknown := set(e) - ENTRY_KEYS:
        fail(f"unknown keys {sorted(unknown)}")
    if missing := ENTRY_KEYS - set(e):
        fail(f"missing keys {sorted(missing)}")
    if not isinstance(e["match_strict"], bool):
        fail("match_strict must be true or false")
    if e["subject_gender"] not in SUBJECT_GENDERS:
        fail(f"subject_gender {e['subject_gender']!r} is not one of {sorted(SUBJECT_GENDERS)}")
    ph = e["photography"]
    if not isinstance(ph, dict):
        fail("photography must be an object")
    if unknown := set(ph) - PHOTOGRAPHY_KEYS:
        fail(f"unknown photography keys {sorted(unknown)}")
    if missing := PHOTOGRAPHY_KEYS - set(ph):
        fail(f"missing photography keys {sorted(missing)}")
    if not (isinstance(ph["lens_mm"], int) and not isinstance(ph["lens_mm"], bool) and 6 <= ph["lens_mm"] <= 300):
        fail("photography.lens_mm must be a whole number of millimetres (6-300)")
    if not re.fullmatch(r"f/\d+(\.\d)?", str(ph["aperture"])):
        fail("photography.aperture must look like f/2.8")
    for key, allowed in PHOTOGRAPHY_CHOICES.items():
        if ph[key] not in allowed:
            fail(f"photography.{key} {ph[key]!r} is not one of {sorted(allowed)}")
    for key in PHOTOGRAPHY_TEXT:
        if not (isinstance(ph[key], str) and ph[key].strip()):
            fail(f"photography.{key} must be non-empty text")
    for key in PHOTOGRAPHY_BOOL:
        if not isinstance(ph[key], bool):
            fail(f"photography.{key} must be true or false")
    sub = e["subject"]
    if not isinstance(sub, dict):
        fail("subject must be an object")
    if unknown := set(sub) - set(SUBJECT_KEYS):
        fail(f"unknown subject keys {sorted(unknown)}")
    if missing := set(SUBJECT_KEYS) - set(sub):
        fail(f"missing subject keys {sorted(missing)}")
    for key in SUBJECT_KEYS:
        if not (isinstance(sub[key], str) and sub[key].strip()):
            fail(f"subject.{key} must be non-empty text")


def validate(data: dict) -> dict:
    ids = [e.get("id") for e in data["entries"]]
    if len(set(ids)) != len(ids):
        raise LibraryError("style library entry ids must be unique")
    for e in data["entries"]:
        validate_entry(e)
    return data


@cache
def _data() -> dict:
    return validate(json.loads((LIBRARY_DIR / "library.json").read_text(encoding="utf-8")))


def load_library() -> list[dict]:
    return _data()["entries"]


def style_guide() -> str:
    return _data()["style_guide"]


def get_entry(entry_id: str | None) -> dict | None:
    return next((e for e in load_library() if e["id"] == entry_id), None)


def _is_back(preset: dict, garment_meta: dict | None) -> bool:
    g = garment_meta or {}
    if g.get("view") == "back" or g.get("side") == "back" or g.get("back_print"):
        return True
    return preset.get("pose") in BACK_POSES or bool(preset.get("back"))


def _setting(preset: dict, garment_meta: dict | None) -> str | None:
    """studio / outdoor / indoor / night from the preset (or the look), if it has one."""
    for value in (preset.get("setting"), (garment_meta or {}).get("setting")):
        if value in SETTINGS:
            return value
    if "night" in (preset.get("slug") or ""):
        return "night"
    return {"studio": "studio", "lifestyle": "outdoor"}.get(preset.get("kind"))


def pick_reference(preset: dict, garment_meta: dict | None, seed: int, gender: str | None = None) -> dict:
    """Back-print garments (or a back-view pose) get a `back` entry, everything else a `front` one. Entries that
    also match the preset's setting are preferred, then entries that show the chosen gender - a reference whose
    subject already matches is better than one whose pose has to be adapted. Ties are broken by seed, so the same
    seed always returns the same entry and consecutive seeds walk through the matching entries.

    gender is the resolved look's gender ("woman" / "man" / ...); None or "any" means the customer left it open,
    so every entry stays in the pool."""
    side = "back" if _is_back(preset, garment_meta) else "front"
    pool = [e for e in load_library() if side in e["tags"]] or load_library()
    setting = _setting(preset, garment_meta)
    preferred = [e for e in pool if setting in e["tags"]] if setting else []
    pool = preferred or pool
    if gender and gender != "any":
        # an entry with no person, or an androgynous one, suits any chosen gender
        matching = [e for e in pool if e["subject_gender"] in (gender, "androgynous", "none")]
        pool = matching or pool
    return pool[seed % len(pool)]


def describe(entry: dict) -> str:
    return f"{entry['framing']}; camera {entry['angle']}; {entry['setting']}; {entry['light']}."


def library_png(entry: dict | str) -> bytes:
    """The entry's photo re-encoded (metadata stripped, max 2048 px). Cached in memory per process."""
    return _png(entry if isinstance(entry, str) else entry["id"])


@cache
def _png(entry_id: str) -> bytes:
    entry = get_entry(entry_id)
    if entry is None:
        raise KeyError(entry_id)
    png, _ = imaging.reencode((IMAGES_DIR / entry["file"]).read_bytes())
    return png


PREVIEW_MAX_SIDE = 640  # enough for the picker tile on a retina screen, far too small to be the editorial asset


def preview_webp(entry: dict | str) -> bytes:
    """A small, metadata-free WebP of the entry's photo, for the signed-in customer's picker. Not the asset: it is
    downscaled on purpose, so what the picker serves can never stand in for the library original."""
    return _preview_webp(entry if isinstance(entry, str) else entry["id"])


@cache
def _preview_webp(entry_id: str) -> bytes:
    img = imaging.load(library_png(entry_id)).convert("RGB")
    img.thumbnail((PREVIEW_MAX_SIDE, PREVIEW_MAX_SIDE), imaging.Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, "WEBP", quality=82, method=4)
    return buf.getvalue()


_data()  # validate at import: a broken library.json fails startup, not one image later
