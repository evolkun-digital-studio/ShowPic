"""Top + bottom in one reference-locked shoot (app.locked.outfit): pair rules, the 3-image prompt, the plan, and
the API (refusals before any credit hold, both garments reach the provider, single-garment shoots unchanged)."""

import pytest

from app.ai import style_library
from app.locked import outfit
from app.locked import prompt as locked_prompt
from tests.test_generation_speed import provider_spy  # noqa: F401 (fixture)

FULL_FRONT = "red_studio"  # head-to-toe, front
HALF_FRONT = "street_walk"  # thigh-up, front
BACK_VIEW = "garage"


def entry(entry_id):
    return style_library.get_entry(entry_id)


@pytest.mark.parametrize(
    "top, top_meta, bottom, bottom_meta, photo, ok, reason",
    [
        ("top", {}, "trousers", {}, FULL_FRONT, True, None),
        ("jacket", {}, "jeans", {}, FULL_FRONT, True, None),
        ("knitwear", {}, "skirt", {}, FULL_FRONT, True, None),
        ("top", {}, "trousers", {}, HALF_FRONT, False, "bottom_garment_cut_off"),  # no invisible legs
        ("coat", {}, "trousers", {}, HALF_FRONT, False, "garment_cut_off"),  # the top itself is refused first
        ("top", {}, "trousers", {}, BACK_VIEW, False, "back_view_unseen"),
        ("top", {"view": "back"}, "trousers", {}, BACK_VIEW, False, "bottom_back_view_unseen"),
        ("top", {"view": "back"}, "trousers", {"view": "back"}, BACK_VIEW, True, None),
        ("dress", {}, "trousers", {}, FULL_FRONT, False, "outfit_top_required"),
        ("trousers", {}, "jeans", {}, FULL_FRONT, False, "outfit_top_required"),
        ("top", {}, "jacket", {}, FULL_FRONT, False, "outfit_bottom_required"),
        ("top", {}, "other", {}, FULL_FRONT, False, "outfit_bottom_required"),
    ],
)
def test_pair_matrix(top, top_meta, bottom, bottom_meta, photo, ok, reason):
    d = outfit.decide_pair(top, top_meta, bottom, bottom_meta, entry(photo))
    assert (d.compatible, d.reason) == (ok, reason)
    assert ok or d.message  # every refusal has customer-facing text
    if ok:
        assert d.slot in outfit.TOP_SLOTS


def test_pair_refuses_a_photo_with_a_mask_bundle(monkeypatch):
    monkeypatch.setattr(outfit, "has_mask_bundle", lambda e: True)
    d = outfit.decide_pair("top", {}, "trousers", {}, entry(FULL_FRONT))
    assert (d.compatible, d.reason) == (False, "outfit_masked_photo")


def test_bottom_id_reads_only_the_outfit_param():
    assert outfit.bottom_id(None) is None
    assert outfit.bottom_id({"style_id": "x"}) is None
    assert outfit.bottom_id({outfit.PARAM: {"bottom_apparel_id": "abc"}}) == "abc"


@pytest.mark.parametrize("slot", sorted(outfit.TOP_SLOTS))
@pytest.mark.parametrize(
    "kw",
    [
        {},
        {"face_refresh": True},
        {"face_variation": True},
        {"scene_variation": True},
        {"physique": "woman"},
        {"remove_reference_upper_layers": True},
        {"face_variation": True, "scene_variation": True, "physique": "man"},
    ],
)
def test_pair_prompt_names_three_images_and_replaces_both(slot, kw):
    text = outfit.pair_prompt(locked_prompt.build(slot, **kw))
    assert "Image 3 is the BOTTOM PRODUCT" in text
    assert "TWO GARMENTS CHANGE" in text
    assert "THE BOTTOM PRODUCT:" in text
    # the single-garment rules that would keep the old trousers are gone
    assert locked_prompt.COMPLEMENTARY_RULE not in text
    assert outfit.SINGLE_UPPER_LAST not in text
    # fidelity rules cover the bottom as well as the top
    assert "reproduce the BOTTOM PRODUCT exactly" in text
    assert "reproduce the PRODUCT exactly" in text
    # still describes no look, camera or light
    lowered = text.lower()
    for block in locked_prompt.face_blocks() + (locked_prompt.FACE_RULE,):
        lowered = lowered.replace(block.lower(), "")
    assert [w for w in locked_prompt.forbidden_terms() if w in lowered] == []
    assert text.rstrip().endswith(locked_prompt.prompts.ADULT_RULE)


def test_plan_pair_keeps_the_top_binding_and_records_the_bottom():
    lp = outfit.plan_pair(entry(FULL_FRONT), "top", {}, b"top-product", "trousers", {}, b"bottom-product")
    single = outfit.locked_engine.plan(entry(FULL_FRONT), "top", {}, b"top-product")
    assert lp.garment_sha256 == single.garment_sha256  # verify's garment_bound gate compares the top
    assert lp.meta["outfit"] is True and lp.meta["bottom_sha256"]
    assert lp.base_png == single.base_png and lp.slot == single.slot
    assert "Image 3 is the BOTTOM PRODUCT" in lp.prompt


def test_plan_pair_refuses_an_incompatible_pair():
    with pytest.raises(outfit.locked_engine.LockedRefused, match="bottom_garment_cut_off"):
        outfit.plan_pair(entry(HALF_FRONT), "top", {}, b"t", "trousers", {}, b"b")


# ---------------------------------------------------------------- API: create, refuse, generate


def _api():
    from tests.test_reference_locked import _apparel, _locked_shoot

    return _apparel, _locked_shoot


@pytest.mark.asyncio(loop_scope="session")
async def test_top_and_bottom_shoot_sends_both_garments(client, provider_spy):  # noqa: F811
    import uuid

    from app.db.models import Output
    from app.db.session import sync_session
    from tests.conftest import signup

    _apparel, _locked_shoot = _api()
    h = await signup(client, f"outfit-{uuid.uuid4().hex[:6]}@example.com")
    top = await _apparel(client, h, "top")
    bottom = await _apparel(client, h, "trousers")

    compat = (await client.get(f"/v1/reference-compatibility?apparel_id={top['id']}&bottom_apparel_id={bottom['id']}",
                               headers=h)).json()  # fmt: skip
    verdicts = {v["style_id"]: v for v in compat}
    assert verdicts[FULL_FRONT]["compatible"] is True
    assert verdicts[HALF_FRONT]["reason"] == "bottom_garment_cut_off" and verdicts[HALF_FRONT]["message"]

    r = await _locked_shoot(client, h, top, FULL_FRONT, bottom_apparel_id=bottom["id"])
    assert r.status_code == 201, r.text
    s = r.json()
    assert s["params"][outfit.PARAM]["bottom_apparel_id"] == bottom["id"]
    assert "bottom_apparel_id" not in s["params"]

    assert 1 <= len(provider_spy) <= 2
    for req in provider_spy:
        assert len(req.reference_pngs) == 1  # image 3: the bottom
        assert "Image 3 is the BOTTOM PRODUCT" in req.prompt
    with sync_session() as db:
        meta = db.get(Output, uuid.UUID(s["outputs"][0]["id"])).generation_meta
    assert meta["input_images"] == [locked_prompt.LIBRARY, locked_prompt.PRODUCT, outfit.BOTTOM]
    assert meta["locked"]["outfit"] is True


@pytest.mark.asyncio(loop_scope="session")
async def test_single_garment_shoot_is_unchanged(client, provider_spy):  # noqa: F811
    import uuid

    from tests.conftest import signup

    _apparel, _locked_shoot = _api()
    h = await signup(client, f"outfit-single-{uuid.uuid4().hex[:6]}@example.com")
    top = await _apparel(client, h, "top")
    r = await _locked_shoot(client, h, top, FULL_FRONT)
    assert r.status_code == 201, r.text
    assert outfit.PARAM not in r.json()["params"]
    assert all(req.reference_pngs == [] and "BOTTOM" not in req.prompt for req in provider_spy)


@pytest.mark.asyncio(loop_scope="session")
async def test_bad_pairs_are_refused_before_credits(client, provider_spy):  # noqa: F811
    import uuid

    from tests.conftest import signup

    _apparel, _locked_shoot = _api()
    h = await signup(client, f"outfit-bad-{uuid.uuid4().hex[:6]}@example.com")
    top = await _apparel(client, h, "top")
    bottom = await _apparel(client, h, "trousers")
    dress = await _apparel(client, h, "dress")
    before = (await client.get("/v1/credits", headers=h)).json()["balance"]

    cases = [
        (top, HALF_FRONT, {"bottom_apparel_id": bottom["id"]}, "bottom_garment_cut_off"),
        (top, FULL_FRONT, {"bottom_apparel_id": dress["id"]}, "outfit_bottom_required"),
        (dress, FULL_FRONT, {"bottom_apparel_id": bottom["id"]}, "outfit_top_required"),
        (top, FULL_FRONT, {"bottom_apparel_id": top["id"]}, "outfit_bottom_required"),
    ]
    for g, photo, extra, reason in cases:
        r = await _locked_shoot(client, h, g, photo, **extra)
        assert r.status_code == 422, (reason, r.text)
        assert r.json()["error"]["details"]["reason"] == reason
    r = await _locked_shoot(client, h, top, FULL_FRONT, bottom_apparel_id=str(uuid.uuid4()))
    assert r.status_code == 404
    assert provider_spy == []
    assert (await client.get("/v1/credits", headers=h)).json()["balance"] == before


def test_pair_prompt_carries_the_bottom_length():
    shorts = {"analysis": {"subcategory": "shorts", "garment_length": "mid-thigh shorts"}}
    text = outfit.pair_prompt(locked_prompt.build("upper"), shorts)
    assert f"The {outfit.BOTTOM} (shorts) as scanned" in text
    assert f"The {outfit.BOTTOM} is a short cut" in text
