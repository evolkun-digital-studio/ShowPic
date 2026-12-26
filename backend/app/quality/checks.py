"""Checks of the GENERATED garment (reference-locked outputs), written as QualityChecks with a failure code.

Everything is measured on the finished composite and compared with the uploaded garment's attributes (structure.py)
and the person's own limbs (app.locked.regions). The planned edit mask is never evidence that the garment covers
something: a pixel counts as covered only when the output itself shows cloth there.

Verdicts are conservative: PASS and FAIL need a clear reading, anything in between is UNKNOWN, which blocks keep and
download just like FAIL. Thresholds were set on a handful of images and are NOT calibrated on labelled data (every check
says calibrated=False); P3 owns that calibration.
"""

from dataclasses import dataclass, field

import numpy as np
from PIL import Image

from app.ai import imaging
from app.contracts.quality import QAVerdict, QualityCheck
from app.locked import regions
from app.quality import structure
from app.quality.colour import ciede2000

PRODUCER = "quality.checks@1"

# failure codes (QualityCheck.code)
SLEEVE_LENGTH_MISMATCH = "SLEEVE_LENGTH_MISMATCH"
INCORRECT_ARM_COVERAGE = "INCORRECT_ARM_COVERAGE"
GARMENT_CATEGORY_MISMATCH = "GARMENT_CATEGORY_MISMATCH"
GARMENT_CONSTRUCTION_MISMATCH = "GARMENT_CONSTRUCTION_MISMATCH"
COLLAR_MISMATCH = "COLLAR_MISMATCH"
CUFF_MISMATCH = "CUFF_MISMATCH"
INTERNAL_LABEL_HALLUCINATION = "INTERNAL_LABEL_HALLUCINATION"
LOGO_MISMATCH = "LOGO_MISMATCH"
GARMENT_EDGE_CUTTING = "GARMENT_EDGE_CUTTING"
UNNATURAL_OCCLUSION = "UNNATURAL_OCCLUSION"
FABRIC_TEXTURE_MISMATCH = "FABRIC_TEXTURE_MISMATCH"
COLOUR_MISMATCH = "COLOUR_MISMATCH"
PROTECTED_REGION_CHANGED = "PROTECTED_REGION_CHANGED"

STEP = 0.02
SAME_AS_MASTER = 5.0  # Lab distance below which an output patch is the untouched photograph
FULL_REACH = 0.92  # a full sleeve is complete from here on: cuffs ride up when the arm bends
END_TOLERANCE = 0.18  # how far a sleeve may end from its class's nominal position
END_FAIL = 0.24  # short (0.42) to three-quarter (0.8), or sleeveless (0) to short, is a different garment
SKIN_LIKE = 20.0  # a garment colour this close to the person's skin cannot tell a sleeve from a redrawn bare arm
MIN_LIMB_IN_VIEW = 0.25


@dataclass
class ArmReading:
    name: str
    visible_to: float
    covered_to: float | None  # last position with cloth before the arm is bare; None = could not be read
    bare_share: float  # of the visible limb below the shoulder
    unknown_share: float  # neither cloth nor skin could be recognised
    gap: bool  # bare skin between two covered stretches


@dataclass
class Measured:
    checks: list[QualityCheck] = field(default_factory=list)
    metrics: dict = field(default_factory=dict)


def _lab(img: Image.Image) -> np.ndarray:
    import cv2  # float32 throughout: the numpy conversion needs over 1 GB for a 2048 px photo

    return cv2.cvtColor(np.asarray(img.convert("RGB"), dtype=np.float32) / 255.0, cv2.COLOR_RGB2LAB)


def garment_coloured(out_lab: np.ndarray, master_lab: np.ndarray, colours: list) -> np.ndarray:
    """Pixels that are no longer the photograph and have one of the uploaded garment's colours. Second evidence next
    to the clothing segmentation, which can miss whole sleeves (seen on saturated plain fabric)."""
    import cv2

    weight = np.array([0.5, 1, 1], np.float32)  # scene light moves lightness most
    near = np.zeros(out_lab.shape[:2], bool)
    for c, share in colours:
        if share >= 0.05:
            near |= np.linalg.norm((out_lab - np.float32(c)) * weight, axis=2) < 13
    moved = np.linalg.norm(cv2.blur(out_lab, (5, 5)) - cv2.blur(master_lab, (5, 5)), axis=2) > 12
    return cv2.medianBlur((near & moved).astype(np.uint8), 7) > 0


def _check(name, verdict, reason="", *, metric=None, threshold=None, code="", mandatory=True) -> QualityCheck:
    metric = None if metric is None else round(float(metric), 4)
    return QualityCheck(name, verdict, mandatory, reason, metric, threshold, producer=PRODUCER,
                        code=code if verdict == QAVerdict.FAIL else "")  # fmt: skip


# ---------------------------------------------------------------- sleeves
def _skin(body, master_lab: np.ndarray) -> np.ndarray | None:
    """The person's own skin colour, from bare arms when there are any, else the neck."""
    arms = np.zeros(body.upper.shape, bool)
    for limb in body.arms:
        if limb.visible_to - limb.covered_to > 0.15:
            arms |= regions.sweep(body.size, limb, limb.covered_to + 0.08, limb.visible_to, 0.6)
    bare = body.person & ~body.upper & ~body.lower & ~body.occluder
    for zone in (arms & bare, body.neck & bare):
        if zone.sum() > 300:
            return np.median(master_lab[zone], axis=0)
    return None


def _skin_like(colour, skin) -> bool:
    return skin is not None and float(np.linalg.norm((np.float32(colour) - skin) * (0.5, 1, 1))) < SKIN_LIKE


def read_arm(limb, body, out_lab, master_lab, cloth, skin=None) -> ArmReading:
    """Walk down the arm and say, at every step, whether the output shows cloth, bare skin, or something unclear.
    cloth: segmented clothing or garment-coloured pixels. Skin is the photograph's own pixels, or its colour."""
    import cv2

    h, w = cloth.shape
    blocked = body.occluder | body.upper_occluder | body.hands | body.head
    was_bare = body.person & ~body.upper
    states = []
    ts = np.arange(0.14, max(limb.visible_to, 0.14), STEP)
    for t in ts:
        x, y = limb.at(t)
        r = max(3, round(float(limb.radius(t)) * 0.5))
        x0, x1, y0, y1 = max(0, int(x) - r), min(w, int(x) + r + 1), max(0, int(y) - r), min(h, int(y) + r + 1)
        if x0 >= x1 or y0 >= y1:
            states.append("hidden")
            continue
        box = (slice(y0, y1), slice(x0, x1))
        disc = np.zeros((y1 - y0, x1 - x0), np.uint8)
        cv2.circle(disc, (int(x) - x0, int(y) - y0), r, 1, -1)
        see = (disc > 0) & ~blocked[box]
        if see.sum() < 0.4 * disc.sum():
            states.append("hidden")
            continue
        was_skin = see & was_bare[box]
        if was_skin.sum() > 0.6 * see.sum():
            moved = np.linalg.norm(out_lab[box][was_skin] - master_lab[box][was_skin], axis=1)
            if np.median(moved) < SAME_AS_MASTER:
                states.append("bare")
                continue
        if cloth[box][see].mean() > 0.5:
            states.append("cloth")
            continue
        tone = np.median(out_lab[box][see], axis=0)
        like_skin = skin is not None and np.linalg.norm((tone - skin) * (0.5, 1, 1)) < 14
        states.append("bare" if like_skin else "unclear")
    s = np.array(states)
    seen = s != "hidden"
    if not seen.any():
        return ArmReading(limb.name, limb.visible_to, None, 0.0, 1.0, False)
    is_cloth = s == "cloth"
    unknown = float((s[seen] == "unclear").mean())
    if unknown > 0.25:
        return ArmReading(limb.name, limb.visible_to, None, 0.0, unknown, False)
    bare = s == "bare"
    end = 0.0
    run = 0
    for t, c, b in zip(ts, is_cloth, bare, strict=True):
        if c:
            end, run = float(t) + STEP, 0
        elif b:
            run += 1
            if run >= 4:
                break
    after = is_cloth & (ts > end + 4 * STEP)
    return ArmReading(limb.name, limb.visible_to, end, float(bare[seen].mean()), unknown, bool(after.sum() >= 4))


def _torn(a: ArmReading, nominal: float) -> bool:
    """Bare skin with cloth again below it, inside the length the sleeve should have. Below that length the cloth is
    the garment's own body covering a hanging forearm."""
    return a.gap and a.covered_to is not None and a.covered_to <= nominal


def sleeve_checks(arms: list[ArmReading], sleeve: str | None) -> list[QualityCheck]:
    P, F, U, NA = QAVerdict.PASS, QAVerdict.FAIL, QAVerdict.UNKNOWN, QAVerdict.NOT_APPLICABLE
    length, cover = "garment_sleeve_length", "garment_arm_coverage"
    if sleeve is None:
        why = "The uploaded garment's sleeve length is not established"
        return [_check(length, U, why), _check(cover, U, why)]
    in_view = [a for a in arms if a.visible_to >= MIN_LIMB_IN_VIEW]
    readable = [a for a in in_view if a.covered_to is not None]
    if not in_view:
        why = "Neither arm is in view in this library photograph"
        return [_check(length, NA, why), _check(cover, NA, why)]
    if not readable:
        why = "It is not clear whether the arms are covered by the garment"
        return [_check(length, U, why), _check(cover, U, why)]
    nominal = regions.SLEEVE_END[sleeve]
    verdicts = []
    for a in readable:
        want = min(nominal, FULL_REACH, a.visible_to)
        off = a.covered_to - want
        cropped = a.visible_to < nominal - 0.05 and a.covered_to >= a.visible_to - 0.08
        if cropped or abs(off) <= (0.1 if sleeve == "full" else END_TOLERANCE):
            verdicts.append((P, abs(off), a))
        elif (sleeve == "full" and off < -0.16) or abs(off) > END_FAIL:
            verdicts.append((F, abs(off), a))
        else:
            verdicts.append((U, abs(off), a))
    order = {F: 0, U: 1, P: 2}
    v, off, a = min(verdicts, key=lambda x: (order[x[0]], -x[1]))
    said = (f"The garment has {sleeve.replace('_', '-')} sleeves; on the {a.name.replace('_', ' ')} arm the generated "
            f"sleeve ends {a.covered_to:.0%} of the way to the wrist")  # fmt: skip
    if v == P and len(readable) < len(in_view):  # one arm is right, the other could not be read
        v, said = U, "It is not clear whether both arms are covered by the garment"
    out = [_check(length, v, "" if v == P else said, metric=a.covered_to, code=SLEEVE_LENGTH_MISMATCH)]
    gaps = [a for a in readable if _torn(a, nominal)]
    if gaps:
        out.append(_check(cover, F, f"Bare skin shows through the sleeve on the {gaps[0].name.replace('_', ' ')} arm",
                          code=INCORRECT_ARM_COVERAGE))  # fmt: skip
    else:
        out.append(_check(cover, v, "" if v == P else said, metric=max(a.bare_share for a in readable),
                          code=INCORRECT_ARM_COVERAGE))  # fmt: skip
    return out


# ---------------------------------------------------------------- edges
def edge_reading(out_lab: np.ndarray, master_lab: np.ndarray, ignore: np.ndarray, colours: list) -> dict:
    """How the edited area meets the untouched photograph. A garment drawn whole ends inside the edited area, so just
    inside its border the output already looks like the photograph again. A garment cut off by a mask is still solid
    cloth there. Read 3 px inside the border, past any feathering, so a soft seam cannot hide a cut. Only solid areas
    in the garment's own `colours` count: scenery the provider redrew slightly beside the cloth (fence wires, a cloud)
    also differs from the photograph, and once got a good image rejected."""
    import cv2

    changed = (np.abs(out_lab - master_lab).sum(axis=2) > 1.0).astype(np.uint8)
    changed = cv2.morphologyEx(changed, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    n, labels, stats, _ = cv2.connectedComponentsWithStats(changed, 8)
    if n < 2:
        return {"border": 0, "cut_share": 0.0}
    changed = np.isin(labels, np.nonzero(stats[:, cv2.CC_STAT_AREA] > 200)[0]) & (labels > 0)
    depth = cv2.distanceTransform(changed.astype(np.uint8), cv2.DIST_L2, 5)
    near_ignored = cv2.dilate(ignore.astype(np.uint8), np.ones((13, 13), np.uint8)) > 0
    ring = (depth > 2.5) & (depth <= 3.6) & ~near_ignored
    if ring.sum() < 50:
        return {"border": int(ring.sum()), "cut_share": 0.0}
    near = np.zeros(ring.shape, bool)
    for c, share in colours:
        if share >= 0.01:  # a contrasting collar or cuff is a small part of the garment and can be cut too
            near |= np.linalg.norm((out_lab - np.float32(c)) * np.float32([0.5, 1, 1]), axis=2) < 13
    side = 2 * max(2, round(0.0025 * max(ring.shape))) + 1  # wider than a wire
    cloth = cv2.morphologyEx(near.astype(np.uint8), cv2.MORPH_OPEN, np.ones((side, side), np.uint8)) > 0
    differs = np.linalg.norm(out_lab[ring] - master_lab[ring], axis=1) > 20
    return {
        "border": int(ring.sum()),
        "cut_share": round(float((cloth[ring] & differs).mean()), 4),
        "scenery_share": round(float((~cloth[ring] & differs).mean()), 4),  # reported only: redrawn beside the cloth
        "own_colour_share": round(float(cloth[changed].mean()), 4),
    }


# Uncalibrated: from five real outputs. The four sliced ones read 0.18 to 0.51, the best one 0.11 to 0.14 (UNKNOWN)
CUT_PASS, CUT_FAIL = 0.1, 0.15
MIN_OWN_COLOUR = 0.3  # share of the edited area that must have the garment's colours for the reading to count


def edge_check(reading: dict) -> QualityCheck:
    cut = reading["cut_share"]
    name = "garment_edges"
    if reading["border"] < 50:
        return _check(name, QAVerdict.UNKNOWN, "No garment edit was found in the output")
    if cut < CUT_FAIL and reading["own_colour_share"] < MIN_OWN_COLOUR:
        why = "The garment's own colours were not found in the edited area, so its outline could not be checked"
        return _check(name, QAVerdict.UNKNOWN, why, metric=cut, threshold=CUT_PASS)
    if cut <= CUT_PASS:
        return _check(name, QAVerdict.PASS, metric=cut, threshold=CUT_PASS)
    why = f"{cut:.0%} of the garment's outline stops dead at the edge of the edited area instead of ending naturally"
    return _check(name, QAVerdict.FAIL if cut >= CUT_FAIL else QAVerdict.UNKNOWN, why, metric=cut,
                  threshold=CUT_PASS, code=GARMENT_EDGE_CUTTING)  # fmt: skip


# ---------------------------------------------------------------- colour and fabric
def palette(lab: np.ndarray, mask: np.ndarray, k: int = 6) -> list[tuple[np.ndarray, float]]:
    """The garment's colours as (Lab, share), largest first. Edge pixels are left out (they mix with the scene)."""
    import cv2

    inner = cv2.erode(mask.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
    px = lab[inner if inner.sum() > 500 else mask]
    if len(px) < 200:
        return []
    if len(px) > 20000:
        px = px[np.random.default_rng(0).choice(len(px), 20000, replace=False)]
    cv2.setRNGSeed(0)
    crit = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 30, 0.5)
    _, labels, centres = cv2.kmeans(px.astype(np.float32), k, None, crit, 3, cv2.KMEANS_PP_CENTERS)
    share = np.bincount(labels.ravel(), minlength=k) / len(px)
    return sorted(((c, float(s)) for c, s in zip(centres, share, strict=True)), key=lambda x: -x[1])


COLOUR_PASS, COLOUR_FAIL = 5.0, 14.0  # Delta E 2000 with lightness at half weight


def colour_check(product: list, output: list, garment_only: bool = True) -> QualityCheck:
    """Share-weighted distance from each product colour to its nearest output colour. Scene light changes lightness
    most, so it counts half; a different dye moves hue and chroma."""
    name = "garment_colour"
    if not product or not output:
        return _check(name, QAVerdict.UNKNOWN, "The garment's colours could not be read")
    parts = [(c, s) for c, s in product if s >= 0.05]
    out = np.array([c for c, s in output if s >= 0.02])
    near = np.array([float(ciede2000(np.broadcast_to(c, out.shape), out, k_l=2.0).min()) for c, _ in parts])
    d = float(np.average(near, weights=[s for _, s in parts]))
    # and back: a colour the product does not have (an invented panel or stripe) is as wrong as a missing one
    own = np.array([c for c, _ in parts])
    # (not when the judged area holds more than the garment: scenery colours are not the garment's fault)
    seen = [(c, s) for c, s in output if s >= 0.1] if garment_only else []
    if seen:
        extra = [float(ciede2000(np.broadcast_to(c, own.shape), own, k_l=2.0).min()) for c, _ in seen]
        d = max(d, float(np.average(extra, weights=[s for _, s in seen])))
    if d <= COLOUR_PASS:
        return _check(name, QAVerdict.PASS, metric=d, threshold=COLOUR_PASS)
    why = f"The generated garment's colours are {d:.0f} Delta E 2000 from the uploaded garment's"
    return _check(name, QAVerdict.FAIL if d >= COLOUR_FAIL else QAVerdict.UNKNOWN, why, metric=d,
                  threshold=COLOUR_PASS, code=COLOUR_MISMATCH)  # fmt: skip


def texture_energy(lab: np.ndarray, mask: np.ndarray, garment_side: int = 420) -> float | None:
    """Fine lightness detail inside the garment, at a common garment size so photos of any resolution compare."""
    import cv2

    ys, xs = np.nonzero(mask)
    if len(xs) < 2000:
        return None
    box = (slice(ys.min(), ys.max() + 1), slice(xs.min(), xs.max() + 1))
    scale = garment_side / float(np.sqrt(mask.sum()))
    if scale > 1.35:  # the garment is too small in the photo to judge its weave
        return None
    size = (max(8, round((xs.max() - xs.min() + 1) * scale)), max(8, round((ys.max() - ys.min() + 1) * scale)))
    L = cv2.resize(lab[box][..., 0], size, interpolation=cv2.INTER_AREA)
    m = cv2.resize(mask[box].astype(np.uint8), size, interpolation=cv2.INTER_NEAREST)
    m = cv2.erode(m, np.ones((9, 9), np.uint8)) > 0
    if m.sum() < 1000:
        return None
    detail = np.abs(L - cv2.GaussianBlur(L, (0, 0), 1.6))
    return float(np.median(detail[m]))


TEXTURE_PASS, TEXTURE_FAIL = 0.7, 0.3  # output / product detail


def texture_check(product: float | None, output: float | None) -> QualityCheck:
    name = "garment_texture"
    if product is None or output is None:
        return _check(name, QAVerdict.UNKNOWN, "The garment is too small in one of the photos to compare its fabric")
    if product < 0.12:
        return _check(name, QAVerdict.PASS, metric=output, threshold=None)  # a smooth fabric has no detail to lose
    r = output / product
    if r >= TEXTURE_PASS:
        return _check(name, QAVerdict.PASS, metric=r, threshold=TEXTURE_PASS)
    why = f"The generated fabric keeps {r:.0%} of the uploaded garment's fine detail"
    return _check(name, QAVerdict.FAIL if r <= TEXTURE_FAIL else QAVerdict.UNKNOWN, why, metric=r,
                  threshold=TEXTURE_PASS, code=FABRIC_TEXTURE_MISMATCH)  # fmt: skip


# ---------------------------------------------------------------- internal label
def label_patches(lab: np.ndarray, zone: np.ndarray, garment_area: float) -> int:
    """Label-like patches in `zone`: small, solid, rectangular, clearly different from what surrounds them."""
    import cv2

    ys, xs = np.nonzero(zone)
    if len(xs) < 400:
        return 0
    box = (slice(ys.min(), ys.max() + 1), slice(xs.min(), xs.max() + 1))
    L, z = lab[box], zone[box]
    # split the zone into its main tones; a label is one solid patch of a single tone, whatever it touches
    px = L[z].astype(np.float32)
    cv2.setRNGSeed(0)
    crit = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 20, 0.5)
    _, tone, _ = cv2.kmeans(px, 5, None, crit, 2, cv2.KMEANS_PP_CENTERS)
    tones = np.full(z.shape, -1, np.int32)
    tones[z] = tone.ravel()
    found = 0
    for k in range(5):
        spot = cv2.morphologyEx((tones == k).astype(np.uint8), cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
        n, labels, stats, _ = cv2.connectedComponentsWithStats(spot, 4)
        for i in range(1, n):
            area = stats[i, cv2.CC_STAT_AREA]
            if not 0.0008 * garment_area < area < 0.02 * garment_area:
                continue
            cnt, _ = cv2.findContours((labels == i).astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
            (_, (w, h), _) = cv2.minAreaRect(max(cnt, key=len))
            filled = cv2.contourArea(max(cnt, key=len)) / max(1.0, w * h)
            if filled > 0.82 and 1.2 < max(w, h) / max(1.0, min(w, h)) < 7:
                found += 1
    return found


def label_check(patches: int, product_has_label: str | None) -> QualityCheck:
    """product_has_label: "yes" / "no" / None (not established) from the garment's structure."""
    name = "garment_internal_label_occluded"
    if patches == 0:
        return _check(name, QAVerdict.PASS, metric=0)
    why = "A label-like patch is visible at the neck of the generated garment"
    verdict = QAVerdict.FAIL if product_has_label == "yes" else QAVerdict.UNKNOWN
    return _check(name, verdict, why, metric=patches, code=INTERNAL_LABEL_HALLUCINATION)


def neck_zone(body, changed: np.ndarray) -> np.ndarray:
    """Where a neck label would show on a dressed person: the throat and just below it, edited pixels only."""
    import cv2

    long_side = max(body.size)
    seed = body.neck.astype(np.uint8)
    k = np.ones((round(0.05 * long_side),) * 2, np.uint8)
    return (cv2.dilate(seed, k) > 0) & changed & ~body.head & ~body.occluder


# ---------------------------------------------------------------- everything together
@dataclass(frozen=True)
class ProductReading:
    """What the output is compared with, measured on the uploaded photo (cached by the caller)."""

    colours: list
    texture: float | None
    has_label: str | None


def read_product(img: Image.Image, mask: np.ndarray, garment_meta: dict | None) -> ProductReading:
    lab = _lab(img)
    label = structure.value(garment_meta, "internal_label")
    return ProductReading(palette(lab, mask), texture_energy(lab, mask), label)


def product_neck_patches(img: Image.Image, mask: np.ndarray) -> int:
    """Label-like patches inside the collar of a product photo (top centre of the garment)."""
    ys, xs = np.nonzero(mask)
    if not len(xs):
        return 0
    h, w = ys.max() - ys.min(), xs.max() - xs.min()
    zone = np.zeros_like(mask)
    cols = np.maximum.accumulate(mask, axis=0) & np.maximum.accumulate(mask[::-1], axis=0)[::-1]
    mask = cols  # a white label can be cut out of the silhouette as if it were background
    zone[ys.min() : ys.min() + int(0.38 * h), xs.min() + int(0.32 * w) : xs.min() + int(0.68 * w)] = True
    return label_patches(_lab(img), zone & mask, float(mask.sum()))


GARMENT_CHECKS = ("garment_sleeve_length", "garment_arm_coverage", "garment_edges", "garment_colour",
                  "garment_texture", "garment_internal_label_occluded")  # fmt: skip


def evaluate(
    output: Image.Image, master: Image.Image, body, slot: str, garment_meta: dict | None, product: ProductReading
) -> Measured:
    """The deterministic garment checks of one finished composite."""
    m = Measured()
    try:
        cloth_all = imaging.cloth_masks(output)
    except Exception:  # no independent look at the output: nothing about the garment can be claimed
        imaging.log.exception("output segmentation failed")
        why = "The generated garment could not be segmented"
        m.checks = [_check(n, QAVerdict.UNKNOWN, why) for n in GARMENT_CHECKS]
        return m
    cloth = cloth_all["lower"] if slot == "lower" else cloth_all["upper"] | cloth_all["full"]
    out_lab, master_lab = _lab(output), _lab(master)
    changed = np.abs(out_lab - master_lab).sum(axis=2) > 1.0
    garment = cloth & changed
    segmented = garment.sum() >= 0.25 * changed.sum()
    if not segmented:
        # Segmentation missed most of it: judge everything that was redrawn. Never the garment-coloured pixels, or
        # the colour check would only be shown pixels that match.
        garment = changed
    if slot == "lower":
        why = "This garment has no sleeves"
        m.checks += [_check(n, QAVerdict.NOT_APPLICABLE, why) for n in GARMENT_CHECKS[:2]]
    else:
        skin = _skin(body, master_lab)
        distinct = [(c, s) for c, s in product.colours if not _skin_like(c, skin)]
        covered = cloth | garment_coloured(out_lab, master_lab, distinct)
        arms = [read_arm(a, body, out_lab, master_lab, covered, skin) for a in body.arms]
        m.metrics["arms"] = [
            {"arm": a.name, "visible_to": a.visible_to, "covered_to": a.covered_to and round(a.covered_to, 2),
             "bare_share": round(a.bare_share, 3)} for a in arms
        ]  # fmt: skip
        m.checks += sleeve_checks(arms, structure.value(garment_meta, "sleeve_length"))
    ignore = body.head | body.hands | body.occluder | (body.upper_occluder if slot != "lower" else False)
    edges = edge_reading(out_lab, master_lab, ignore, product.colours)
    m.metrics["edges"] = edges
    m.checks.append(edge_check(edges))
    m.checks.append(colour_check(product.colours, palette(out_lab, garment), garment_only=segmented))
    m.checks.append(texture_check(product.texture, texture_energy(out_lab, garment)))
    if slot == "lower":
        m.checks.append(_check(GARMENT_CHECKS[5], QAVerdict.NOT_APPLICABLE, "The neck is not part of this garment"))
    else:
        m.checks.append(label_check(label_patches(out_lab, neck_zone(body, changed), float(garment.sum())),
                                    product.has_label))  # fmt: skip
    return m
