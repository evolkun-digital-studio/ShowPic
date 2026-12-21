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
    assert all(prompts.REALISM_RULES not in req.prompt for req in provider_spy)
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
