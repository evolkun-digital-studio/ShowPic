"""ShowPic's built-in style library: editorial streetwear photos used as style references.

Nothing is trained. On every on-model generation the worker sends one library photo as an extra input image
(labelled STYLE REFERENCE) and adds the written style guide plus that photo's scene to the prompt.
"""

import json
from functools import cache
from pathlib import Path

from app.ai import imaging

LIBRARY_DIR = Path(__file__).parent
IMAGES_DIR = LIBRARY_DIR / "images"
SETTINGS = ("studio", "outdoor", "indoor", "night")
BACK_POSES = {"back", "back_view", "looking_over_shoulder"}


@cache
def _data() -> dict:
    return json.loads((LIBRARY_DIR / "library.json").read_text(encoding="utf-8"))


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


def pick_reference(preset: dict, garment_meta: dict | None, seed: int) -> dict:
    """Back-print garments (or a back-view pose) get a `back` entry, everything else a `front` one. Entries that
    also match the preset's setting are preferred. Ties are broken by seed, so the same seed always returns the
    same entry and consecutive seeds walk through the matching entries."""
    side = "back" if _is_back(preset, garment_meta) else "front"
    pool = [e for e in load_library() if side in e["tags"]] or load_library()
    setting = _setting(preset, garment_meta)
    preferred = [e for e in pool if setting in e["tags"]] if setting else []
    pool = preferred or pool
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
