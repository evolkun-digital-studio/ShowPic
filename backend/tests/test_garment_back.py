"""Optional back upload: compatibility and the actual locked provider request."""
import uuid
import pytest
from app.ai import imaging, style_library
from app.core import storage
from app.locked import preflight
from tests.conftest import Apparel_photo, signup, upload
from tests.test_generation_speed import provider_spy  # noqa: F401
from tests.test_reference_locked import _locked_shoot


@pytest.mark.parametrize("meta,side", [(None, "front"), ({}, "front"),
    ({"view": "front"}, "front"), ({"view": "back"}, "back"), ({"side": "back"}, "back"),
    ({"view": "back", "back_source_key": "back.png"}, "back")])
def test_garment_side(meta, side):
    assert preflight.garment_side(meta) == side


@pytest.mark.asyncio(loop_scope="session")
@pytest.mark.parametrize("with_back", [False, True])
async def test_back_upload_compatibility_and_provider(client, provider_spy, with_back):
    h = await signup(client, f"back-{uuid.uuid4().hex[:8]}@example.com")
    before = (await client.get("/v1/credits", headers=h)).json()["balance"]
    front = await upload(client, h, Apparel_photo())
    keys = [front]
    if with_back:
        keys.append(await upload(client, h, Apparel_photo(colour=(170, 20, 50))))
    r = await client.post("/v1/Apparels", headers=h, json={"name": "Two views", "category": "shirt", "source_keys": keys})
    assert r.status_code == 201, r.text
    g = (await client.get(f"/v1/Apparels/{r.json()['id']}", headers=h)).json()
    assert g["status"] == "VERIFIED", g
    assert (await client.get("/v1/credits", headers=h)).json()["balance"] == before
    assert preflight.garment_side(g["Apparel_json"]) == ("back" if with_back else "front")
    # Both photos remain usable; a back-only legacy marking still refuses a front reference.
    assert preflight.decide("shirt", g["Apparel_json"], style_library.get_entry("red_studio")).compatible
    assert not preflight.decide("shirt", {"side": "back"}, style_library.get_entry("red_studio")).compatible
    compatibility = await client.get(f"/v1/reference-compatibility?apparel_id={g['id']}", headers=h)
    assert compatibility.status_code == 200, compatibility.text
    back = next(e for e in compatibility.json() if e["style_id"] == "garage")
    assert back["compatible"] is with_back
    assert back["reason"] == (None if with_back else "back_view_unseen")
    response = await _locked_shoot(client, h, g, "garage")
    if not with_back:
        assert response.status_code == 422 and not provider_spy
        return
    assert response.status_code == 201, response.text
    assert provider_spy
    expected = storage.get_bytes(g["Apparel_json"]["back_source_key"])
    # The product is the second input to locked generation (the library is first).
    from app.workers.pipeline import sent_image
    from app.core.config import settings
    sent, _ = sent_image(expected, settings.provider_product_max_side, "png")
    assert provider_spy[0].Apparel_png == sent
    provider_spy.clear()
    front_shoot = await _locked_shoot(client, h, g, "red_studio")
    assert front_shoot.status_code == 201 and provider_spy, front_shoot.text
    front_png = imaging.to_png(imaging.load(storage.get_bytes(front)))
    sent_front, _ = sent_image(front_png, settings.provider_product_max_side, "png")
    assert provider_spy[0].Apparel_png == sent_front
    assert provider_spy[0].reference_pngs == []


@pytest.mark.asyncio(loop_scope="session")
async def test_created_reference_reaches_the_locked_provider(client, provider_spy, monkeypatch):
    import copy
    import hashlib
    import json
    from app.core.config import settings
    from app.db.models import Output
    from app.db.session import sync_session
    from tests.test_reference_locked import _apparel
    h = await signup(client, f"runtime-lock-{uuid.uuid4().hex[:8]}@example.com")
    g = await _apparel(client, h, "shirt")
    from tests.conftest import admin_from_user
    admin_h = await admin_from_user(client, h)
    entry = copy.deepcopy(style_library._data()["entries"][0])
    entry["id"], entry["tags"] = f"new_reference_{uuid.uuid4().hex[:8]}", ["front", "studio"]
    photo = Apparel_photo(colour=(100, 150, 30))
    r = await client.post("/v1/admin/style-library", headers=admin_h,
                          data={"metadata": json.dumps(entry)}, files={"file": ("reference.jpg", photo, "image/jpeg")})
    assert r.status_code == 201, r.text
    response = await _locked_shoot(client, h, g, entry["id"])
    assert response.status_code == 201 and provider_spy, response.text
    assert provider_spy[0].base_png
    with sync_session() as db:
        out = db.get(Output, uuid.UUID(response.json()["outputs"][0]["id"]))
        meta = out.generation_meta
    assert meta["style_reference"] == entry["id"]
    assert meta["locked"]["master_sha256"] == hashlib.sha256(style_library.library_png(entry["id"])).hexdigest()
    retired = await client.delete(f"/v1/admin/style-library/{entry['id']}", headers=admin_h)
    assert retired.status_code == 200


BACK_VIEW_ENTRIES = {"garage", "car_windscreen", "bar_flash", "street_overhead"}


async def _garment(client, h, photos: int, category="shirt") -> dict:
    keys = [await upload(client, h, Apparel_photo(colour=(20 + 60 * i, 40, 120))) for i in range(photos)]
    r = await client.post("/v1/Apparels", headers=h, json={"name": "G", "category": category, "source_keys": keys})
    assert r.status_code == 201, r.text
    return (await client.get(f"/v1/Apparels/{r.json()['id']}", headers=h)).json()


async def _back_verdicts(client, h, garment_id) -> dict:
    r = await client.get(f"/v1/reference-compatibility?apparel_id={garment_id}", headers=h)
    assert r.status_code == 200, r.text
    verdicts = {v["style_id"]: v for v in r.json() if v["style_id"] in BACK_VIEW_ENTRIES}
    assert set(verdicts) == BACK_VIEW_ENTRIES
    return verdicts


def _make_unfinished(garment_id, **extra) -> None:
    """The state the stale worker left behind: two source_keys, no back marker."""
    from app.db.models import Apparel
    from app.db.session import sync_session

    with sync_session() as db:
        g = db.get(Apparel, uuid.UUID(garment_id))
        g.status = "ready"  # legacy quality-only analysis cannot satisfy the new product gate
        g.Apparel_json = {k: v for k, v in g.Apparel_json.items()
                          if k not in ("view", "back_source_key", "verification", "analysis")} | extra


@pytest.mark.parametrize("photos", [1, 2])
@pytest.mark.asyncio(loop_scope="session")
async def test_analysis_marks_the_back_only_when_there_is_one(client, photos):
    from app.db.models import Apparel
    from app.db.session import sync_session

    h = await signup(client, f"mark-{uuid.uuid4().hex[:8]}@example.com")
    g = await _garment(client, h, photos)
    assert g["status"] == "VERIFIED", g
    if photos == 1:
        assert "view" not in g["Apparel_json"] and "back_source_key" not in g["Apparel_json"]
        return
    with sync_session() as db:
        back_upload = db.get(Apparel, uuid.UUID(g["id"])).source_keys[1]
    assert g["Apparel_json"]["view"] == "back"
    assert "/garment-assets/" in g["Apparel_json"]["back_source_key"]
    assert g["Apparel_json"]["verification"]["back_key"] == g["Apparel_json"]["back_source_key"]
    expected = imaging.to_png(imaging.load(storage.get_bytes(back_upload)))
    assert storage.get_bytes(g["Apparel_json"]["back_source_key"]) == expected


@pytest.mark.parametrize("entry_id", sorted(BACK_VIEW_ENTRIES))
def test_decide_back_view_needs_the_marker(entry_id):
    entry = style_library.get_entry(entry_id)
    marked = {"view": "back", "back_source_key": "back-clean.png"}
    assert preflight.decide("shirt", marked, entry).compatible
    assert preflight.decide("shirt", marked, entry, 1).compatible  # raw uploads cleaned up after 30 days
    assert preflight.decide("shirt", {}, entry).reason == "back_view_unseen"
    pending = preflight.decide("shirt", {}, entry, 2)  # uploaded but not analysed: refused, with a true reason
    assert (pending.compatible, pending.reason) == (False, "back_view_pending")
    assert pending.message and "doesn't show" not in pending.message


@pytest.mark.asyncio(loop_scope="session")
async def test_two_image_garment_unlocks_every_back_view_entry(client):
    h = await signup(client, f"unlock-{uuid.uuid4().hex[:8]}@example.com")
    one, two = await _garment(client, h, 1), await _garment(client, h, 2)
    assert all(v["compatible"] for v in (await _back_verdicts(client, h, two["id"])).values())
    assert {v["reason"] for v in (await _back_verdicts(client, h, one["id"])).values()} == {"back_view_unseen"}


@pytest.mark.asyncio(loop_scope="session")
async def test_unfinished_back_is_reported_honestly_and_backfilled(client, provider_spy):  # noqa: F811
    from app.scripts import backfill_back_views

    h = await signup(client, f"stale-{uuid.uuid4().hex[:8]}@example.com")
    g = await _garment(client, h, 2)
    _make_unfinished(g["id"], confirmed={"must_keep": ["3 gold buttons"]})

    assert (await client.get(f"/v1/reference-compatibility?apparel_id={g['id']}", headers=h)).status_code == 409
    r = await _locked_shoot(client, h, g, "garage")
    assert r.status_code == 409 and "garment_not_verified" in r.text and not provider_spy

    assert backfill_back_views.run(dry_run=True)["repaired"] == 0
    assert (await client.get(f"/v1/reference-compatibility?apparel_id={g['id']}", headers=h)).status_code == 409
    done = backfill_back_views.run()
    assert done["repaired"] == done["found"] >= 1
    after = (await client.get(f"/v1/Apparels/{g['id']}", headers=h)).json()
    assert after["Apparel_json"]["confirmed"] == {"must_keep": ["3 gold buttons"]}
    assert after["Apparel_json"]["view"] == "back"
    # Repairing legacy metadata never manufactures product verification.
    assert (await client.get(f"/v1/reference-compatibility?apparel_id={g['id']}", headers=h)).status_code == 409
    assert backfill_back_views.run()["found"] == 0


@pytest.mark.asyncio(loop_scope="session")
async def test_backfill_leaves_a_garment_with_an_unreadable_back_alone(client):
    from app.db.models import Apparel
    from app.db.session import sync_session
    from app.scripts import backfill_back_views

    h = await signup(client, f"badback-{uuid.uuid4().hex[:8]}@example.com")
    g = await _garment(client, h, 2)
    _make_unfinished(g["id"])
    with sync_session() as db:
        key = db.get(Apparel, uuid.UUID(g["id"])).source_keys[1]
    storage.put_bytes(key, b"not an image")
    done = backfill_back_views.run()
    assert (done["rejected"], done["repaired"]) == (1, 0)
    after = (await client.get(f"/v1/Apparels/{g['id']}", headers=h)).json()
    assert after["status"] == "ready" and "view" not in after["Apparel_json"]
