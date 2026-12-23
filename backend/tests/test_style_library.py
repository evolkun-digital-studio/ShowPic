"""The built-in style library: every on-model shoot sends exactly one library photo as the STYLE REFERENCE."""

import io
import uuid

import pytest
from PIL import Image

from app.ai import prompts, style_library
from app.ai.providers.mock import MockProvider
from app.db.models import Output
from app.db.session import sync_session
from tests.conftest import signup
from tests.test_flow import ready_Apparel

STUDIO = {"kind": "studio", "slug": "studio-white"}
STREET = {"kind": "lifestyle", "slug": "street-lifestyle"}


def test_all_library_files_exist_and_load():
    entries = style_library.load_library()
    assert len(entries) == 11
    assert len({e["id"] for e in entries}) == 11
    for e in entries:
        assert (style_library.IMAGES_DIR / e["file"]).is_file(), e["file"]
        assert {"framing", "angle", "setting", "light"} <= e.keys()
        assert ("back" in e["tags"]) != ("front" in e["tags"]), e["id"]
        img = Image.open(io.BytesIO(style_library.library_png(e)))
        assert img.format == "PNG" and max(img.size) <= 2048
    assert style_library.library_png(entries[0]) is style_library.library_png(entries[0]["id"])  # cached
    assert "Candid editorial streetwear" in style_library.style_guide()


def test_pick_reference_back_and_front():
    for seed in range(12):
        for preset in (STUDIO, STREET, {"kind": "lifestyle", "slug": "urban-night"}):
            assert "back" in style_library.pick_reference(preset, {"view": "back"}, seed)["tags"]
            assert "back" in style_library.pick_reference(preset, {"side": "back"}, seed)["tags"]
            assert "back" in style_library.pick_reference({**preset, "pose": "back_view"}, {}, seed)["tags"]
            assert "front" in style_library.pick_reference(preset, {}, seed)["tags"]
    # the preset's setting is preferred when an entry has it
    assert style_library.pick_reference(STUDIO, {}, 5)["id"] == "red_studio"
    assert style_library.pick_reference({"kind": "lifestyle", "slug": "urban-night"}, {"view": "back"}, 3)["id"] == (
        "bar_flash"
    )
    assert all("outdoor" in style_library.pick_reference(STREET, None, s)["tags"] for s in range(10))


def test_same_seed_same_entry_new_seed_different():
    first = style_library.pick_reference(STREET, {}, 1234)
    assert all(style_library.pick_reference(STREET, {}, 1234) == first for _ in range(5))
    assert style_library.pick_reference(STREET, {}, 1235) != first


def test_prompt_has_style_rules():
    entry = style_library.get_entry("fence")
    style = {"guide": style_library.style_guide(), "entry": entry}
    labels = [prompts.PRODUCT, prompts.STYLE_REFERENCE]
    p = prompts.build_prompt(STREET, {}, None, image_labels=labels, style=style)
    assert "Image 1 is the PRODUCT Apparel. Image 2 is the STYLE REFERENCE." in p
    assert "Do NOT copy the person" in p and "Do NOT copy any clothing, logo, text or print" in p
    assert "PRODUCT fidelity always wins" in p and style_library.style_guide() in p
    assert f"SCENE: {entry['framing']}; camera {entry['angle']}; {entry['setting']}" in p
    assert not any(shot in p for shot in prompts.SHOTS)  # the library sets the pose
    assert "Apparel (most important)" in p and "PHOTO REALISM" in p

    # the customer's own scene wins; only light and film look come from the reference
    p = prompts.build_prompt(STREET, {}, None, mode="custom", custom_prompt="A rooftop at dusk", image_labels=labels,
                             style=style)  # fmt: skip
    assert "SCENE (from the brand): A rooftop at dusk" in p and entry["setting"] not in p
    assert f"SCENE (light and film look only): {entry['light']}" in p and "Do NOT copy the person" in p

    # flat lays never get a style reference
    p = prompts.build_prompt({"kind": "flatlay"}, {}, None, style=style)
    assert "STYLE REFERENCE" not in p and "STYLE GUIDE" not in p


@pytest.fixture
def provider_spy(monkeypatch):
    calls = []
    original = MockProvider.generate

    def spy(self, req):
        calls.append(req)
        return original(self, req)

    monkeypatch.setattr(MockProvider, "generate", spy)
    return calls


@pytest.mark.asyncio(loop_scope="session")
async def test_shoots_send_one_style_reference(client, provider_spy):
    h = await signup(client, f"style-{uuid.uuid4().hex[:6]}@example.com")
    g = await ready_Apparel(client, h)
    presets = {p["slug"]: p for p in (await client.get("/v1/presets", headers=h)).json()}

    r = await client.post(
        "/v1/shoots",
        headers={**h, "Idempotency-Key": "style-onmodel-1"},
        json={"Apparel_id": g["id"], "preset_id": presets["street-lifestyle"]["id"], "num_images": 2},
    )
    assert r.status_code == 201, r.text
    s = r.json()
    assert provider_spy
    for req in provider_spy:
        pngs = [style_library.library_png(e) for e in style_library.load_library()]
        assert sum(ref in pngs for ref in req.reference_pngs) == 1
        assert req.prompt.count("Image 2 is the STYLE REFERENCE") == 1
        assert "Do NOT copy the person" in req.prompt
    with sync_session() as db:
        outs = [db.get(Output, uuid.UUID(o["id"])) for o in s["outputs"]]
        ids = [o.generation_meta["style_reference"] for o in outs]
        assert all(style_library.get_entry(i) for i in ids) and ids[0] != ids[1]
        assert all(o.generation_meta["input_images"] == ["PRODUCT", "STYLE REFERENCE"] for o in outs)

    # a redo keeps the same library entry
    provider_spy.clear()
    out = s["outputs"][0]
    r = await client.post(f"/v1/shoots/{s['id']}/outputs/{out['id']}/redo", headers=h, json={"reason": "pose"})
    assert r.status_code == 200, r.text
    expected = style_library.library_png(ids[0])
    assert provider_spy and all(expected in req.reference_pngs for req in provider_spy)
    with sync_session() as db:
        assert db.get(Output, uuid.UUID(out["id"])).generation_meta["style_reference"] == ids[0]

    # flat lays send none
    provider_spy.clear()
    r = await client.post(
        "/v1/shoots",
        headers={**h, "Idempotency-Key": "style-flatlay-1"},
        json={"Apparel_id": g["id"], "preset_id": presets["flatlay-linen"]["id"], "num_images": 1},
    )
    assert r.status_code == 201, r.text
    assert provider_spy and all(req.reference_pngs == [] for req in provider_spy)
    assert all("STYLE REFERENCE" not in req.prompt for req in provider_spy)
    with sync_session() as db:
        out = db.get(Output, uuid.UUID(r.json()["outputs"][0]["id"]))
        assert out.generation_meta["style_reference"] is None


def test_direction_lines_for_customer_choices():
    assert prompts.direction_lines("auto", "auto") == []
    assert prompts.direction_lines(None, None) == []
    lines = prompts.direction_lines("low_angle", "golden_hour")
    assert lines[0].startswith("CAMERA ANGLE") and "low angle" in lines[0]
    assert lines[1].startswith("LIGHT") and "golden-hour" in lines[1]


def test_try_params_style_camera_light_validation():
    from pydantic import ValidationError

    from app.ai.tools.base import TryParams

    pid = uuid.uuid4()
    p = TryParams(preset_id=pid, style_id="fence", camera="back", light="flash")
    assert (p.style_id, p.camera, p.light) == ("fence", "back", "flash")
    assert TryParams(preset_id=pid, style_id="none").style_id == "none"
    assert TryParams(preset_id=pid).camera == "auto"
    for bad in ({"style_id": "nope"}, {"camera": "upside_down"}, {"light": "disco"}):
        with pytest.raises(ValidationError):
            TryParams(preset_id=pid, **bad)


def test_choose_style_honours_customer_pick():
    from types import SimpleNamespace

    from app.workers.pipeline import choose_style

    out = SimpleNamespace(generation_meta=None, position=0)
    shoot = lambda sid: SimpleNamespace(id=uuid.uuid4(), params={"style_id": sid})  # noqa: E731
    assert choose_style(shoot("car_golden"), out, STUDIO, {})["id"] == "car_golden"
    assert choose_style(shoot("none"), out, STUDIO, {}) is None
    assert choose_style(shoot(None), out, STUDIO, {}) is not None  # auto pick
    # a redo keeps the entry stored on the output
    redo = SimpleNamespace(generation_meta={"style_reference": "fence"}, position=0)
    assert choose_style(shoot("car_golden"), redo, STUDIO, {})["id"] == "fence"


# ---------------------------------------------------------------- photography schema + style strength
import copy  # noqa: E402
import hashlib  # noqa: E402

LIBRARY_APPAREL = {"category": "jacket", "colours": [{"hex": "#112233"}],
                   "confirmed": {"colour_names": ["navy"], "must_keep": ["logo"]}}  # fmt: skip
LOOK = {"gender": "woman", "skin_tone": "deep", "style": "y2k"}
LABELS = [prompts.PRODUCT, prompts.STYLE_REFERENCE]


def _style(entry_id: str) -> dict:
    return {"guide": style_library.style_guide(), "entry": style_library.get_entry(entry_id)}


def test_every_entry_has_a_valid_photography_block():
    for e in style_library.load_library():
        style_library.validate_entry(e)  # raises on any problem
        assert e["photography"].keys() == style_library.PHOTOGRAPHY_KEYS
        assert isinstance(e["match_strict"], bool)
    # the extreme looks are not forced exactly
    assert {e["id"] for e in style_library.load_library() if not e["match_strict"]} == {"red_studio", "court_fisheye"}


@pytest.mark.parametrize(
    "change, message",
    [
        (lambda e: e.pop("photography"), "missing keys"),
        (lambda e: e.update(lens=35), "unknown keys"),
        (lambda e: e["photography"].update(iso=400), "unknown photography keys"),
        (lambda e: e["photography"].pop("pose"), "missing photography keys"),
        (lambda e: e["photography"].update(grain="extreme"), "photography.grain"),
        (lambda e: e["photography"].update(lens_mm="35mm"), "lens_mm"),
        (lambda e: e["photography"].update(aperture="2.8"), "aperture"),
        (lambda e: e["photography"].update(pose=" "), "photography.pose"),
        (lambda e: e.update(match_strict="yes"), "match_strict"),
    ],
)
def test_validation_rejects_bad_entries(change, message):
    entry = copy.deepcopy(style_library.get_entry("fence"))
    change(entry)
    with pytest.raises(style_library.LibraryError, match=message):
        style_library.validate_entry(entry)
    data = {"entries": [entry]}
    with pytest.raises(style_library.LibraryError):
        style_library.validate(data)


def test_photography_lines_render_every_field():
    e = style_library.get_entry("street_walk")
    camera, grade, pose = prompts.photography_lines(e)
    ph = e["photography"]
    assert camera.startswith("CAMERA (match the style reference exactly): 50mm lens at f/2.8")
    assert ph["subject_distance"] in camera and ph["crop"] in camera and "background softly out of focus" in camera
    assert "Slight motion blur" in camera
    assert grade.startswith("COLOUR GRADE (match the style reference exactly): white balance " + ph["white_balance"])
    for phrase in ("neutral tint", "medium contrast", "slightly lifted blacks", "natural saturation", "no vignette",
                   "visible film grain", "Kodak Portra 400", "not a defect"):  # fmt: skip
        assert phrase in grade, phrase
    assert pose == "POSE (match the style reference exactly): " + ph["pose"]
    # order of the grade phrases follows GRADE_FIELD_ORDER
    assert grade.index("white balance") < grade.index("tint") < grade.index("contrast") < grade.index("grain")
    assert prompts.photography_lines(e, grade_only=True) == [grade]
    # match_strict false: the look, softened for the product
    loose_look = prompts.photography_lines(style_library.get_entry("red_studio"))
    assert all("softened for the product" in line for line in loose_look) and "not a defect" not in loose_look[1]


def test_match_prompt_has_photography_and_no_neutral_grade():
    p = prompts.build_prompt(STREET, LIBRARY_APPAREL, None, position=1, look=LOOK, image_labels=LABELS,
                             style=_style("street_walk"), style_strength="match")  # fmt: skip
    assert prompts.STYLE_MATCH_RULE.format(n=2) in p and prompts.STYLE_REFERENCE_RULE not in p
    assert "CAMERA (match the style reference exactly): 50mm" in p and "COLOUR GRADE (" in p and "POSE (" in p
    assert "SCENE: 3/4 body, front, walking" in p  # the SCENE line stays, the photography comes on top
    assert prompts.ANATOMY_RULES in p
    assert prompts.NEUTRAL_GRADE_RULES not in p and prompts.LEGACY_REALISM_RULES not in p
    assert "True-to-life colours" not in p  # nothing fights the reference's grade
    assert not any(shot in p for shot in prompts.SHOTS) and "CAMERA: shot on" not in p
    assert "Do NOT copy the person" in p and "PRODUCT fidelity still wins" in p
    # the image number follows the labels (a brand model photo before the reference)
    p = prompts.build_prompt(STREET, LIBRARY_APPAREL, {"attributes": {}}, image_labels=[prompts.PRODUCT,
                             prompts.BRAND_MODEL, prompts.STYLE_REFERENCE], style=_style("fence"),
                             style_strength="match")  # fmt: skip
    assert "STYLE REFERENCE (image 3)" in p
    # match_strict false -> the softened rule
    p = prompts.build_prompt(STUDIO, LIBRARY_APPAREL, None, image_labels=LABELS, style=_style("red_studio"),
                             style_strength="match")  # fmt: skip
    assert prompts.STYLE_LOOK_RULE.format(n=2) in p and "softened for the product" in p


def test_no_style_prompt_has_neutral_grade_and_camera():
    p = prompts.build_prompt(STUDIO | {"prompt_template": "White studio."}, LIBRARY_APPAREL, None,
                             style_strength="match")  # fmt: skip
    assert prompts.ANATOMY_RULES in p and prompts.NEUTRAL_GRADE_RULES in p
    assert prompts.CAMERA["studio"] in p and "COLOUR GRADE" not in p


def test_light_only_keeps_the_preset_scene_and_takes_the_grade():
    p = prompts.build_prompt(STREET | {"prompt_template": "Street."}, LIBRARY_APPAREL, None, position=2,
                             image_labels=LABELS, style=_style("car_golden"), style_strength="light_only")  # fmt: skip
    assert "SCENE: Street." in p and prompts.CAMERA["lifestyle"] in p and prompts.SHOTS[2] in p
    assert prompts.STYLE_REFERENCE_LIGHT_ONLY in p and "COLOUR GRADE (" in p
    assert "POSE (" not in p and "CAMERA (match" not in p and prompts.NEUTRAL_GRADE_RULES not in p


def test_custom_mode_caps_match_at_light_only():
    kw = dict(mode="custom", custom_prompt="A rooftop at dusk", image_labels=LABELS, style=_style("fence"))
    p = prompts.build_prompt(STREET, LIBRARY_APPAREL, None, style_strength="match", **kw)
    assert "SCENE (from the brand): A rooftop at dusk" in p and "COLOUR GRADE (" in p
    assert "POSE (" not in p and "CAMERA (match" not in p and prompts.STYLE_MATCH_RULE.format(n=2) not in p
    assert prompts.effective_style_strength("match", "custom") == "light_only"
    assert prompts.effective_style_strength("match", "realistic") == "match"


# sha256 of prompts built by PROMPT_VERSION 2026-12-18.1 (before style_strength) for the inputs below
GOLDEN_2026_12_18 = {
    "style-realistic": "c82c3feefb2463eda5dbf4e9cb7b58ea302163578412b248bd8ddbbf29fb5eb0",
    "style-custom": "51c320c7896ab8f803b88efe1ad1b698969e48db264058213f6d512a47c95967",
    "no-style": "bb96ce3f9c3dd10ecf8d7bf6781f3ecf100d64ead9c0d6f98afebc2209f4f557",
}


def test_loose_builds_exactly_the_previous_prompts():
    """Shoots stored before style_strength existed (= loose) must regenerate with byte-identical prompts."""

    def sha(**kw) -> str:
        return hashlib.sha256(prompts.build_prompt(**kw).encode()).hexdigest()

    base = dict(Apparel=LIBRARY_APPAREL, brand_model=None, look=LOOK, style_strength="loose")
    styled = dict(base, preset={"kind": "lifestyle", "prompt_template": "Street."}, position=1,
                  image_labels=LABELS, style=_style("fence"), custom_prompt="A rooftop at dusk")  # fmt: skip
    assert sha(**styled, mode="realistic") == GOLDEN_2026_12_18["style-realistic"]
    assert sha(**styled, mode="custom") == GOLDEN_2026_12_18["style-custom"]
    plain = dict(base, preset={"kind": "studio", "prompt_template": "White studio."}, position=2)
    assert sha(**plain) == GOLDEN_2026_12_18["no-style"]
    assert prompts.build_prompt(STREET, {}, None) == prompts.build_prompt(STREET, {}, None, style_strength="loose")


def test_style_strength_of_and_direction_lines_for():
    assert prompts.style_strength_of(None) == "loose" and prompts.style_strength_of({}) == "loose"
    assert prompts.style_strength_of({"style_strength": "bogus"}) == "loose"
    assert prompts.style_strength_of({"style_strength": "match"}) == "match"
    both = prompts.direction_lines("low_angle", "flash")
    assert prompts.direction_lines_for("match", "low_angle", "flash", styled=True) == []
    assert prompts.direction_lines_for("light_only", "low_angle", "flash", styled=True) == both[:1]
    assert prompts.direction_lines_for("loose", "low_angle", "flash", styled=True) == both
    assert prompts.direction_lines_for("match", "low_angle", "flash", styled=False) == both  # no reference


def test_try_params_style_strength():
    from pydantic import ValidationError

    from app.ai.tools.base import TryParams

    pid = uuid.uuid4()
    assert TryParams(preset_id=pid).style_strength == "match"
    assert TryParams(preset_id=pid, style_strength="loose").style_strength == "loose"
    with pytest.raises(ValidationError):
        TryParams(preset_id=pid, style_strength="exact")


@pytest.mark.asyncio(loop_scope="session")
async def test_match_shoot_records_strength_sizes_and_style_scores(client, provider_spy):
    h = await signup(client, f"match-{uuid.uuid4().hex[:6]}@example.com")
    g = await ready_Apparel(client, h)
    presets = {p["slug"]: p for p in (await client.get("/v1/presets", headers=h)).json()}
    r = await client.post(
        "/v1/shoots",
        headers={**h, "Idempotency-Key": f"match-{uuid.uuid4().hex[:6]}"},
        json={
            "Apparel_id": g["id"],
            "preset_id": presets["street-lifestyle"]["id"],
            "num_images": 1,
            "style_id": "fence",
            "camera": "low_angle",
            "light": "flash",
        },  # fmt: skip
    )
    assert r.status_code == 201, r.text
    assert provider_spy
    for req in provider_spy:  # 1 call, or 2 when the mock's deliberate hue shift triggers the QA retry
        assert "COLOUR GRADE (match the style reference exactly)" in req.prompt
        assert "CAMERA ANGLE (customer choice" not in req.prompt and "LIGHT (customer choice" not in req.prompt
        assert prompts.NEUTRAL_GRADE_RULES not in req.prompt
    with sync_session() as db:
        out = db.get(Output, uuid.UUID(r.json()["outputs"][0]["id"]))
        meta, details = out.generation_meta, out.qa_details
    assert meta["style_strength"] == "match" and meta["style_reference"] == "fence"
    assert len(meta["input_image_sizes"]) == len(meta["input_images"]) == 2
    ref_w, ref_h = Image.open(io.BytesIO(style_library.library_png("fence"))).size
    assert meta["input_image_sizes"][1] == [ref_w, ref_h]
    assert 0 <= details["style_match"]["style_score"] <= 1 and details["garment_score"] == details["score"]
    tries = details["tries"]
    assert [t["try"] for t in tries] == list(range(1, len(tries) + 1)) and details["attempts"] <= len(tries)
    assert all(t["style_score"] is not None for t in details["tries"])


@pytest.mark.asyncio(loop_scope="session")
async def test_old_shoot_without_style_strength_regenerates_loose(client, provider_spy):
    """A shoot stored before style_strength existed keeps the old prompt (customer camera/light win)."""
    from sqlalchemy import update

    from app.db.models import Shoot

    h = await signup(client, f"loose-{uuid.uuid4().hex[:6]}@example.com")
    g = await ready_Apparel(client, h)
    presets = {p["slug"]: p for p in (await client.get("/v1/presets", headers=h)).json()}
    r = await client.post(
        "/v1/shoots",
        headers={**h, "Idempotency-Key": f"loose-{uuid.uuid4().hex[:6]}"},
        json={
            "Apparel_id": g["id"],
            "preset_id": presets["street-lifestyle"]["id"],
            "num_images": 1,
            "style_id": "fence",
            "camera": "low_angle",
            "light": "flash",
        },  # fmt: skip
    )
    s = r.json()
    with sync_session() as db:  # make it look like a shoot from before style_strength
        shoot = db.get(Shoot, uuid.UUID(s["id"]))
        params = {k: v for k, v in shoot.params.items() if k != "style_strength"}
        db.execute(update(Shoot).where(Shoot.id == shoot.id).values(params=params))
    provider_spy.clear()
    out = s["outputs"][0]
    r = await client.post(f"/v1/shoots/{s['id']}/outputs/{out['id']}/redo", headers=h, json={"reason": "pose"})
    assert r.status_code == 200, r.text
    assert provider_spy
    for req in provider_spy:
        assert prompts.STYLE_REFERENCE_RULE in req.prompt and prompts.LEGACY_REALISM_RULES in req.prompt
        assert "CAMERA ANGLE (customer choice, overrides the style reference): low angle" in req.prompt
        assert "COLOUR GRADE" not in req.prompt
    with sync_session() as db:
        assert db.get(Output, uuid.UUID(out["id"])).generation_meta["style_strength"] == "loose"
