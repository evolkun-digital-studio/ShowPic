"""Shoot Option 2 for one image: what is sent, how the result is finished, and what is known about it afterwards.

plan()   - checks the pair again, removes the reference person's face from the photograph, picks the model photos
finish() - result back on the photograph's own pixel grid, background restored, grain matched
report() - the QualityReport. Nothing is called verified that was not measured, and a similarity score only counts as
           verified once a threshold was set on reviewed photos (settings.identity_match_threshold).
"""

import hashlib
import io
import logging
from dataclasses import dataclass, field

import numpy as np
from PIL import Image

from app.ai import colour, style_library
from app.contracts.quality import QAVerdict, QualityCheck, QualityReport
from app.core.config import settings
from app.identity import PIPELINE_VERSION, faces, prompt, protect, scene
from app.locked import canvas, preflight, refine
from app.locked.verify import PENDING_P3_CHECKS

log = logging.getLogger("identity.engine")
PRODUCER = "identity.engine@1"
WRONG_PERSON = "The generated face did not match the selected model, so this image was not delivered"


class IdentityRefused(Exception):
    """This cannot be generated. Never retried, never replaced by another person."""


def sha256(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _png(rgb: np.ndarray | Image.Image) -> bytes:
    im = rgb if isinstance(rgb, Image.Image) else Image.fromarray(rgb)
    buf = io.BytesIO()
    im.save(buf, format="PNG", icc_profile=colour.srgb_icc())
    return buf.getvalue()


def _rgb(png: bytes) -> np.ndarray:
    with Image.open(io.BytesIO(png)) as im:
        return np.asarray(im.convert("RGB"))


@dataclass
class ModelImage:
    """One approved identity image: bytes as stored, checked against the hash recorded at approval."""

    viewing_angle: str
    quality: dict
    sha256: str
    png: bytes


@dataclass
class IdentityPlan:
    entry_id: str
    category: str | None
    master_png: bytes
    placement: canvas.Placement
    base_png: bytes
    mask_png: bytes | None
    prompt: str
    head: scene.Head
    model_images: list[ModelImage]
    portrait: ModelImage
    garment_sha256: str
    meta: dict = field(default_factory=dict)

    @property
    def labels(self) -> list[str]:
        return [prompt.LIBRARY, prompt.PRODUCT, *([prompt.MODEL] * len(self.model_images))]


@dataclass
class Finished:
    png: bytes
    size: tuple[int, int]
    face: faces.Face | None
    faces_found: int
    background: dict
    grain: dict


def plan(entry: dict | None, collection: str, category: str | None, garment_meta: dict | None, garment_png: bytes,
         model_images: list[ModelImage]) -> IdentityPlan:  # fmt: skip
    verdict = scene.compatible(collection, category, garment_meta, entry)
    if not verdict.compatible:
        raise IdentityRefused(f"incompatible_reference: {verdict.reason}")
    if not model_images or model_images[0].viewing_angle == "back":
        raise IdentityRefused("identity_input_missing: this model has no approved portrait")
    for m in model_images:
        if sha256(m.png) != m.sha256:
            raise IdentityRefused("identity_input_changed: a stored model photo is not the approved one")
    master_png = style_library.library_png(entry)
    master = _rgb(master_png)
    head = scene.head_of(entry, master_png)
    if head.state == "unclear":  # never send a photograph whose own face could not be taken out
        raise IdentityRefused("head_unclear: the reference person's face could not be located")
    chosen = scene.pick(model_images, head)
    sent = faces.remove_identity(master, head.face) if head.face is not None else master
    p = canvas.place((master.shape[1], master.shape[0]), settings.locked_canvas)
    slot = preflight.decide(category, garment_meta, entry).slot
    layers = preflight.has_visible_upper_underlayer(entry, slot)
    return IdentityPlan(
        entry_id=entry["id"], category=category, master_png=master_png, placement=p,
        base_png=_png(canvas.to_canvas(Image.fromarray(sent), p)), mask_png=None,
        prompt=prompt.build(entry, slot, views=[m.viewing_angle for m in chosen], hidden=head.state == "hidden",
                            remove_upper_layers=layers, garment_meta=garment_meta),
        head=head, model_images=chosen, portrait=model_images[0], garment_sha256=sha256(garment_png),
        meta={
            "pipeline_version": PIPELINE_VERSION,
            "prompt_version": prompt.PROMPT_VERSION,
            "slot": slot,
            "master_sha256": sha256(master_png),
            "master_size": [master.shape[1], master.shape[0]],
            "canvas": p.size_str,
            "canvas_box": list(p.box),
            "head": head.state,
            "head_yaw": head.face.yaw if head.face else None,
            "reference_face_removed": head.face is not None,
            "model_views": [m.viewing_angle for m in chosen],
        },
    )  # fmt: skip


def finish(ip: IdentityPlan, provider_png: bytes) -> Finished:
    with Image.open(io.BytesIO(provider_png)) as r:
        out = np.asarray(canvas.from_canvas(colour.to_srgb(r).convert("RGB"), ip.placement))
    master = _rgb(ip.master_png)
    near = ip.head.face.box if ip.head.face else None
    found = faces.locate_all(out)
    face = faces.locate(out, near) or (found[0] if found and ip.head.state != "hidden" else None)
    background: dict = {"applied": False, "reason": "off", "agree": None}
    if settings.identity_restore_background:
        try:
            out, background = protect.restore_background(
                master, out, master_sha=ip.meta["master_sha256"], master_png=ip.master_png, category=ip.category,
                master_face=ip.head.face, image_face=face,
                # a hidden head has no box to keep out of the restore unless it is outside the frame
                head_known=ip.head.face is not None or not ip.head.in_frame,
            )  # fmt: skip
        except Exception as exc:  # finishing never costs the image
            log.exception("background restore skipped")
            background = {"applied": False, "reason": f"error: {type(exc).__name__}", "agree": None}
    grain: dict = {"applied": False}
    if settings.locked_grain_match:
        try:
            seed = int(sha256(f"{ip.meta['master_sha256']}:{ip.garment_sha256}".encode())[:8], 16)
            res, grain = refine.match_grain(master.astype(np.float32), out.astype(np.float32),
                                            np.ones(out.shape[:2], bool), seed)  # fmt: skip
            out = np.rint(res).astype(np.uint8)
        except Exception as exc:
            log.exception("grain match skipped")
            grain = {"applied": False, "reason": f"error: {type(exc).__name__}"}
    return Finished(_png(out), (out.shape[1], out.shape[0]), face, len(found), background, grain)


def _check(name, verdict, reason="", *, mandatory=True, metric=None, threshold=None, calibrated=False):
    return QualityCheck(name, verdict, mandatory, reason, metric, threshold, calibrated, PRODUCER)


def _identity(ip: IdentityPlan, out: np.ndarray, fin: Finished) -> list[QualityCheck]:
    P, F, U, NA = QAVerdict.PASS, QAVerdict.FAIL, QAVerdict.UNKNOWN, QAVerdict.NOT_APPLICABLE
    if ip.head.state == "hidden":
        if fin.faces_found and ip.head.in_frame:
            return [_check("identity_match", U, "The face is hidden in the reference photo but one was found here")]
        return [_check("identity_match", NA, "The face cannot be seen in this photo")]
    accept, reject = settings.identity_match_threshold, settings.identity_reject_threshold
    portrait = _rgb(ip.portrait.png)
    model_face = faces.locate(portrait)
    score, why = faces.similarity(portrait, model_face, out, fin.face)
    if score is None:
        return [_check("identity_match", U, f"The face could not be compared with the selected model: {why}")]
    master = _rgb(ip.master_png)
    other, _ = faces.similarity(master, ip.head.face, out, fin.face)
    if other is not None and other > max(score, reject):
        checks = [_check("identity_match", F, "The face is closer to the person in the reference photo than to the model",
                         metric=score, threshold=reject)]  # fmt: skip
    elif score < reject:
        checks = [_check("identity_match", F, "The face is not the selected model's", metric=score, threshold=reject)]
    elif accept is None:
        checks = [_check("identity_match", U, "Measured, but no threshold was set on reviewed photos yet: compare by eye",
                         metric=score)]  # fmt: skip
    else:
        ok = score >= accept
        checks = [_check("identity_match", P if ok else U, "" if ok else "Similar, but below the reviewed threshold",
                         metric=score, threshold=accept, calibrated=True)]  # fmt: skip
    if other is not None:
        checks.append(_check("reference_person_similarity", NA, "Informational: similarity to the person in the reference photo",
                             mandatory=False, metric=other))  # fmt: skip
    return checks


def _head_position(ip: IdentityPlan, fin: Finished) -> QualityCheck:
    name = "head_position"
    if ip.head.state == "hidden":
        return _check(name, QAVerdict.NOT_APPLICABLE, "The face cannot be seen in this photo")
    if ip.head.face is None or fin.face is None:
        return _check(name, QAVerdict.UNKNOWN, "No face could be measured in one of the two images")
    overlap = round(refine._iou(ip.head.face.box, fin.face.box), 3)
    a, b = ip.head.face.yaw, fin.face.yaw
    if overlap < 0.2 or (a * b < 0 and abs(a - b) > 0.2):
        return _check(name, QAVerdict.FAIL, "The head moved or points another way than in the reference photo", metric=overlap)
    if overlap >= 0.5 and abs(a - b) <= 0.12:
        return _check(name, QAVerdict.PASS, metric=overlap, threshold=0.5)
    return _check(name, QAVerdict.UNKNOWN, "The head is not exactly where it was: compare by eye", metric=overlap)


def _skin(out: np.ndarray, face: faces.Face | None) -> QualityCheck:
    """Colour step between the face and the neck right below it. For the reviewer; a scarf or beard also shows here."""
    name = "face_neck_colour"
    if face is None:
        return _check(name, QAVerdict.UNKNOWN, "No face was measured", mandatory=False)
    x, y, w, h = face.box
    lab, skin = refine._lab(out.astype(np.float32)), refine.skin_likelihood(out) > 0.5
    cheeks = (slice(int(y + 0.45 * h), int(y + 0.85 * h)), slice(int(x + 0.15 * w), int(x + 0.85 * w)))
    neck = (slice(int(y + 1.08 * h), int(y + 1.35 * h)), slice(int(x + 0.25 * w), int(x + 0.75 * w)))
    if skin[cheeks].sum() < 200 or skin[neck].sum() < 200:
        return _check(name, QAVerdict.UNKNOWN, "The neck is covered or too small to measure", mandatory=False)
    gap = np.median(lab[cheeks][skin[cheeks]], axis=0) - np.median(lab[neck][skin[neck]], axis=0)
    return _check(name, QAVerdict.NOT_APPLICABLE, "Informational: colour difference (a*b*) between face and neck",
                  mandatory=False, metric=round(float(np.linalg.norm(gap[1:])), 2))  # fmt: skip


def report(ip: IdentityPlan, fin: Finished, *, expected_master_png: bytes, expected_garment_png: bytes,
           expected_model_shas: set[str], colour_score: float | None) -> QualityReport:  # fmt: skip
    """expected_*: what the customer selected, read again independently of the plan."""
    P, F, U, NA = QAVerdict.PASS, QAVerdict.FAIL, QAVerdict.UNKNOWN, QAVerdict.NOT_APPLICABLE
    out = _rgb(fin.png)

    def bound(name, ok, why):
        return _check(name, P if ok else F, "" if ok else why)

    size = tuple(ip.meta["master_size"])
    checks = [
        bound("library_photo_bound", ip.meta["master_sha256"] == sha256(expected_master_png),
              "The photograph used was not the selected one"),
        bound("garment_bound", ip.garment_sha256 == sha256(expected_garment_png),
              "The garment sent was not the customer's uploaded garment"),
        bound("model_bound", bool(ip.model_images) and all(m.sha256 in expected_model_shas for m in ip.model_images),
              "The model photos sent were not the selected model's"),
        bound("framing_preserved", fin.size == size, f"The image is {fin.size}, the photograph is {size}"),
        *_identity(ip, out, fin),
        _head_position(ip, fin),
    ]  # fmt: skip
    expected = len(scene._faces_of(ip.meta["master_sha256"], ip.master_png))
    if fin.faces_found > max(1, expected):
        checks.append(_check("no_extra_faces", U, f"{fin.faces_found} faces were found, {expected} in the photograph"))
    if fin.face is not None:
        q = faces.measure(out[max(0, fin.face.box[1] - fin.face.box[3]) : fin.face.box[1] + 2 * fin.face.box[3],
                              max(0, fin.face.box[0] - fin.face.box[2]) : fin.face.box[0] + 2 * fin.face.box[2]])  # fmt: skip
        checks.append(_check("face_sharpness", NA, "Informational: sharpness of the face", mandatory=False,
                             metric=q.get("sharpness")))  # fmt: skip
    checks.append(_skin(out, fin.face))
    agree = fin.background.get("agree")
    if agree is None:
        checks.append(_check("background_preserved", U, f"Not measured ({fin.background.get('reason')})", mandatory=False))
    else:
        checks.append(_check("background_preserved", P if agree >= 0.9 else U, "" if agree >= 0.9 else
                             "Part of the background was redrawn: compare by eye", mandatory=False, metric=agree,
                             threshold=0.9))  # fmt: skip
    checks += [_check(k, U, v) for k, v in PENDING_P3_CHECKS.items() if k.startswith("garment_")]
    checks.append(_check("appearance_by_eye", U, "Expression, eyes, hairline, hands and light are not measured: compare by eye",
                         mandatory=False))  # fmt: skip
    if colour_score is not None:
        checks.append(QualityCheck("legacy_colour_score", NA, False, "Informational: uncalibrated garment colour similarity",
                                   colour_score, producer="ai.qa"))  # fmt: skip
    return QualityReport(tuple(checks))


def wrong_person(quality_report: dict) -> bool:
    return any(c["name"] == "identity_match" and c["verdict"] == "FAIL" for c in quality_report.get("checks", []))


def finish_meta(fin: Finished) -> dict:
    return {"background": fin.background, "grain": fin.grain, "faces_found": fin.faces_found,
            "composite_sha256": sha256(fin.png)}  # fmt: skip
