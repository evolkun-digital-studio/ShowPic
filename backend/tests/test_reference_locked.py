"""Reference-locked generation (app.locked): the selected library photograph is edited, only the garment changes.

Covers: removed customisation never reaches a request, legacy stored values cannot override the photo, the right
photo and garment reach the provider, half-body framing is kept, protected pixels stay byte-equal, incompatible
pairs are refused before credits, and the QA gate blocks what was not verified.
"""

import hashlib
import io
import uuid

import numpy as np
import pytest
from PIL import Image
from sqlalchemy import select, update

from app.ai import prompts, style_library
from app.ai.tools.base import TryParams
from app.contracts.quality import QAVerdict, QualityReport
from app.core import storage
from app.core.errors import AppError
from app.db.models import Output, Shoot
from app.db.session import sync_session
from app.locked import canvas, composite, masks, preflight, verify
from app.locked import prompt as locked_prompt
from tests.conftest import signup, upload
from tests.garments import garment_photo
from tests.test_generation_speed import provider_spy  # noqa: F401 (fixture)

FULL_FRONT = "red_studio"  # head-to-toe, front
HALF_FRONT = "street_walk"  # thigh-up, front
BACK_VIEW = "garage"
PRESET = "street-lifestyle"

LOOK_FIELDS = ("gender", "skin_tone", "age", "body_type", "hair", "region", "extras", "vary_model", "style")


def sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def master_of(entry_id: str) -> Image.Image:
    return Image.open(io.BytesIO(style_library.library_png(entry_id))).convert("RGB")


# ---------------------------------------------------------------- canvas: never stretched, never reframed


@pytest.mark.parametrize("size", [(1000, 1500), (1500, 1000), (1200, 1200), (853, 1280), (1280, 720)])
def test_canvas_round_trip_keeps_size_and_aspect(size):
    p = canvas.place(size)
    left, top, right, bottom = p.box
    assert abs((right - left) / (bottom - top) - size[0] / size[1]) < 0.01  # uniform scale only
    master = Image.new("RGB", size, (10, 200, 30))
    back = canvas.from_canvas(canvas.to_canvas(master, p), p)
    assert back.size == size
    assert np.abs(np.asarray(back, dtype=int) - np.asarray(master, dtype=int)).max() <= 2


def test_canvas_refuses_to_stretch_a_wrong_aspect_result():
    p = canvas.place((1000, 1500))
    with pytest.raises(ValueError, match="stretch"):
        canvas.from_canvas(Image.new("RGB", (1536, 1024)), p)


def test_padding_an_edit_paints_is_thrown_away():
    """Anything the model draws in the padding (an extended scene) never reaches the output."""
    p = canvas.place((800, 1600))  # narrower than 1024x1536: side bands
    master = Image.new("RGB", (800, 1600), (50, 50, 50))
    sent = canvas.to_canvas(master, p)
    painted = sent.copy()
    painted.paste((255, 0, 0), (0, 0, p.box[0], p.canvas_size[1]))  # "invisible legs" in the left band
    assert canvas.from_canvas(painted, p).getextrema()[0][1] < 60


# ---------------------------------------------------------------- masks and the deterministic compositor


def _bundle(size, editable_box, protected_box=None, occluder_box=None):
    w, h = size

    def rect(box):
        a = np.zeros((h, w), dtype=bool)
        if box:
            left, top, right, bottom = box
            a[top:bottom, left:right] = True
        return a

    return masks.from_arrays(rect(editable_box), rect(protected_box), rect(occluder_box))


def test_precedence_protected_over_occluder_over_editable():
    b = _bundle((10, 10), (0, 0, 10, 10), protected_box=(0, 0, 5, 10), occluder_box=(5, 0, 7, 10))
    eff = b.effective_editable()
    assert not eff[:, :7].any() and eff[:, 7:].all()


def test_protected_and_occluder_pixels_are_byte_equal():
    size = (64, 96)
    rng = np.random.default_rng(1)
    master = Image.fromarray(rng.integers(0, 255, (96, 64, 3), dtype=np.uint8))
    candidate = Image.fromarray(rng.integers(0, 255, (96, 64, 3), dtype=np.uint8))  # changes every pixel
    b = _bundle(size, (10, 20, 54, 80), protected_box=(10, 20, 54, 30), occluder_box=(30, 50, 40, 60))
    buf = io.BytesIO()
    master.save(buf, format="PNG")
    comp = composite.composite(buf.getvalue(), candidate, b)
    out = np.asarray(Image.open(io.BytesIO(comp.png)).convert("RGB"))
    locked_px = b.locked()
    assert (out[locked_px] == np.asarray(master)[locked_px]).all()
    assert comp.protected_checked and comp.protected_changed == 0 and comp.size == size
    assert comp.changed_bounds is not None and comp.changed_bounds[0] >= 10


def test_without_a_bundle_preservation_is_unproven():
    master = Image.new("RGB", (32, 32), (1, 2, 3))
    buf = io.BytesIO()
    master.save(buf, format="PNG")
    comp = composite.composite(buf.getvalue(), Image.new("RGB", (32, 32), (9, 9, 9)), None)
    assert comp.protected_checked is False and comp.protected_changed is None


def test_mask_bundle_files(tmp_path):
    assert masks.load_bundle("nothing_here", (8, 8), root=tmp_path) is None
    folder = tmp_path / "entry"
    folder.mkdir()
    Image.new("L", (8, 8), 255).save(folder / "editable.png")
    Image.new("L", (8, 8), 0).save(folder / "protected.png")
    assert masks.load_bundle("entry", (8, 8), root=tmp_path).effective_editable().all()
    with pytest.raises(masks.MaskError, match="master"):
        masks.load_bundle("entry", (9, 8), root=tmp_path)  # wrong size is an error, never ignored


# ---------------------------------------------------------------- compatibility, before any credit

SHORT = {"confirmed": {"sleeve_length": "short"}}


@pytest.mark.parametrize(
    "category,meta,entry,ok,reason",
    [
        ("shirt", SHORT, FULL_FRONT, True, None),
        ("shirt", SHORT, HALF_FRONT, True, None),
        ("shirt", {}, FULL_FRONT, False, "sleeve_length_unknown"),  # never guessed
        ("shirt", {}, BACK_VIEW, False, "back_view_unseen"),  # the garment's back was never photographed
        ("shirt", {"view": "back"}, BACK_VIEW, False, "reference_not_prepared"),  # no body geometry yet
        ("shirt", {"view": "back"}, FULL_FRONT, False, "front_view_unseen"),
        ("trousers", {}, HALF_FRONT, False, "garment_cut_off"),  # no invisible legs
        ("trousers", {"confirmed": {"leg_length": "full"}}, FULL_FRONT, True, None),
        ("trousers", {}, FULL_FRONT, False, "leg_length_unknown"),
        ("gown", {}, "court_fisheye", False, "garment_cut_off"),  # knee-up
        ("dress", {"confirmed": {"sleeve_length": "short", "leg_length": "knee"}}, "court_fisheye", True, None),
        ("other", {}, FULL_FRONT, False, "category_unsupported"),
    ],
)
def test_compatibility_matrix(category, meta, entry, ok, reason):
    d = preflight.decide(category, meta, style_library.get_entry(entry))
    assert (d.compatible, d.reason) == (ok, reason)
    assert ok or d.message


def test_reach_reads_the_crop_before_the_framing():
    assert preflight.reach(style_library.get_entry("car_windscreen")) == "hip"  # "3/4 body" framing, hip-up crop
    assert preflight.reach(style_library.get_entry(HALF_FRONT)) == "thigh"
    assert preflight.reach(style_library.get_entry(FULL_FRONT)) == "full"


# ---------------------------------------------------------------- prompt: garment only


@pytest.mark.parametrize("slot", sorted(locked_prompt.SLOT_TEXT))
def test_locked_prompt_never_describes_the_person_or_photography(slot):
    text = locked_prompt.build(slot).lower()
    hits = [w for w in locked_prompt.forbidden_terms() if w in text]
    assert hits == []
    for rule in ("inside neck label", "back print never appears on the front", "do not invent pockets"):
        assert rule in text


# ---------------------------------------------------------------- face variation (settings.locked_face_variation)


def _annotated_body():
    from app.locked import regions

    for entry in style_library.load_library():
        body = regions.load_body(entry["id"])
        if body is not None and body.arms:
            return body
    pytest.skip("no library photograph has prepared body geometry")


def test_face_variation_puts_the_head_in_the_edit_and_keeps_the_hands_out():
    """The whole point of the option: the face may be redrawn. Everything else it protects stays protected."""
    from app.locked import regions

    body = _annotated_body()
    common = dict(sleeve="full", leg=None, category="jacket")
    off = regions.target(body, "upper", face_editable=False, **common)
    on = regions.target(body, "upper", face_editable=True, **common)

    assert not (off.bundle.effective_editable() & body.head).any(), "the head must be protected by default"
    assert (on.bundle.effective_editable() & body.head).sum() == body.head.sum(), "the whole head becomes editable"
    for t in (off, on):
        assert (t.bundle.protected & body.hands).sum() == body.hands.sum(), "hands stay protected either way"


def test_face_variation_asks_for_a_small_change_and_no_look_vocabulary():
    """The prompt may not describe the person: the same lint as the ordinary prompt, plus the face wording."""
    for slot in ("upper", "outer", "lower", "full"):
        text = locked_prompt.build(slot, None, face_variation=True).lower()
        assert [w for w in locked_prompt.forbidden_terms() if w in text] == [], slot
        assert "slightly different face" in text
        assert "nothing below the chin changes" in text
        assert "the hair and any headwear stay exactly as photographed" in text
    plain = locked_prompt.build("upper", None).lower()
    assert "the same person, face" in plain, "the default still pins the person"
    assert "different face" not in plain


def test_face_variation_never_claims_the_identity_was_kept():
    """With the head inside the edit, nothing measures the head: the check is mandatory and UNKNOWN, never a PASS
    and never NOT_APPLICABLE, which would retire the pose and hair it still covers."""
    report = _report(_comp(0), face_variation=True)
    check = next(c for c in report.checks if c.name == "identity_pose_unchanged")
    assert check.mandatory
    assert check.effective_verdict() is QAVerdict.UNKNOWN
    assert "face variation is on" in check.reason.lower()
    assert not report.acceptance().accepted, "an unchecked head must not be downloadable as accepted"
    # what is still proven by construction is untouched
    assert next(c for c in report.checks if c.name == "protected_pixels_unchanged").verdict is QAVerdict.PASS


def test_without_face_variation_the_identity_check_is_unchanged():
    report = _report(_comp(0))
    check = next(c for c in report.checks if c.name == "identity_pose_unchanged")
    assert check.effective_verdict() is QAVerdict.PASS
    assert "face variation" not in check.reason.lower()


# ---------------------------------------------------------------- verification and the gate


def _comp(protected_changed, checked=True, size=(10, 10)):
    return composite.CompositeResult(b"", size, "m", "c", checked, protected_changed, 0, None)


def _report(comp, **over):
    args = dict(comp=comp, expected_master_sha256="a", sent_master_sha256="a", expected_garment_sha256="g",
                sent_garment_sha256="g", master_size=(10, 10), colour_score=0.9)  # fmt: skip
    return verify.report(**{**args, **over})


def test_no_mask_bundle_blocks_acceptance():
    rep = _report(_comp(None, checked=False))
    decision = rep.acceptance()
    assert not decision.accepted
    assert "protected_pixels_unchanged" in [c.name for c in decision.blocking]


def test_unbuilt_garment_gates_are_unknown_not_pass(monkeypatch):
    rep = _report(_comp(0))
    verdicts = {c.name: c.verdict for c in rep.checks}
    assert verdicts["protected_pixels_unchanged"] == QAVerdict.PASS
    assert verdicts["identity_pose_unchanged"] == QAVerdict.PASS
    for name in verify.MANDATORY_GARMENT_CHECKS:
        assert verdicts[name] == QAVerdict.UNKNOWN
    assert not rep.acceptance().accepted
    monkeypatch.setattr(verify, "MANDATORY_GARMENT_CHECKS", ())  # as if every garment gate had passed
    assert _report(_comp(0)).acceptance().accepted
    assert not _report(_comp(0), regions_reviewed=False).acceptance().accepted  # unsigned outlines prove nothing


@pytest.mark.parametrize(
    "over,failing",
    [
        ({"sent_master_sha256": "other"}, "library_photo_bound"),
        ({"sent_garment_sha256": "other"}, "garment_bound"),
        ({"master_size": (12, 10)}, "framing_preserved"),
    ],
)
def test_wrong_photo_garment_or_framing_fails(over, failing):
    rep = _report(_comp(0), **over)
    assert {c.name: c.verdict for c in rep.checks}[failing] == QAVerdict.FAIL
    assert not rep.acceptance().accepted


def test_changed_protected_pixels_fail():
    rep = _report(_comp(5))
    assert {c.name: c.verdict for c in rep.checks}["protected_pixels_unchanged"] == QAVerdict.FAIL


# ---------------------------------------------------------------- request parameters


def _params(**extra):
    return {"preset_id": str(uuid.uuid4()), "style_id": FULL_FRONT, "reference_locked": True, **extra}


def test_locked_params_reset_every_customisation():
    p = TryParams.model_validate(
        _params(
            look={
                "gender": "man",
                "skin_tone": "fair",
                "hair": "buzz",
                "age": "25_34",
                "body_type": "athletic",
                "vary_model": True,
            },
            camera="side",
            light="golden_hour",
            copy_look=True,
            style_strength="loose",
        )  # fmt: skip
    )
    stored = p.model_dump(mode="json")
    assert stored["look"] == TryParams.model_fields["look"].default.model_dump(mode="json")
    assert (stored["camera"], stored["light"], stored["copy_look"]) == ("auto", "auto", False)
    assert stored["reference_locked"] is True and stored["style_id"] == FULL_FRONT


@pytest.mark.parametrize(
    "extra,code",
    [
        ({"style_id": None}, "reference_required"),
        ({"style_id": "none"}, "reference_required"),
        ({"brand_model_id": str(uuid.uuid4())}, "brand_model_not_allowed"),
        ({"prompt_mode": "custom", "custom_prompt": "a model on a beach at noon"}, "custom_prompt_not_allowed"),
    ],
)
def test_locked_params_refuse_conflicting_choices(extra, code):
    with pytest.raises(AppError) as exc:
        TryParams.model_validate(_params(**extra))
    assert exc.value.code == code


def test_legacy_params_are_unchanged_without_the_flag():
    p = TryParams.model_validate({"preset_id": str(uuid.uuid4()), "look": {"gender": "man"}, "camera": "side"})
    assert p.reference_locked is False and p.look.gender == "man" and p.camera == "side"


# ---------------------------------------------------------------- end to end (mock provider)


async def _apparel(client, h, category: str, **confirm) -> dict:
    key = await upload(client, h, garment_photo("short"))
    body = {"name": "Garment", "category": category, "source_keys": [key]}
    r = await client.post("/v1/Apparels", headers=h, json=body)
    assert r.status_code == 201, r.text
    g = (await client.get(f"/v1/Apparels/{r.json()['id']}", headers=h)).json()
    assert g["status"] == "ready", g
    if confirm:
        g = (await client.post(f"/v1/Apparels/{g['id']}/confirm", headers=h, json=confirm)).json()
    return g


async def _locked_shoot(client, h, g, entry_id: str, **extra):
    presets = {p["slug"]: p for p in (await client.get("/v1/presets", headers=h)).json()}
    return await client.post(
        "/v1/shoots",
        headers={**h, "Idempotency-Key": f"locked-{uuid.uuid4().hex}"},
        json={
            "Apparel_id": g["id"],
            "preset_id": presets[PRESET]["id"],
            "num_images": 1,
            "style_id": entry_id,
            "reference_locked": True,
            **extra,
        },  # fmt: skip
    )


def _assert_no_customisation(prompt: str):
    low = prompt.lower()
    assert [w for w in locked_prompt.forbidden_terms() if w in low] == []
    assert "MODEL:" not in prompt and "CAMERA" not in prompt and "STYLE REFERENCE" not in prompt


@pytest.mark.asyncio(loop_scope="session")
async def test_locked_shoot_end_to_end(client, provider_spy):  # noqa: F811
    h = await signup(client, f"locked-{uuid.uuid4().hex[:6]}@example.com")
    g = await _apparel(client, h, "shirt")
    camera = next(k for k in prompts.CAMERA_ANGLES if k != "auto")
    light = next(k for k in prompts.LIGHTS if k != "auto")
    r = await _locked_shoot(
        client, h, g, FULL_FRONT,
        look={"gender": "man", "skin_tone": "fair", "hair": "buzz"}, camera=camera, light=light, copy_look=True,
    )  # fmt: skip
    assert r.status_code == 201, r.text
    s = r.json()
    assert s["params"]["reference_locked"] is True
    assert s["params"]["camera"] == "auto" and s["params"]["light"] == "auto" and s["params"]["copy_look"] is False
    assert all(s["look"][k] in ("any", "auto", False, []) for k in LOOK_FIELDS if k in s["look"])

    # the selected library photograph reaches the provider as the image being edited, and nothing else but the garment
    # (one call, or two when the QA retry runs: every try is the same locked request)
    assert 1 <= len(provider_spy) <= 2
    master = master_of(FULL_FRONT)
    p = canvas.place(master.size)
    expected_base = io.BytesIO()
    canvas.to_canvas(master, p).save(expected_base, format="PNG")
    for req in provider_spy:
        assert sha(req.base_png) == sha(expected_base.getvalue())
        assert req.reference_pngs == [] and req.size == p.size_str and req.partial_images == 0
        _assert_no_customisation(req.prompt)

    with sync_session() as db:
        out = db.get(Output, uuid.UUID(s["outputs"][0]["id"]))
        meta, details, image_key = out.generation_meta, out.qa_details, out.image_key
    assert meta["reference_locked"] is True and meta["style_reference"] == FULL_FRONT
    assert meta["locked"]["master_sha256"] == sha(style_library.library_png(FULL_FRONT))
    assert meta["input_images"] == [locked_prompt.LIBRARY, locked_prompt.PRODUCT]
    assert "resolved_look" not in meta and "subject_source" not in meta
    with Image.open(io.BytesIO(storage.get_bytes(image_key))) as im:
        assert im.size == master.size and im.format == "PNG"  # canonical, lossless, the master's grid

    # nobody has signed off this photo's outlines and no vision inspector is enabled: those stay UNKNOWN, so the image
    # is shown but cannot be kept or downloaded, whatever the measured checks say
    rep = QualityReport.from_dict(details["quality_report"])
    verdicts = {c.name: c.verdict for c in rep.checks}
    for name in ("library_photo_bound", "garment_bound", "framing_preserved", "protected_pixels_unchanged"):
        assert verdicts[name] == QAVerdict.PASS, name
    assert verdicts["garment_sleeve_length"] == QAVerdict.PASS, rep
    assert verdicts["identity_pose_unchanged"] == QAVerdict.UNKNOWN
    assert verdicts["garment_construction"] == QAVerdict.UNKNOWN
    assert rep.failures() == ()
    shoot = (await client.get(f"/v1/shoots/{s['id']}", headers=h)).json()
    o = shoot["outputs"][0]
    assert o["status"] == "needs_review" and o["accepted"] is False and o["blocked_reason"]
    before = (await client.get("/v1/credits", headers=h)).json()["balance"]
    r = await client.post(f"/v1/shoots/{s['id']}/outputs/{o['id']}/keep", headers=h)
    assert r.status_code == 409 and r.json()["error"]["code"] == "qa_blocked"
    assert (await client.get("/v1/credits", headers=h)).json()["balance"] == before


@pytest.mark.asyncio(loop_scope="session")
async def test_half_body_framing_and_protected_pixels(client, provider_spy, tmp_path, monkeypatch):  # noqa: F811
    """A thigh-up library photo stays thigh-up, same size, and every protected pixel is the master's even though the
    (mock) model tints the whole image. An approved bundle's protected mask is added to the photo's own."""
    master = master_of(HALF_FRONT)
    w, h_ = master.size
    folder = tmp_path / HALF_FRONT
    folder.mkdir()
    editable = Image.new("L", master.size, 0)
    editable.paste(255, (w // 4, h_ // 3, 3 * w // 4, 2 * h_ // 3))  # the torso band
    editable.save(folder / "editable.png")
    protected = Image.new("L", master.size, 0)
    protected.paste(255, (0, 0, w, h_ // 3 + 10))  # head and shoulders, overlapping the editable band
    protected.save(folder / "protected.png")
    monkeypatch.setattr(masks, "MASKS_DIR", tmp_path)

    hh = await signup(client, f"locked-half-{uuid.uuid4().hex[:6]}@example.com")
    g = await _apparel(client, hh, "tshirt")
    r = await _locked_shoot(client, hh, g, HALF_FRONT)
    assert r.status_code == 201, r.text
    assert provider_spy[0].mask_png is not None  # the edit is limited by the mask, not only by the prompt
    with sync_session() as db:
        out = db.get(Output, uuid.UUID(r.json()["outputs"][0]["id"]))
        meta, image_key = out.generation_meta, out.image_key
    with Image.open(io.BytesIO(storage.get_bytes(image_key))) as im:
        result = np.asarray(im.convert("RGB"))
    assert result.shape[:2] == (h_, w)
    bundle = masks.load_bundle(HALF_FRONT, master.size, root=tmp_path)
    kept = bundle.protected | bundle.occluder
    assert kept.any() and (result[kept] == np.asarray(master)[kept]).all()
    assert meta["locked"]["protected_checked"] is True and meta["locked"]["protected_changed"] == 0
    assert meta["locked"]["changed_bounds"][1] >= h_ // 3 + 10


@pytest.mark.asyncio(loop_scope="session")
async def test_incompatible_pair_is_refused_before_credits(client, provider_spy):  # noqa: F811
    h = await signup(client, f"locked-refuse-{uuid.uuid4().hex[:6]}@example.com")
    g = await _apparel(client, h, "trousers", leg_length="full")
    before = (await client.get("/v1/credits", headers=h)).json()["balance"]
    r = await _locked_shoot(client, h, g, HALF_FRONT)
    assert r.status_code == 422 and r.json()["error"]["code"] == "incompatible_reference"
    assert r.json()["error"]["details"]["reason"] == "garment_cut_off"
    assert (await client.get("/v1/credits", headers=h)).json()["balance"] == before
    assert provider_spy == []
    assert (await client.get("/v1/shoots", headers=h)).json() == []

    r = await client.get("/v1/reference-compatibility", headers=h, params={"apparel_id": g["id"]})
    verdicts = {e["style_id"]: e for e in r.json()}
    assert verdicts[HALF_FRONT]["compatible"] is False and verdicts[HALF_FRONT]["message"]
    assert verdicts[FULL_FRONT]["compatible"] is True
    assert set(verdicts) == {e["id"] for e in style_library.load_library()}
    assert all(set(e) == {"style_id", "name", "compatible", "reason", "message"} for e in r.json())


@pytest.mark.asyncio(loop_scope="session")
async def test_redo_stays_locked_whatever_is_stored(client, provider_spy):  # noqa: F811
    """Regeneration uses the same photo and the neutral prompt, even if stale look / camera values were stored."""
    h = await signup(client, f"locked-redo-{uuid.uuid4().hex[:6]}@example.com")
    g = await _apparel(client, h, "shirt")
    s = (await _locked_shoot(client, h, g, FULL_FRONT)).json()
    first, calls = provider_spy[0], len(provider_spy)
    with sync_session() as db:  # simulate legacy defaults / an old client writing look fields into the row
        db.execute(
            update(Shoot)
            .where(Shoot.id == uuid.UUID(s["id"]))
            .values(
                look={"gender": "man", "skin_tone": "fair", "hair": "buzz", "region": "south_asian"},
                params={
                    **s["params"],
                    "camera": "side",
                    "light": "golden_hour",
                    "copy_look": True,
                    "style_strength": "loose",
                },
            )  # fmt: skip
        )
    oid = s["outputs"][0]["id"]
    r = await client.post(f"/v1/shoots/{s['id']}/outputs/{oid}/redo", headers=h, json={"reason": "fit"})
    assert r.status_code == 200, r.text
    assert len(provider_spy) > calls
    for again in provider_spy[calls:]:
        assert sha(again.base_png) == sha(first.base_png) and again.prompt == first.prompt
        _assert_no_customisation(again.prompt)
    with sync_session() as db:
        meta = db.scalar(select(Output.generation_meta).where(Output.id == uuid.UUID(oid)))
    assert meta["reference_locked"] is True and "copy_look" in meta and meta["copy_look"] is False
