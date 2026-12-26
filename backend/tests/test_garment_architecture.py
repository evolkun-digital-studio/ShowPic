"""Garment architecture: what the uploaded garment is built like decides where it may be drawn, what is asked for and
what is accepted.

The regression case is a real failure (2026-12-26): a full-sleeve zip jacket came back with short sleeves on the
`fence` photo, because the edit mask was the outline of the T-shirt in that photo. tests/data holds the changed pixels
of that image; the rest of it is the library photograph. Everything here runs on the mock provider or on stored
pixels: it says nothing about how well the real provider draws.
"""

import io
import uuid
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageFilter
from sqlalchemy import text

from app.ai import imaging, style_library
from app.ai.providers.base import GenerationResult
from app.ai.providers.mock import MockProvider
from app.contracts.quality import QAVerdict, QualityCheck, QualityReport
from app.db.session import sync_session
from app.locked import composite, engine, preflight, prompt, regions
from app.quality import checks, inspector, structure
from app.quality.colour import ciede2000
from tests.conftest import signup, upload
from tests.garments import garment_image, garment_photo

DATA = Path(__file__).parent / "data"
FULL = {"confirmed": {"sleeve_length": "full"}}
SHORT = {"confirmed": {"sleeve_length": "short"}}
PREPARED = ("fence", "red_studio", "street_walk", "car_golden", "court_fisheye", "ledge_seated", "sofa_flash")
P, F, U, NA = QAVerdict.PASS, QAVerdict.FAIL, QAVerdict.UNKNOWN, QAVerdict.NOT_APPLICABLE


def master(entry="fence") -> Image.Image:
    return imaging.load(style_library.library_png(entry))


def failed_generation() -> Image.Image:
    """The rejected image, rebuilt from the library photo and the stored edit (it sat at 364, 598)."""
    img = master()
    patch = Image.open(DATA / "short_sleeve_jacket_2026-12-26.webp")
    img.paste(patch.convert("RGB"), (364, 598), patch.getchannel("A"))
    return img


def target(entry, meta=FULL, slot="upper", category="top"):
    return regions.target(regions.load_body(entry), slot, sleeve=structure.value(meta, "sleeve_length"),
                          leg=structure.value(meta, "leg_length"), category=category)  # fmt: skip


def dressed(entry: str, sleeve: float = 1.0, colour=(70, 36, 30), ease=1.2) -> Image.Image:
    """The library photo with its top recoloured and sleeves of a given reach painted along the arms."""
    body, img = regions.load_body(entry), master(entry)
    area = body.upper.copy()
    for limb in body.arms:
        if sleeve > 0 and limb.visible_to > 0:
            area |= regions.sweep(body.size, limb, 0.15, sleeve, ease)
    area &= ~(body.head | body.hands | body.occluder | body.upper_occluder)
    a = np.asarray(img).astype(float)
    shade = np.asarray(img.convert("L").filter(ImageFilter.GaussianBlur(10))).astype(float)[..., None]
    noise = np.random.default_rng(0).normal(0, 7, shade.shape)
    cloth = np.clip(np.array(colour) * (0.75 + shade / 510) + noise, 0, 255)
    soft = np.asarray(Image.fromarray((area * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(1.3))) / 255.0
    return Image.fromarray((a * (1 - soft[..., None]) + cloth * soft[..., None]).astype(np.uint8))


def cloth_colours(img: Image.Image, area) -> list:
    return checks.palette(checks._lab(img), area)


def by_name(items) -> dict[str, QualityCheck]:
    return {c.name: c for c in items}


# ---------------------------------------------------------------- garment analysis


def test_the_real_jacket_is_read_as_full_sleeve():
    mask = np.asarray(Image.open(DATA / "full_sleeve_jacket_silhouette.png").convert("L")) > 127
    reading = structure.read_sleeves(mask)
    assert reading.value == "full" and reading.confidence >= 0.9


@pytest.mark.parametrize("sleeve", ["full", "short"])
def test_sleeves_are_read_from_the_silhouette(sleeve):
    img = garment_image(sleeve)
    mask = np.asarray(img.convert("L")) < 170
    assert structure.read_sleeves(mask).value == sleeve


def test_a_shape_without_visible_sleeves_is_not_guessed():
    mask = np.zeros((400, 300), bool)
    mask[60:340, 60:240] = True  # could be a boxy tank top or sleeves lying on the body
    assert structure.read_sleeves(mask).value is None
    two = np.zeros((400, 400), bool)
    two[60:340, 20:170] = two[60:340, 220:380] = True  # two garments in one photo
    assert structure.read_sleeves(two).value is None


def test_attributes_carry_confidence_and_visibility_and_are_never_invented():
    record, _ = structure.analyse(garment_image("full", label=True), "top")
    assert record["version"] == structure.STRUCTURE_VERSION
    attrs = record["attributes"]
    assert set(attrs) == set(structure.ATTRIBUTES)
    assert all(set(a) == {"value", "confidence", "visibility", "source"} for a in attrs.values())
    assert attrs["sleeve_length"]["value"] == "full" and attrs["sleeve_length"]["source"] == "geometry"
    assert attrs["internal_label"]["value"] == "yes"
    for name in ("front_opening", "pockets", "collar", "hood"):  # geometry cannot see these
        assert attrs[name] == structure.attribute()


def test_customer_beats_inspector_beats_geometry():
    record = {"attributes": {"sleeve_length": structure.attribute("short", 0.85, "visible", "geometry")}}
    unsure = structure.merge(record, {"sleeve_length": structure.attribute("full", 0.4, "partial")}, "inspector")
    assert structure.value({structure.KEY: unsure}, "sleeve_length") == "short"
    sure = structure.merge(record, {"sleeve_length": structure.attribute("elbow", 0.9, "visible")}, "inspector")
    assert structure.value({structure.KEY: sure}, "sleeve_length") == "elbow"
    assert structure.value({structure.KEY: sure, **FULL}, "sleeve_length") == "full"


# ---------------------------------------------------------------- target coverage


@pytest.mark.parametrize("entry", PREPARED)
def test_full_sleeves_get_the_whole_visible_arm(entry):
    body, t = regions.load_body(entry), target(entry)
    editable = t.bundle.effective_editable()
    free = ~(body.hands | body.occluder | body.upper_occluder | body.head)
    for limb in body.arms:
        for at in np.arange(0.2, min(limb.visible_to, 0.97), 0.05):
            x, y = (int(v) for v in limb.at(at))
            assert editable[y, x] or not free[y, x], (entry, limb.name, at)
    assert not (editable & (body.hands | body.head | body.occluder)).any()
    assert editable.mean() < 0.55  # a region, not the whole photo


def test_the_mask_follows_the_garment_not_the_photographed_shirt():
    body = regions.load_body("fence")
    full, short = target("fence").bundle.editable, target("fence", SHORT).bundle.editable
    x, y = (int(v) for v in body.arms[1].at(0.8))  # the bare forearm
    assert full[y, x] and not short[y, x] and not body.upper[y, x]
    assert (full & ~short).sum() > 30_000 and (short & ~full).sum() < 200  # both forearms, nothing else


def test_neck_stays_protected_for_a_t_shirt():
    body = regions.load_body("fence")
    kept = regions.target(body, "upper", sleeve="short", leg=None, category="tshirt", neck_editable=False)
    assert not (kept.bundle.effective_editable() & body.neck).any()


@pytest.mark.parametrize(
    "entry,category,meta,reason",
    [
        ("car_golden", "tshirt", SHORT, "would_invent_arm"),  # she wears long sleeves: the arms were never photographed
        ("fence", "jacket", FULL, None),
        ("ledge_seated", "jacket", FULL, None),  # arms bent behind the head
        ("red_studio", "skirt", {"confirmed": {"leg_length": "short"}}, "would_invent_leg"),
        ("fence", "top", {}, "sleeve_length_unknown"),
    ],
)
def test_unsafe_pairs_are_refused(entry, category, meta, reason):
    d = preflight.decide(category, meta, style_library.get_entry(entry))
    assert (d.compatible, d.reason) == (reason is None, reason)
    assert reason is None or d.message


def test_geometry_of_a_replaced_photo_is_not_used(monkeypatch):
    monkeypatch.setattr(regions, "source_sha256", lambda entry_id: "another file")
    regions.load_body.cache_clear()
    try:
        assert regions.load_body("fence") is None
    finally:
        regions.load_body.cache_clear()


# ---------------------------------------------------------------- compositing


def test_compositing_keeps_scenery_beside_the_sleeve_and_never_fades_into_protected_pixels():
    body, t, m = regions.load_body("fence"), target("fence"), master()
    want = dressed("fence")
    noisy = np.clip(np.asarray(want).astype(int) + 9, 0, 255).astype(np.uint8)  # the provider shifts everything
    drawn = np.linalg.norm(np.asarray(want).astype(int) - np.asarray(m), axis=2) > 25
    take = composite.garment_take(t.bundle, drawn, body.upper)
    comp = composite.composite(style_library.library_png("fence"), Image.fromarray(noisy), t.bundle, take)
    out, a = np.asarray(imaging.load(comp.png)), np.asarray(m)
    assert comp.protected_changed == 0
    outside = ~take
    assert (out[outside] == a[outside]).all()
    assert (t.bundle.effective_editable() & outside).sum() > 20_000  # background inside the region was given back
    ignore = body.head | body.hands | body.occluder
    edges = checks.edge_reading(checks._lab(imaging.load(comp.png)), checks._lab(m), ignore, cloth_colours(want, drawn))
    assert checks.edge_check(edges).verdict == P, edges


# ---------------------------------------------------------------- the regression case and output checks


def evaluate(img: Image.Image, entry="fence", meta=FULL, colour=(70, 36, 30)) -> dict[str, QualityCheck]:
    photo = garment_image("full", colour=colour)
    product = checks.read_product(photo, np.asarray(photo.convert("L")) < 170, meta)
    return by_name(checks.evaluate(img, master(entry), regions.load_body(entry), "upper", meta, product).checks)


def test_the_short_sleeve_jacket_is_rejected():
    got = evaluate(failed_generation())
    assert (got["garment_sleeve_length"].verdict, got["garment_sleeve_length"].code) == (F, "SLEEVE_LENGTH_MISMATCH")
    assert (got["garment_arm_coverage"].verdict, got["garment_arm_coverage"].code) == (F, "INCORRECT_ARM_COVERAGE")
    assert (got["garment_edges"].verdict, got["garment_edges"].code) == (F, "GARMENT_EDGE_CUTTING")


def test_the_failure_was_the_old_mask():
    """Every pixel the failed image changed lies on the photographed T-shirt: long sleeves were impossible."""
    body = regions.load_body("fence")
    changed = (np.asarray(failed_generation()) != np.asarray(master())).any(axis=2)
    assert changed.sum() > 300_000
    assert not (changed & ~regions._grow(body.upper, 12)).any()
    forearm = target("fence").arm_region
    assert forearm.sum() > 50_000 and (changed & forearm).sum() < 0.12 * forearm.sum()


def test_a_whole_full_sleeve_garment_passes_the_measured_checks():
    got = evaluate(dressed("fence"))
    for name in ("garment_sleeve_length", "garment_arm_coverage", "garment_colour", "garment_internal_label_occluded"):
        assert got[name].verdict == P, (name, got[name])


def arm(covered, visible=1.0, gap=False):
    return checks.ArmReading("frame_left", visible, covered, 0.0, 0.0, gap)


@pytest.mark.parametrize(
    "sleeve,readings,verdict",
    [
        ("full", [arm(0.98), arm(0.95)], P),
        ("full", [arm(0.98), arm(0.45)], F),  # one wrong sleeve is enough
        ("full", [arm(0.5, visible=0.5)], P),  # the wrist is cropped or hidden: not a short sleeve
        ("full", [arm(0.3, visible=0.6)], F),
        ("full", [arm(0.8)], U),
        ("short", [arm(0.4)], P),
        ("short", [arm(0.98)], F),  # must not inherit long sleeves either
        ("sleeveless", [arm(0.0)], P),
        ("sleeveless", [arm(0.9)], F),
        ("full", [arm(None, visible=0.0)], NA),
        (None, [arm(0.98)], U),
    ],
)
def test_sleeve_verdicts(sleeve, readings, verdict):
    assert by_name(checks.sleeve_checks(readings, sleeve))["garment_sleeve_length"].verdict == verdict


def test_bare_skin_inside_a_sleeve_fails():
    got = by_name(checks.sleeve_checks([arm(0.95, gap=True)], "full"))["garment_arm_coverage"]
    assert (got.verdict, got.code) == (F, "INCORRECT_ARM_COVERAGE")


def test_a_hem_over_a_hanging_forearm_is_not_a_torn_short_sleeve():
    got = by_name(checks.sleeve_checks([arm(0.5, gap=True)], "short"))["garment_arm_coverage"]
    assert got.verdict == P


def test_colour_texture_and_label_checks():
    photo = garment_image("full", colour=(70, 36, 30), label=True)
    mask = np.asarray(photo.convert("L")) < 170
    lab = checks._lab(photo)
    colours = checks.palette(lab, mask)
    assert checks.colour_check(colours, colours).verdict == P
    green = checks.palette(checks._lab(garment_image("full", colour=(30, 120, 60))), mask)
    assert checks.colour_check(colours, green).code == "COLOUR_MISMATCH"
    plastic = checks._lab(photo.filter(ImageFilter.GaussianBlur(5)))
    detail = checks.texture_energy(lab, mask)
    assert checks.texture_check(detail, detail).verdict == P
    assert checks.texture_check(detail, checks.texture_energy(plastic, mask)).code == "FABRIC_TEXTURE_MISMATCH"
    assert checks.label_check(1, "yes").code == "INTERNAL_LABEL_HALLUCINATION"
    assert checks.label_check(1, None).verdict == U and checks.label_check(0, "yes").verdict == P


def test_ciede2000_matches_the_published_pairs():
    pairs = [
        ((50, 2.6772, -79.7751), (50, 0, -82.7485), 2.0425),
        ((50, 2.49, -0.001), (50, -2.49, 0.0009), 7.1792),
        ((50, 2.5, 0), (73, 25, -18), 27.1492),
        ((2.0776, 0.0795, -1.135), (0.9033, -0.0636, -0.5514), 0.9082),
    ]
    for one, two, want in pairs:
        assert abs(float(ciede2000(one, two)) - want) < 1e-3


def test_a_high_score_cannot_hide_a_construction_failure():
    ok = [QualityCheck(f"c{i}", P, True) for i in range(20)]
    bad = QualityCheck("garment_sleeve_length", F, True, "short", code="SLEEVE_LENGTH_MISMATCH")
    rep = QualityReport((*ok, bad))
    assert not rep.acceptance().accepted and rep.failures() == (bad,)
    assert QualityReport.from_dict(rep.to_dict()).failures()[0].code == "SLEEVE_LENGTH_MISMATCH"


# ---------------------------------------------------------------- prompt


def test_the_prompt_states_this_garments_construction():
    full = prompt.build("upper", {"confirmed": {"sleeve_length": "full", "front_opening": "zipper"}})
    short = prompt.build("upper", SHORT)
    assert "FULL-LENGTH sleeves" in full and "front zip" in full
    assert "short sleeves" in short and "FULL-LENGTH" not in short and "front zip" not in short
    assert "sleeves that" not in prompt.build("upper", {}) and "FULL-LENGTH" not in prompt.build("upper", {})
    for text_ in (full, short, prompt.repair("upper", FULL), prompt.retry("upper", FULL, ["COLOUR_MISMATCH"])):
        assert "{" not in text_
        assert [w for w in prompt.forbidden_terms() if w in text_.lower()] == []
    assert "Do not inherit the sleeve length" in full


# ---------------------------------------------------------------- inspector


def test_without_an_inspector_construction_is_unknown_not_pass():
    assert not inspector.enabled()
    assert inspector.read_product(b"", inspector.Usage()) == {}
    got = inspector.compare(b"", b"", inspector.Usage())
    assert {c.name for c in got} == set(inspector.ASPECTS) and all(c.verdict == U and c.mandatory for c in got)


def test_inspector_answers_become_verdicts_and_errors_become_unknown(monkeypatch):
    monkeypatch.setattr(inspector, "enabled", lambda: True)
    answer = {n: {"verdict": "match", "reason": ""} for n in inspector.ASPECTS}
    answer["garment_construction"] = {"verdict": "mismatch", "reason": "zip became buttons"}
    answer["garment_cuffs"] = {"verdict": "cannot_tell", "reason": "cropped"}
    monkeypatch.setattr(inspector, "_ask", lambda *a: answer)
    got = by_name(inspector.compare(b"p", b"o", inspector.Usage()))
    built = got["garment_construction"]
    assert (built.verdict, built.code) == (F, "GARMENT_CONSTRUCTION_MISMATCH")
    assert got["garment_cuffs"].verdict == U and got["garment_collar"].verdict == P

    def boom(*a):
        raise RuntimeError("down")

    monkeypatch.setattr(inspector, "_ask", boom)
    assert all(c.verdict == U for c in inspector.compare(b"p", b"o", inspector.Usage()))


# ---------------------------------------------------------------- repair and rejection, end to end (mock provider)


def _plan(photo: bytes):
    png, _ = imaging.reencode(photo)
    return engine.plan(style_library.get_entry("fence"), "top", FULL, png)


def test_sleeve_repair_only_touches_the_arms():
    lp = _plan(garment_photo("full"))
    bad = composite.composite(lp.master_png, failed_generation(), lp.bundle)
    short = QualityCheck("garment_sleeve_length", F, True, "short", code=checks.SLEEVE_LENGTH_MISMATCH)
    report = QualityReport((short,))
    again = engine.repair_plan(lp, bad, report)
    assert again.meta["attempt_kind"] == "sleeve_repair" and again.mask_png != lp.mask_png
    assert again.repair_region.sum() < 0.5 * lp.bundle.effective_editable().sum()
    painted = Image.new("RGB", lp.placement.canvas_size, (70, 36, 30))
    buf = io.BytesIO()
    painted.save(buf, "PNG")
    comp = engine.finish(again, buf.getvalue())
    out, before = np.asarray(imaging.load(comp.png)), np.asarray(failed_generation())
    assert comp.protected_changed == 0
    body = regions.load_body("fence")
    chest = np.zeros_like(body.upper)
    chest[900:1200, 640:940] = True
    assert (out[chest] == before[chest]).all()  # the good part of the garment is not redrawn
    other = QualityReport((QualityCheck("garment_colour", F, True, "blue", code=checks.COLOUR_MISMATCH),))
    whole = engine.repair_plan(lp, bad, other)
    assert whole.repair_region is None and "changed the garment's colours" in whole.prompt


class _Provider(MockProvider):
    """First answer keeps the photographed short sleeves; later answers are `later`."""

    def __init__(self, later: str):
        self.later, self.calls = later, []

    def generate(self, req):
        self.calls.append(req)
        if len(self.calls) > 1 and self.later == "good":
            return super().generate(req)
        base = imaging.load(req.base_png)
        p = engine.canvas.place(master().size)
        shirt = Image.fromarray((regions.load_body("fence").upper * 255).astype(np.uint8))
        area = engine.canvas.to_canvas(shirt, p).filter(ImageFilter.GaussianBlur(1.2))
        cloth = Image.effect_noise(base.size, 18).convert("L")
        bands = [cloth.point(lambda v, c=c: max(0, min(255, v - 128 + c))) for c in (20, 40, 120)]
        cloth = Image.merge("RGB", bands)
        return GenerationResult(imaging.to_png(Image.composite(cloth, base, area)), "mock", "mock-1")


async def _shoot(client, monkeypatch, later):
    provider = _Provider(later)
    monkeypatch.setattr("app.workers.pipeline.route", lambda name: [(provider, "mock-1")])
    h = await signup(client, f"arch-{uuid.uuid4().hex[:8]}@example.com")
    key = await upload(client, h, garment_photo("full"))
    body = {"name": "Jacket", "category": "top", "source_keys": [key]}
    g = (await client.post("/v1/Apparels", headers=h, json=body)).json()
    preset = next(p for p in (await client.get("/v1/presets", headers=h)).json() if p["slug"] == "street-lifestyle")
    before = (await client.get("/v1/credits", headers=h)).json()["balance"]
    r = await client.post(
        "/v1/shoots",
        headers={**h, "Idempotency-Key": uuid.uuid4().hex},
        json={"Apparel_id": g["id"], "preset_id": preset["id"], "num_images": 1, "style_id": "fence",
              "reference_locked": True},
    )
    assert r.status_code == 201, r.text
    shoot = (await client.get(f"/v1/shoots/{r.json()['id']}", headers=h)).json()
    after = (await client.get("/v1/credits", headers=h)).json()["balance"]
    return h, shoot, provider, before, after


@pytest.mark.asyncio(loop_scope="session")
async def test_wrong_sleeves_twice_is_rejected_and_refunded(client, monkeypatch):
    h, shoot, provider, before, after = await _shoot(client, monkeypatch, "bad")
    out = shoot["outputs"][0]
    assert len(provider.calls) == 2  # bounded: one repair, no more
    assert out["status"] == "failed" and out["accepted"] is False and before == after
    assert "rejected_key" not in out["qa_details"]
    codes = {c["code"] for c in out["qa_details"]["quality_report"]["checks"] if c["verdict"] == "FAIL"}
    assert "SLEEVE_LENGTH_MISMATCH" in codes
    r = await client.post(f"/v1/shoots/{shoot['id']}/outputs/{out['id']}/keep", headers=h)
    assert r.status_code == 409
    with sync_session() as db:
        state = db.execute(text("SELECT credit_state FROM outputs WHERE id = :i"), {"i": out["id"]}).scalar_one()
    assert state == "released"


@pytest.mark.asyncio(loop_scope="session")
async def test_wrong_sleeves_are_repaired_once(client, monkeypatch):
    _, shoot, provider, _, _ = await _shoot(client, monkeypatch, "good")
    out = shoot["outputs"][0]
    assert len(provider.calls) == 2 and "sleeves are wrong" in provider.calls[1].prompt
    checks_ = {c["name"]: c for c in out["qa_details"]["quality_report"]["checks"]}
    assert checks_["garment_sleeve_length"]["verdict"] == "PASS", checks_
    assert checks_["protected_pixels_unchanged"]["verdict"] == "PASS"
    assert out["status"] == "needs_review" and out["accepted"] is False  # unverified details still block


@pytest.mark.asyncio(loop_scope="session")
async def test_the_brand_can_correct_the_sleeve_length(client):
    h = await signup(client, f"arch-c-{uuid.uuid4().hex[:8]}@example.com")
    key = await upload(client, h, garment_photo("full"))
    body = {"name": "J", "category": "top", "source_keys": [key]}
    g = (await client.post("/v1/Apparels", headers=h, json=body)).json()
    url = f"/v1/Apparels/{g['id']}/confirm"
    assert (await client.post(url, headers=h, json={"sleeve_length": "very long"})).status_code == 422
    r = await client.post(url, headers=h, json={"sleeve_length": "short"})
    assert r.status_code == 200 and r.json()["Apparel_json"]["confirmed"]["sleeve_length"] == "short"
    rows = (await client.get("/v1/reference-compatibility", headers=h, params={"apparel_id": g["id"]})).json()
    assert next(x for x in rows if x["style_id"] == "car_golden")["reason"] == "would_invent_arm"


@pytest.mark.parametrize("entry", PREPARED)
def test_geometry_loads_without_encoding_the_photo(entry, monkeypatch):
    """Checking which photos fit looks at all of them; encoding each as PNG kept the page waiting for 33 s."""
    size = master(entry).size
    regions.load_body.cache_clear()
    monkeypatch.setattr(style_library, "library_png", lambda *_: pytest.fail("encoded the whole photo"))
    assert regions.load_body(entry).size == size
    assert not regions._is_master_size((size[1], size[0]), entry)


def test_a_loose_jacket_fits_inside_the_region_without_being_cut():
    """The first real full-sleeve result was sliced under the arm, at the waist and inside the sleeve (regions-1)."""
    body, m = regions.load_body("fence"), master()
    want = dressed("fence", ease=1.7)  # sleeves well wider than the arm
    drawn = np.linalg.norm(np.asarray(want).astype(int) - np.asarray(m), axis=2) > 25
    shifted = Image.fromarray(np.clip(np.asarray(want).astype(int) + 9, 0, 255).astype(np.uint8))  # as providers do
    t = target("fence")
    comp = composite.composite(
        style_library.library_png("fence"), shifted, t.bundle, composite.garment_take(t.bundle, drawn, body.upper)
    )
    edges = checks.edge_reading(
        checks._lab(imaging.load(comp.png)), checks._lab(m), body.head | body.hands | body.occluder,
        cloth_colours(want, drawn),
    )  # fmt: skip
    assert comp.protected_changed == 0 and checks.edge_check(edges).verdict == P, edges


def test_loose_fragments_beside_the_garment_stay_the_photograph():
    body, t = regions.load_body("fence"), target("fence")
    x, y = 1150, 1060  # right of the hanging arm, where a real output had a floating sliver
    drawn = body.upper.copy()
    drawn[y - 30 : y + 30, x - 4 : x + 4] = True
    assert t.bundle.effective_editable()[y, x] and not body.upper[y, x]
    assert not composite.garment_take(t.bundle, drawn, body.upper)[y, x]


BROWN, TAN, SKY = np.float32([18, 14, 11]), np.float32([54, 17, 34]), np.float32([70, -5, -15])


def _edge_verdict(colour, colours, *, wires=False):
    """A block of `colour` drawn on plain sky. Without `wires` it is cut off by the edited area; with them it ends
    inside it, next to scenery the provider redrew."""
    photo = np.tile(SKY, (600, 600, 1))
    out = photo.copy()
    out[100:500, 100:500] = colour
    if wires:
        out[88:512, 88:512] = np.where((out[88:512, 88:512] == SKY).all(2, keepdims=True), SKY + 1, colour)
        out[88:512:12, 88:100] = out[88:512:12, 500:512] = [20, 0, 0]  # thin and dark, like the cloth
    return checks.edge_check(checks.edge_reading(out, photo, np.zeros((600, 600), bool), colours)).verdict


def test_cut_cloth_fails_and_redrawn_wires_do_not():
    assert _edge_verdict(BROWN, [(BROWN, 1.0)]) == F
    assert _edge_verdict(BROWN, [(BROWN, 1.0)], wires=True) == P


def test_a_cut_contrast_part_still_fails():
    assert _edge_verdict(TAN, [(BROWN, 0.97), (TAN, 0.03)]) == F


def test_an_outline_in_unknown_colours_is_unknown_not_pass():
    assert _edge_verdict(np.float32([50, 60, 40]), [(BROWN, 1.0)]) == U


def test_redrawn_sky_beside_the_garment_fades_into_the_photograph():
    """A real output had a pale strip along the jacket: the provider's sky, kept whole for the contour margin."""
    body, m = regions.load_body("fence"), master()
    want = dressed("fence", ease=1.7)
    drawn = np.linalg.norm(np.asarray(want).astype(int) - np.asarray(m), axis=2) > 25
    shifted = Image.fromarray(np.clip(np.asarray(want).astype(int) + 20, 0, 255).astype(np.uint8))
    b = target("fence").bundle
    take = composite.garment_take(b, drawn, body.upper)
    core = composite.garment_take(b, drawn, body.upper, composite.CORE_MARGIN)
    png = style_library.library_png("fence")
    a, band = np.asarray(m).astype(int), take & ~core
    strip, faded = (
        np.abs(np.asarray(imaging.load(composite.composite(png, shifted, b, take, c).png)) - a)[band].mean()
        for c in (None, core)
    )
    assert band.sum() > 5_000 and faded < 0.8 * strip
    edges = checks.edge_reading(
        checks._lab(imaging.load(composite.composite(png, shifted, b, take, core).png)), checks._lab(m),
        body.head | body.hands | body.occluder, cloth_colours(want, drawn),
    )  # fmt: skip
    assert checks.edge_check(edges).verdict == P, edges


@pytest.mark.parametrize("entry", ["fence", "red_studio", "sofa_flash"])
def test_a_short_sleeve_leaves_the_forearm_alone(entry):
    """The room for a loose jacket must not let a T-shirt sleeve grow down the arm."""
    body, editable = regions.load_body(entry), target(entry, SHORT).bundle.effective_editable()
    shirt = regions._grow(body.upper, round(0.014 * max(body.size)))
    for limb in body.arms:
        for at in np.arange(0.62, min(limb.visible_to, 0.97), 0.05):
            x, y = (int(v) for v in limb.at(at))
            assert shirt[y, x] or not editable[y, x], (entry, limb.name, at)
