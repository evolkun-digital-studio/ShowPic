"""Reference-locked request and finish: what the worker calls (app.workers.pipeline.generate_output).

plan()   - before the provider call: re-checks compatibility, loads the master and its mask bundle, builds the
           padded base image, the provider mask and the neutral prompt.
finish() - after it: maps the provider image back onto the master grid, composites deterministically and writes
           the QualityReport.
"""

import hashlib
import io
from dataclasses import dataclass, field

from PIL import Image

from app.ai import style_library
from app.contracts.quality import QualityReport
from app.core.config import settings
from app.locked import canvas, composite, masks, preflight, prompt, verify


class LockedRefused(Exception):
    """The pair cannot be generated (incompatible, or a malformed mask bundle). Never retried."""


def sha256(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _png(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format="PNG")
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
    meta: dict = field(default_factory=dict)


def plan(entry: dict | None, category: str | None, garment_meta: dict | None, garment_png: bytes) -> LockedPlan:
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
    p = canvas.place(master.size)
    base_png = _png(canvas.to_canvas(master, p))
    mask_png = masks.provider_mask_png(bundle, p.canvas_size, p.box) if bundle is not None else None
    return LockedPlan(
        entry_id=entry["id"],
        slot=decision.slot,
        master_png=master_png,
        master_size=master.size,
        placement=p,
        base_png=base_png,
        mask_png=mask_png,
        bundle=bundle,
        prompt=prompt.build(decision.slot, face_variation=settings.locked_face_variation),
        garment_sha256=sha256(garment_png),
        meta={
            "prompt_version": prompt.PROMPT_VERSION,
            "rules_version": decision.rules_version,
            "slot": decision.slot,
            "master_sha256": sha256(master_png),
            "master_size": list(master.size),
            "canvas": p.size_str,
            "canvas_box": list(p.box),
            "mask_bundle": bundle is not None,
            "face_variation": settings.locked_face_variation,
        },
    )


def finish(lp: LockedPlan, provider_png: bytes) -> composite.CompositeResult:
    """The canonical composite: provider image cropped back onto the master grid, then composited."""
    with Image.open(io.BytesIO(provider_png)) as r:
        on_grid = canvas.from_canvas(r.convert("RGB"), lp.placement)
    return composite.composite(lp.master_png, on_grid, lp.bundle)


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
        face_variation=bool(lp.meta.get("face_variation")),
    )


def composite_meta(comp: composite.CompositeResult) -> dict:
    return {
        "composite_sha256": comp.composite_sha256,
        "protected_checked": comp.protected_checked,
        "protected_changed": comp.protected_changed,
        "changed_pixels": comp.changed_pixels,
        "changed_bounds": list(comp.changed_bounds) if comp.changed_bounds else None,
    }
