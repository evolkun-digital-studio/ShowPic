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
The committed seed is validated at import. Admin entries are validated on write and stored in Postgres;
runtime reads merge them with the seed without caching, in both API and worker processes.
"""

import io
import json
import re
import threading
from collections import OrderedDict
from concurrent.futures import Future
from functools import cache, lru_cache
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
    def __init__(self, message: str, field: str = "metadata"):
        super().__init__(message)
        self.field = field


def validate_entry(e: dict) -> None:
    """Raise LibraryError naming the entry and the problem."""
    name = e.get("id", "?")

    def fail(msg: str):
        field = msg.split()[0]
        if "keys [" in msg:
            key = msg.split("keys [", 1)[1].split("'", 2)[1]
            prefix = "photography." if "photography keys" in msg else "subject." if "subject keys" in msg else ""
            field = prefix + key
        raise LibraryError(f"style library entry {name!r}: {msg}", field)

    if unknown := set(e) - ENTRY_KEYS:
        fail(f"unknown keys {sorted(unknown)}")
    if missing := ENTRY_KEYS - set(e):
        fail(f"missing keys {sorted(missing)}")
    if not isinstance(e["id"], str) or not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,99}", e["id"]):
        fail("id must use lowercase letters, numbers, underscores or hyphens (1-100 characters)")
    for key in ("file", "framing", "angle", "setting", "light"):
        if not isinstance(e[key], str) or not e[key].strip():
            fail(f"{key} must be non-empty text")
    if not isinstance(e["tags"], list) or any(not isinstance(tag, str) or not tag.strip() for tag in e["tags"]):
        fail("tags must be a list of non-empty text")
    if not isinstance(e["match_strict"], bool):
        fail("match_strict must be true or false")
    if not isinstance(e["subject_gender"], str) or e["subject_gender"] not in SUBJECT_GENDERS:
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
        if not isinstance(ph[key], str) or ph[key] not in allowed:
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


def _rows():
    # Never cache DB reads: API and Celery processes must observe committed edits immediately.
    from sqlalchemy import select
    from app.db.models import StyleLibraryEntry
    from app.db.session import sync_session
    with sync_session() as db:
        return db.scalars(select(StyleLibraryEntry).order_by(StyleLibraryEntry.id)).all()


def load_library(include_retired: bool = False) -> list[dict]:
    return merge_entries(_rows(), include_retired)


def merge_entries(rows, include_retired: bool = False) -> list[dict]:
    entries = {e["id"]: e for e in _data()["entries"]}
    for row in rows:
        if row.retired and not include_retired:
            entries.pop(row.id, None)
        else:
            entries[row.id] = row.metadata_json
    return list(entries.values())


def original_photo(entry: dict) -> bytes:
    from app.core import storage
    # Object keys are server-generated and immutable. Seed filenames never come from admin input.
    if entry["file"].startswith("style-library/"):
        return storage.get_bytes(entry["file"])
    seed = next(e for e in _data()["entries"] if e["id"] == entry["id"])
    return (IMAGES_DIR / seed["file"]).read_bytes()


def style_guide() -> str:
    return _data()["style_guide"]


def get_entry(entry_id: str | None) -> dict | None:
    return next((e for e in load_library(include_retired=True) if e["id"] == entry_id), None)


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
    """Current photo, metadata stripped; fresh metadata selects a bounded per-photo PNG cache."""
    return _png(entry if isinstance(entry, str) else entry["id"])


PNG_CACHE_BYTES = 32 * 1024 * 1024
PNG_CACHE_ENTRIES = 4
_png_cache = OrderedDict()
_png_cache_lock = threading.Lock()
_png_inflight = {}


def _png(entry_id: str) -> bytes:
    entry = get_entry(entry_id)
    if entry is None:
        raise KeyError(entry_id)
    file = entry["file"]
    # Admin replacements always have a fresh immutable object key. Seed files can change during
    # development, so also include their resolved path, size and nanosecond modification time.
    stamp = None
    if not file.startswith("style-library/"):
        seed = next(e for e in _data()["entries"] if e["id"] == entry_id)
        path = (IMAGES_DIR / seed["file"]).resolve()
        stat = path.stat()
        stamp = (str(path), stat.st_size, stat.st_mtime_ns)
    key = (entry_id, file, stamp)
    # Same-photo requests share one encoding; different photos can still encode concurrently.
    # No database session is held here. Only encoded bytes are retained, never decoded image tensors.
    with _png_cache_lock:
        if key in _png_cache:
            _png_cache.move_to_end(key)
            return _png_cache[key]
        pending = _png_inflight.get(key)
        owner = pending is None
        if owner:
            pending = Future()
            _png_inflight[key] = pending
    if not owner:
        return pending.result()
    try:
        png, _ = imaging.reencode(original_photo(entry))
        with _png_cache_lock:
            if len(png) <= PNG_CACHE_BYTES:
                while _png_cache and (len(_png_cache) >= PNG_CACHE_ENTRIES
                        or sum(map(len, _png_cache.values())) + len(png) > PNG_CACHE_BYTES):
                    _png_cache.popitem(last=False)
                _png_cache[key] = png
        pending.set_result(png)
        return png
    except BaseException as error:
        pending.set_exception(error)
        raise
    finally:
        with _png_cache_lock:
            _png_inflight.pop(key, None)


PREVIEW_MAX_SIDE = 640  # big enough for a picker tile on a retina screen, far too small to be the editorial asset


def preview_webp(entry: dict | str) -> bytes:
    """A small, metadata-free WebP of the entry's photo, for the signed-in customer's picker. Downscaled on
    purpose: what the picker serves can never stand in for the library original."""
    if isinstance(entry, str):
        entry_id, entry = entry, get_entry(entry)
        if entry is None:
            raise KeyError(entry_id)
    return _preview_webp(entry["id"], entry["file"])


@lru_cache(maxsize=256)
def _preview_webp(entry_id: str, file: str) -> bytes:
    """Cached per photo, not per entry: building one costs seconds of CPU and the picker asks for all of them at once.
    Safe although admins edit entries at runtime, because replacing a photo always stores it under a new `file` key."""
    img = imaging.load(original_photo({"id": entry_id, "file": file}), jpeg_decode_max_side=2 * PREVIEW_MAX_SIDE)
    img.thumbnail((PREVIEW_MAX_SIDE, PREVIEW_MAX_SIDE), imaging.Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, "WEBP", quality=82, method=2)
    return buf.getvalue()


_data()  # validate at import: a broken library.json fails startup, not one image later
