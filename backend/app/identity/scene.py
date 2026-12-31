"""What the reference photograph shows of its person's head, which of the selected model's photos fit it, and which
photographs a customer may combine with a model. Read from the library's reviewed metadata and the photo's own pixels.
"""

import hashlib
import io
from dataclasses import dataclass

import numpy as np
from PIL import Image

from app.ai import style_library
from app.identity import faces
from app.locked import preflight

HIDDEN_WORDS = ("not visible", "not in frame", "turned away", "above the top edge")
OUT_OF_FRAME_WORDS = ("not in frame", "cropped above", "above the top edge")

REASONS = {
    "head_unclear": "This photo can't be used with a chosen model yet.",
    "model_photo_mismatch": "This photo shows a {shown}. Choose a {wanted} photo for this model.",
    **preflight.REASONS,
}


@dataclass(frozen=True)
class Head:
    """visible: a face was measured. hidden: the reviewed description says the face cannot be seen (from behind,
    under a cap, outside the frame). unclear: neither, so nothing about the face may be claimed."""

    state: str
    in_frame: bool
    face: faces.Face | None = None


_measured: dict[str, tuple] = {}  # photo sha256 -> its faces; a few hundred small tuples at most
_has_face: dict[str, bool] = {}  # library file -> a face is found on its preview


def _faces_of(sha: str, png: bytes) -> tuple:
    if sha not in _measured:
        with Image.open(io.BytesIO(png)) as im:
            _measured[sha] = tuple(faces.locate_all(np.asarray(im.convert("RGB"))))
    return _measured[sha]


def _described_hidden(entry: dict) -> bool:
    expression = str(entry.get("subject", {}).get("expression", "")).lower()
    return any(w in expression for w in HIDDEN_WORDS)


def head_usable(entry: dict) -> bool:
    """False when the photo should show a face but none can be measured: the reference person could then not be taken
    out of the picture, so the pair is refused before any charge. Uses the small preview, measured once per photo."""
    if _described_hidden(entry):
        return True
    if entry["file"] not in _has_face:
        with Image.open(io.BytesIO(style_library.preview_webp(entry))) as im:
            _has_face[entry["file"]] = bool(faces.locate_all(np.asarray(im.convert("RGB"))))
    return _has_face[entry["file"]]


def head_of(entry: dict, master_png: bytes) -> Head:
    subject = entry.get("subject", {})
    words = " ".join(str(subject.get(k, "")).lower() for k in ("expression", "gaze", "head"))
    in_frame = not any(w in words for w in OUT_OF_FRAME_WORDS)
    if _described_hidden(entry):
        return Head("hidden", in_frame)
    found = _faces_of(hashlib.sha256(master_png).hexdigest(), master_png)
    if found:  # a portrait printed on the garment can be larger than the person's own face, but sits below it
        real = [f for f in found if f.box[2] >= 0.5 * found[0].box[2]]
        return Head("visible", True, min(real, key=lambda f: f.box[1]))
    return Head("unclear", in_frame)


def pick(heads: list, head: Head) -> list:
    """The model photos to send: the main portrait, plus the view closest to the scene's head angle when that is
    nearer than the portrait. From behind: the back of the model's head. heads: assets with viewing_angle and quality
    (yaw), the main portrait first."""
    if not heads:
        return []
    main = heads[0]
    if head.state == "hidden":
        back = next((h for h in heads if h.viewing_angle == "back"), None)
        return [back] if back is not None and head.in_frame else [main]
    if head.face is None:
        return [main]
    yaw = head.face.yaw
    angled = [h for h in heads[1:] if h.viewing_angle != "back" and h.quality.get("yaw") is not None]
    best = min(angled, key=lambda h: abs(h.quality["yaw"] - yaw), default=None)
    gain = abs((main.quality.get("yaw") or 0) - yaw) - abs(best.quality["yaw"] - yaw) if best else 0
    return [main, best] if gain > 0.06 else [main]


def filters(entry: dict) -> list[str]:
    """Picker filters, from the library's reviewed fields only."""
    tags = {t.lower().replace("-", "_").replace(" ", "_") for t in entry.get("tags", [])}
    framing, setting = entry.get("framing", "").lower(), entry.get("setting", "").lower()
    head = str(entry.get("subject", {}).get("head", "")).lower()
    seated = "seated" in tags or "seated" in framing or "sitting" in framing
    lying = "lying" in tags or "lying" in framing
    studio = "studio" in tags or "seamless" in setting
    out = ["full_body" if preflight.reach(entry) == "full" else "half_body"]
    if seated:
        out.append("sitting")
    elif not lying:
        out.append("standing")
    if "profile" in head or "side" in tags or "side-on" in framing:
        out.append("side_profile")
    out.append("studio" if studio else "lifestyle")
    if "outdoor" in tags:
        out.append("outdoor")
    if not studio and ("street" in tags or any(w in setting for w in ("street", "pavement", "alley", "graffiti", "court"))):
        out.append("streetwear")
    return out


@dataclass(frozen=True)
class Verdict:
    compatible: bool
    reason: str | None = None
    message: str | None = None


def compatible(collection: str, category: str | None, garment_meta: dict | None, entry: dict | None,
               source_count: int = 1) -> Verdict:  # fmt: skip
    """The garment rules of Option 1 plus: the body in the photograph stays, so it has to suit the selected model."""
    d = preflight.decide(category, garment_meta, entry, source_count)
    if not d.compatible:
        return Verdict(False, d.reason, d.message)
    shown = entry.get("subject_gender")
    wanted = "man" if collection == "male" else "woman"
    if shown in ("man", "woman") and shown != wanted:
        name = {"man": "men's", "woman": "women's"}[wanted]
        return Verdict(False, "model_photo_mismatch",
                       REASONS["model_photo_mismatch"].format(shown=shown, wanted=name))  # fmt: skip
    if not head_usable(entry):
        return Verdict(False, "head_unclear", REASONS["head_unclear"])
    return Verdict(True)
