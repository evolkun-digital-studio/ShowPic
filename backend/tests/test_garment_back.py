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
    assert g["status"] == "ready", g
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
    front_png, _ = imaging.reencode(storage.get_bytes(front))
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
    me = (await client.get("/v1/auth/me", headers=h)).json()
    monkeypatch.setattr(settings, "site_admin_user_ids", me["user_id"])
    entry = copy.deepcopy(style_library._data()["entries"][0])
    entry["id"], entry["tags"] = f"new_reference_{uuid.uuid4().hex[:8]}", ["front", "studio"]
    photo = Apparel_photo(colour=(100, 150, 30))
    r = await client.post("/v1/admin/style-library", headers=h,
                          data={"metadata": json.dumps(entry)}, files={"file": ("reference.jpg", photo, "image/jpeg")})
    assert r.status_code == 201, r.text
    monkeypatch.setattr(settings, "site_admin_user_ids", "")
    response = await _locked_shoot(client, h, g, entry["id"])
    assert response.status_code == 201 and provider_spy, response.text
    assert provider_spy[0].base_png
    with sync_session() as db:
        out = db.get(Output, uuid.UUID(response.json()["outputs"][0]["id"]))
        meta = out.generation_meta
    assert meta["style_reference"] == entry["id"]
    assert meta["locked"]["master_sha256"] == hashlib.sha256(style_library.library_png(entry["id"])).hexdigest()
    monkeypatch.setattr(settings, "site_admin_user_ids", me["user_id"])
    retired = await client.delete(f"/v1/admin/style-library/{entry['id']}", headers=h)
    assert retired.status_code == 200
