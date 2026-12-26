"""Reference-locked request and finish: what the worker calls (app.workers.pipeline.generate_output).

plan()   - before the provider call: re-checks compatibility, builds the garment's target coverage region on the
           library master, the padded base image, the provider mask and the prompt.
finish() - after it: maps the provider image back onto the master grid and composites deterministically.
quality_report() - every check of the finished composite.
repair_plan() - the second and last attempt after a measured failure: only the arms when only the sleeves are wrong,
           otherwise the whole garment again with the failure named.
"""

import hashlib
import io
import logging
from dataclasses import dataclass, field, replace
from functools import lru_cache

import numpy as np
from PIL import Image

from app.ai import imaging, style_library
from app.contracts.quality import QualityReport
from app.core.config import settings
from app.locked import canvas, composite, masks, preflight, prompt, regions, verify
from app.quality import checks, inspector, structure

log = logging.getLogger("locked")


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
    category: str | None = None
    garment_meta: dict | None = None
    garment_png: bytes = b""
    body: regions.Body | None = None
    target: regions.Target | None = None
    keep_png: bytes | None = None  # sleeve repair: the composite being repaired ...
    repair_region: np.ndarray | None = None  # ... and the only pixels taken from the new provider image
    meta: dict = field(default_factory=dict)


def plan(entry: dict | None, category: str | None, garment_meta: dict | None, garment_png: bytes) -> LockedPlan:
    decision = preflight.decide(category, garment_meta, entry)
    if not decision.compatible:
        raise LockedRefused(f"incompatible_reference: {decision.reason}")
    master_png = style_library.library_png(entry)
    with Image.open(io.BytesIO(master_png)) as m:
        master = m.convert("RGB")
    body = regions.load_body(entry["id"])  # preflight refused a photo that has none
    try:
        approved = masks.load_bundle(entry["id"], master.size)
        target = regions.target(
            body, decision.slot, sleeve=structure.value(garment_meta, "sleeve_length"),
            leg=structure.value(garment_meta, "leg_length"), category=(category or "").lower(),
            neck_editable=(category or "").lower() != "tshirt", approved=approved,
            face_editable=settings.locked_face_variation,
        )  # fmt: skip
    except masks.MaskError as exc:
        raise LockedRefused(f"mask_bundle_invalid: {exc}") from exc
    except regions.RegionError as exc:
        raise LockedRefused(f"incompatible_reference: {exc.reason}") from exc
    bundle = target.bundle
    p = canvas.place(master.size)
    base_png = _png(canvas.to_canvas(master, p))
    mask_png = masks.provider_mask_png(bundle, p.canvas_size, p.box)
    return LockedPlan(
        entry_id=entry["id"],
        slot=decision.slot,
        master_png=master_png,
        master_size=master.size,
        placement=p,
        base_png=base_png,
        mask_png=mask_png,
        bundle=bundle,
        prompt=prompt.build(decision.slot, garment_meta, face_variation=settings.locked_face_variation),
        garment_sha256=sha256(garment_png),
        category=category,
        garment_meta=garment_meta,
        garment_png=garment_png,
        body=body,
        target=target,
        meta={
            "prompt_version": prompt.PROMPT_VERSION,
            "rules_version": decision.rules_version,
            "slot": decision.slot,
            "master_sha256": sha256(master_png),
            "master_size": list(master.size),
            "canvas": p.size_str,
            "canvas_box": list(p.box),
            "mask_bundle": True,
            "mask_source": bundle.source,
            "approved_masks": approved is not None,
            "regions_version": regions.REGIONS_VERSION,
            "regions_reviewed": body.reviewed_by is not None,
            "structure_version": ((garment_meta or {}).get(structure.KEY) or {}).get("version"),
            "sleeve_length": structure.value(garment_meta, "sleeve_length"),
            "leg_length": structure.value(garment_meta, "leg_length"),
            "editable_share": round(float(bundle.effective_editable().mean()), 4),
            "face_variation": settings.locked_face_variation,
        },
    )


def finish(lp: LockedPlan, provider_png: bytes) -> composite.CompositeResult:
    """The canonical composite: provider image cropped back onto the master grid, narrowed to the garment the
    provider drew, then composited."""
    with Image.open(io.BytesIO(provider_png)) as r:
        on_grid = canvas.from_canvas(r.convert("RGB"), lp.placement)
    if lp.keep_png is not None and lp.repair_region is not None:
        with Image.open(io.BytesIO(lp.keep_png)) as k:
            kept = np.asarray(k.convert("RGB"))
        on_grid = Image.fromarray(np.where(lp.repair_region[..., None], np.asarray(on_grid), kept).astype(np.uint8))
    take = core = None
    if lp.body is not None:
        try:
            cloth = imaging.cloth_masks(on_grid)
        except Exception:  # keep the whole editable region; the checks will say what is wrong with it
            log.exception("could not segment the provider image")
        else:
            drawn = cloth["lower"] if lp.slot == "lower" else cloth["upper"] | cloth["full"]
            colours = _product(lp.garment_png, structure.value(lp.garment_meta, "internal_label")).colours
            # the segmentation can miss part of a sleeve; giving that back to the photograph would tear the garment
            master_lab = checks._lab(imaging.load(lp.master_png))
            drawn = drawn | checks.garment_coloured(checks._lab(on_grid), master_lab, colours)
            old = {"lower": lp.body.lower, "full": lp.body.upper | lp.body.lower}.get(lp.slot, lp.body.upper)
            take = composite.garment_take(lp.bundle, drawn, old)
            core = composite.garment_take(lp.bundle, drawn, old, composite.CORE_MARGIN)
    return composite.composite(lp.master_png, on_grid, lp.bundle, take, core)


@lru_cache(maxsize=16)
def _product(garment_png: bytes, has_label: str | None) -> checks.ProductReading:
    img = imaging.load(garment_png)
    meta = {"confirmed": {"internal_label": has_label}}
    return checks.read_product(img, structure.product_mask(img), meta)


def quality_report(
    lp: LockedPlan,
    comp: composite.CompositeResult,
    *,
    expected_master_png: bytes,
    expected_garment_png: bytes,
    colour_score: float | None = None,
    usage: inspector.Usage | None = None,
) -> QualityReport:
    """expected_*: the library photo and garment the shoot was created with, re-read independently of the plan."""
    garment_checks = []
    if lp.body is not None:
        out, master = imaging.load(comp.png), imaging.load(lp.master_png)
        product = _product(lp.garment_png, structure.value(lp.garment_meta, "internal_label"))
        measured = checks.evaluate(out, master, lp.body, lp.slot, lp.garment_meta, product)
        comp.metrics.update(measured.metrics)
        garment_checks = measured.checks
        if any(c.verdict == "FAIL" for c in garment_checks):  # already rejected: no paid second opinion
            garment_checks += inspector.unverified("Not inspected: another check already failed")
        else:
            garment_checks += inspector.compare(lp.garment_png, comp.png, usage or inspector.Usage())
    return verify.report(
        comp=comp,
        expected_master_sha256=sha256(expected_master_png),
        sent_master_sha256=sha256(lp.master_png),
        expected_garment_sha256=sha256(expected_garment_png),
        sent_garment_sha256=lp.garment_sha256,
        master_size=lp.master_size,
        colour_score=colour_score,
        garment_checks=garment_checks,
        regions_reviewed=lp.body is None or lp.body.reviewed_by is not None or bool(lp.meta.get("approved_masks")),
        face_variation=bool(lp.meta.get("face_variation")),
    )


SLEEVE_CODES = {checks.SLEEVE_LENGTH_MISMATCH, checks.INCORRECT_ARM_COVERAGE}


def repair_plan(lp: LockedPlan, comp: composite.CompositeResult, report: QualityReport) -> LockedPlan:
    """The next attempt after `report` failed. The library master stays the source of every protected pixel."""
    codes = [c.code for c in report.failures()]
    arms = lp.target.arm_region if lp.target is not None else None
    if codes and set(codes) <= SLEEVE_CODES and arms is not None and arms.any():
        # overlap the existing sleeve a little so the new part can join it
        grown = regions._grow(arms, round(0.02 * max(lp.master_size))) & lp.bundle.effective_editable()
        only_arms = replace(lp.bundle, editable=grown)
        kept = Image.open(io.BytesIO(comp.png)).convert("RGB")
        return replace(
            lp,
            base_png=_png(canvas.to_canvas(kept, lp.placement)),
            mask_png=masks.provider_mask_png(only_arms, lp.placement.canvas_size, lp.placement.box),
            prompt=prompt.repair(lp.slot, lp.garment_meta),
            keep_png=comp.png,
            repair_region=grown,
            meta={**lp.meta, "attempt_kind": "sleeve_repair", "repairing": codes},
        )
    return replace(
        lp,
        prompt=prompt.retry(lp.slot, lp.garment_meta, codes, face_variation=settings.locked_face_variation),
        meta={**lp.meta, "attempt_kind": "regenerate", "repairing": codes},
    )


def composite_meta(comp: composite.CompositeResult) -> dict:
    return {
        "composite_sha256": comp.composite_sha256,
        "protected_checked": comp.protected_checked,
        "protected_changed": comp.protected_changed,
        "changed_pixels": comp.changed_pixels,
        "changed_bounds": list(comp.changed_bounds) if comp.changed_bounds else None,
        "measured": comp.metrics,
    }
