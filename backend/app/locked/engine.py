"""Reference-locked request and finish: what the worker calls (app.workers.pipeline.generate_output).

plan()   - before the provider call: re-checks compatibility, loads the master and its mask bundle, builds the
           padded base image, the provider mask and the neutral prompt.
finish() - after it: maps the provider image back onto the master grid, composites deterministically and writes
           the QualityReport.
"""

import hashlib
import io
import logging
from dataclasses import dataclass, field

from PIL import Image

from app.ai import colour, style_library
from app.contracts.quality import QualityReport
from app.core.config import settings
from app.locked import canvas, composite, masks, preflight, prompt, refine, verify

log = logging.getLogger("locked.engine")


class LockedRefused(Exception):
    """The pair cannot be generated (incompatible, or a malformed mask bundle). Never retried."""


def sha256(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _png(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format="PNG", icc_profile=colour.srgb_icc())
    return buf.getvalue()


@dataclass
class LockedPlan:
    entry_id: str
    slot: str
    master_png: bytes
    master_size: tuple[int, int]
    placement: canvas.Placement
    base_png: bytes
    mask_png: bytes | None
    bundle: masks.MaskBundle | None
    prompt: str
    garment_sha256: str
    face_refresh: bool = False
    meta: dict = field(default_factory=dict)

    @property
    def seed(self) -> int:
        """Deterministic grain seed: the same photo and garment give the same finishing."""
        return int(sha256(f"{self.meta.get('master_sha256')}:{self.garment_sha256}".encode())[:8], 16)


def physique_for(entry: dict, slot: str) -> str | None:
    """Which prompt.PHYSIQUE_CHANGE applies, None = the body stays as photographed. The build shows through an
    upper-body garment; for trousers the visible top must stay exactly as it is."""
    gender = entry.get("subject_gender")
    if not settings.locked_physique or slot == "lower" or gender == "none":
        return None
    return "man" if gender == "man" else "woman"  # androgynous: the milder wording


def plan(
    entry: dict | None, category: str | None, garment_meta: dict | None, garment_png: bytes,
    *, face_refresh: bool | None = None,
) -> LockedPlan:  # fmt: skip
    """face_refresh None = settings.locked_face_refresh. A back view has no face to refresh."""
    decision = preflight.decide(category, garment_meta, entry)
    if not decision.compatible:
        raise LockedRefused(f"incompatible_reference: {decision.reason}")
    master_png = style_library.library_png(entry)
    with Image.open(io.BytesIO(master_png)) as m:
        master = m.convert("RGB")
    try:
        bundle = masks.load_bundle(entry["id"], master.size)
    except masks.MaskError as exc:
        raise LockedRefused(f"mask_bundle_invalid: {exc}") from exc
    face = (settings.locked_face_refresh if face_refresh is None else face_refresh) and preflight.view(entry) != "back"
    # An approved mask bundle copies the surroundings back from the master, so a rebuilt scene would be cut up by it
    scene = settings.locked_scene_variation and bundle is None
    physique = physique_for(entry, decision.slot) if bundle is None else None  # a bundle copies the body back
    reference_upper_layer = preflight.has_visible_upper_underlayer(entry, decision.slot)
    p = canvas.place(master.size, settings.locked_canvas)
    base_png = _png(canvas.to_canvas(master, p))
    mask_png = masks.provider_mask_png(bundle, p.canvas_size, p.box, face) if bundle is not None else None
    return LockedPlan(
        entry_id=entry["id"],
        slot=decision.slot,
        master_png=master_png,
        master_size=master.size,
        placement=p,
        base_png=base_png,
        mask_png=mask_png,
        bundle=bundle,
        garment_sha256=sha256(garment_png),
        face_refresh=face,
        prompt=prompt.build(
            decision.slot,
            face_refresh=face,
            face_variation=settings.locked_face_variation and preflight.view(entry) != "back",
            scene_variation=scene,
            physique=physique,
            remove_reference_upper_layers=reference_upper_layer,
            garment_meta=garment_meta,
        ),
        meta={
            "prompt_version": prompt.PROMPT_VERSION,
            "rules_version": decision.rules_version,
            "slot": decision.slot,
            "master_sha256": sha256(master_png),
            "master_size": list(master.size),
            "canvas": p.size_str,
            "canvas_box": list(p.box),
            "canvas_mode": "native" if p.canvas_size not in canvas.PROVIDER_SIZES else "standard",
            # master px -> provider px. Below 1 the provider renders fewer pixels than the photograph has and the
            # result is scaled back up: that much of the photo's fine detail cannot come back.
            "provider_scale": round((p.box[2] - p.box[0]) / master.size[0], 3),
            "mask_bundle": bundle is not None,
            "face_refresh": face,
            "face_variation": settings.locked_face_variation and preflight.view(entry) != "back",
            "scene_variation": scene,
            "physique": physique,
            "reference_upper_layer_detected": reference_upper_layer,
        },
    )


def finish(lp: LockedPlan, provider_png: bytes) -> composite.CompositeResult:
    """The canonical composite: provider image cropped back onto the master grid, finished (skin and grain match,
    app.locked.refine) on the editable pixels, then composited."""
    with Image.open(io.BytesIO(provider_png)) as r:
        on_grid = canvas.from_canvas(colour.to_srgb(r), lp.placement)
    report = None
    scene = bool(lp.meta.get("scene_variation"))
    physique = bool(lp.meta.get("physique"))
    # never over a rebuilt scene or a changed build: the restore would put patches of the old photo back
    restore = settings.locked_restore_reference and lp.bundle is None and not scene and not physique
    if settings.locked_skin_match or settings.locked_grain_match or restore:
        b = lp.bundle
        face_editable = lp.face_refresh and (b is None or b.face is not None)
        try:
            with Image.open(io.BytesIO(lp.master_png)) as m:
                master = m.convert("RGB")
            on_grid, report = refine.refine(
                master, on_grid,
                region=b.effective_editable(lp.face_refresh) if b is not None else None,
                face_mask=b.face if (b is not None and face_editable) else None,
                face_editable=face_editable,  # back views and face refresh off: the face is not colour-matched
                seed=lp.seed, skin=settings.locked_skin_match, grain=settings.locked_grain_match,
                # With a bundle every pixel outside the editable area is the master's already, and inside it is the
                # new garment (and face): restoring there gives the library garment back where the customer's is a
                # similar colour. Without one the same happens anywhere (no mask tells garment from scene), so the
                # restore runs only when explicitly enabled for evaluation (settings.locked_restore_reference).
                restore_reference=restore,
            )  # fmt: skip
            if b is not None:
                report["restore"] = {"applied": False, "reason": "mask_bundle"}
            elif scene:
                report["restore"] = {"applied": False, "reason": "scene_variation"}
            elif physique:
                report["restore"] = {"applied": False, "reason": "physique"}
            elif not settings.locked_restore_reference:
                report["restore"] = {"applied": False, "reason": "no_mask_bundle"}
        except Exception as exc:  # finishing is an improvement, never a reason to lose the image
            log.exception("locked finishing skipped")
            report = {"error": type(exc).__name__}
    return composite.composite(lp.master_png, on_grid, lp.bundle, face_refresh=lp.face_refresh, refine=report)


def quality_report(
    lp: LockedPlan,
    comp: composite.CompositeResult,
    *,
    expected_master_png: bytes,
    expected_garment_png: bytes,
    colour_score: float | None = None,
) -> QualityReport:
    """expected_*: the library photo and garment the shoot was created with, re-read independently of the plan."""
    return verify.report(
        comp=comp,
        expected_master_sha256=sha256(expected_master_png),
        sent_master_sha256=sha256(lp.master_png),
        expected_garment_sha256=sha256(expected_garment_png),
        sent_garment_sha256=lp.garment_sha256,
        master_size=lp.master_size,
        colour_score=colour_score,
        face_refresh=lp.face_refresh,
        face_variation=bool(lp.meta.get("face_variation")),
        scene_variation=bool(lp.meta.get("scene_variation")),
        physique=bool(lp.meta.get("physique")),
    )


def composite_meta(comp: composite.CompositeResult) -> dict:
    return {
        "composite_sha256": comp.composite_sha256,
        "protected_checked": comp.protected_checked,
        "protected_changed": comp.protected_changed,
        "changed_pixels": comp.changed_pixels,
        "changed_bounds": list(comp.changed_bounds) if comp.changed_bounds else None,
        "face_refreshed": comp.face_refresh,
        "refine": comp.refine,
    }
