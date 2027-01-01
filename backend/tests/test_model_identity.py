"""Shoot Option 2 end to end on drawn people and a drawing provider (tests/identity_fixtures.py): the workflow, the
rights, the money and what is sent. Whether a real face is reproduced can only be shown with real generations."""

import io
import uuid

import numpy as np
import pytest
from PIL import Image
from sqlalchemy import func, select, text

from app.ai import imaging, style_library
from app.core import storage
from app.core.config import settings
from app.core.errors import AppError
from app.db.models import ModelIdentity, ModelIdentityAsset, Output
from app.db.session import sync_session
from app.identity import engine, faces, prompt, protect, scene, sheet, store
from tests.conftest import admin_headers, signup, upload
from tests.identity_fixtures import (  # noqa: F401 (fixtures)
    ANNA, BELLA, drawing_provider, drawn_faces, model_sheet, portrait,
)
from tests.test_reference_locked import _apparel, _locked_shoot

API = "/v1/admin/model-identities"
FRONT = "red_studio"
HIDDEN = "wall_lean_yellow"  # turned away, head in the frame
pytestmark = pytest.mark.asyncio(loop_scope="session")


@pytest.fixture(autouse=True)
def _light(monkeypatch, drawn_faces):  # noqa: F811
    monkeypatch.setattr(imaging, "output_Apparel_mask", lambda img, category: (imaging.Apparel_mask(img), "cloth_seg"))
    monkeypatch.setattr(settings, "qa_retry_threshold", 0.0)


async def add_model(client, a, data=None, role="sheet", *, name="Alex", collection="male", authorize=True):
    r = await client.post(API, headers=a, json={"name": name, "collection": collection})
    assert r.status_code == 201, r.text
    m = r.json()
    if authorize:
        await client.patch(f"{API}/{m['id']}", headers=a, json={"authorization_status": "authorized"})
    if data:
        m = await send(client, a, m["id"], data, role)
    return m


async def send(client, a, mid, data, role="sheet", expect=202):
    r = await client.post(f"{API}/{mid}/uploads", headers=a, data={"role": role}, files={"file": ("a.png", data, "image/png")})
    assert r.status_code == expect, r.text
    return r.json()


async def approve(client, a, m, expect=200, **body):
    r = await client.post(f"{API}/{m['id']}/approve", headers=a,
                          json={"draft_version": m["draft_version"], "same_person_confirmed": True, **body})  # fmt: skip
    assert r.status_code == expect, r.text
    return r.json()


def crops(m):
    return {c["role"]: c for c in m["assets"] if c["asset_type"] == "crop"}


def as_regions(m, **changes):
    """The editor's save body for the current views; changes: role -> fields, or None to remove the view."""
    out = []
    for c in m["assets"]:
        if c["asset_type"] != "crop" or changes.get(c["role"], {}) is None:
            continue
        box = {k: c["box"][k] for k in "xywh"}
        out.append({"id": c["id"], "source_asset_id": c["source_asset_id"], "role": c["role"], "box": box,
                    "rotation": c["box"]["rotation"], "is_primary": c["is_primary"], "is_thumbnail": c["is_thumbnail"],
                    **changes.get(c["role"], {})})  # fmt: skip
    return {"draft_version": m["draft_version"], "regions": out}


async def shoot(client, h, g, mid, style=FRONT, **extra):
    presets = {p["slug"]: p for p in (await client.get("/v1/presets", headers=h)).json()}
    return await client.post(
        "/v1/shoots", headers={**h, "Idempotency-Key": extra.pop("key", uuid.uuid4().hex)},
        json={"Apparel_id": g["id"], "preset_id": next(iter(presets.values()))["id"], "num_images": 1, "style_id": style,
              "generation_mode": "MODEL_IDENTITY_REFERENCE", "model_identity_id": mid, **extra},
    )  # fmt: skip


async def balance(client, h):
    return (await client.get("/v1/credits", headers=h)).json()["balance"]


async def customer(client):
    return await signup(client, f"opt2-{uuid.uuid4().hex[:8]}@example.com")


def aim(provider, style=FRONT):
    """Where the drawing provider puts the new face: exactly over the photo's own, on the provider's canvas."""
    from app.locked import canvas

    entry = style_library.get_entry(style)
    head = scene.head_of(entry, style_library.library_png(entry))
    with Image.open(io.BytesIO(style_library.library_png(entry))) as im:
        p = canvas.place(im.size, settings.locked_canvas)
    left, top, right, _ = p.box
    k = (right - left) / im.size[0]
    x, y, w, h = head.face.box
    provider.face_box, provider.turn = (left + x * k, top + y * k, w * k, h * k), 0.0


# ---------------------------------------------------------------- one sheet = one person
async def test_a_sheet_becomes_one_draft_with_all_views(client):
    a = await admin_headers(client)
    m = await add_model(client, a, model_sheet())
    c = crops(m)
    assert set(sheet.UPPER) | set(sheet.LOWER) <= set(c), sorted(c)
    assert m["state"] == "needs_review" and m["asset_version"] == 0
    main = [r for r, x in c.items() if x["is_primary"]]
    assert main == ["face_closeup"] and c["face_closeup"]["is_thumbnail"] and c["face_closeup"]["portrait_problems"] == []
    assert c["back"]["quality"].get("faces", 0) == 0 and "no_face" not in c["back"]["flags"]
    with sync_session() as db:
        rows = store.assets(db, uuid.UUID(m["id"]), m["draft_version"])
        original = next(r for r in rows if r.asset_type == "original")
        assert {r.source_asset_id for r in rows if r.asset_type == "crop"} == {original.id}
        assert db.scalar(select(func.count()).select_from(ModelIdentity).where(ModelIdentity.id == m["id"])) == 1
    # the same file again is the same upload
    again = await send(client, a, m["id"], model_sheet())
    assert again["draft_version"] == m["draft_version"] and len(again["assets"]) == len(m["assets"])


@pytest.mark.parametrize("kw", [{"captions": False}, {"shift": [-0.012, 0.01, -0.006, 0.012, -0.004]},
                                {"size": (3060, 1728)}])  # fmt: skip
async def test_uneven_spacing_missing_captions_and_other_sizes(kw):
    found = {r.role for r in sheet.propose(sheet.open_original(model_sheet(**kw)))}
    assert set(sheet.UPPER) <= found, (kw, found)


async def test_a_caption_right_above_the_head_stays_out():
    image = sheet.open_original(model_sheet(caption_y=0.0425))
    for r in sheet.propose(image):
        if r.role in ("front", "three_quarter", "back"):
            top = np.asarray(sheet.crop(image, r.box))[:12].astype(int)
            assert not (np.abs(top - 60).max(axis=2) < 25).any(), r.role


async def test_a_missing_view_is_not_invented():
    regions = sheet.propose(sheet.open_original(model_sheet(skip=(3,))))
    boxes = [r.box for r in regions if r.role in sheet.UPPER]
    assert len(boxes) == len({tuple(b) for b in boxes}) <= 6


async def test_unrecognised_layout_can_be_cut_by_hand(client):
    a = await admin_headers(client)
    noise = io.BytesIO()
    Image.new("RGB", (1200, 900), (230, 230, 230)).save(noise, "PNG")
    m = await add_model(client, a, noise.getvalue())
    assert m["state"] in ("needs_review", "failed") and crops(m) == {}
    m2 = await add_model(client, a, model_sheet())
    src = next(x for x in m2["assets"] if x["asset_type"] == "original")
    box = crops(m2)["face_closeup"]["box"]
    region = {"source_asset_id": src["id"], "role": "face_closeup", "box": {k: box[k] for k in "xywh"},
              "is_primary": True, "is_thumbnail": True}  # fmt: skip
    r = await client.put(f"{API}/{m2['id']}/regions", headers=a,
                         json={"draft_version": m2["draft_version"], "regions": [region]})  # fmt: skip
    assert r.status_code == 200, r.text
    assert set(crops(r.json())) == {"face_closeup"} and r.json()["problems"] == []
    assert (await approve(client, a, r.json()))["shown_to_customers"] is True


async def test_editing_relabels_rotates_and_never_takes_a_detail_as_identity(client):
    a = await admin_headers(client)
    m = await add_model(client, a, model_sheet())
    body = as_regions(m, left_profile={"role": "right_profile"}, right_profile={"role": "left_profile"},
                      hands_fingers={"rotation": 90})  # fmt: skip
    r = await client.put(f"{API}/{m['id']}/regions", headers=a, json=body)
    assert r.status_code == 200, r.text
    assert crops(r.json())["hands_fingers"]["box"]["rotation"] == 90
    detail = sheet.LOWER[0]
    body = as_regions(r.json(), face_closeup={"is_primary": False}, **{detail: {"is_primary": True}})
    m = (await client.put(f"{API}/{m['id']}/regions", headers=a, json=body)).json()
    assert "portrait_wrong_view" in m["problems"]
    await approve(client, a, m, expect=409)
    stale = {**as_regions(m), "draft_version": m["draft_version"] + 1}
    assert (await client.put(f"{API}/{m['id']}/regions", headers=a, json=stale)).status_code == 409


async def test_another_person_on_the_sheet_has_to_be_resolved(client):
    a = await admin_headers(client)
    m = await add_model(client, a, portrait(ANNA), "face_closeup")
    m = await send(client, a, m["id"], portrait(BELLA), "three_quarter")
    assert "different_person" in crops(m)["three_quarter"]["flags"] and "possible_other_person" in m["problems"]
    await approve(client, a, m, expect=409)
    saved = (await client.put(f"{API}/{m['id']}/regions", headers=a, json=as_regions(m))).json()
    assert "possible_other_person" in saved["problems"]  # saving alone does not clear it
    kept = (await client.put(f"{API}/{m['id']}/regions", headers=a, json=as_regions(m, three_quarter={"reviewed": True}))).json()
    assert "possible_other_person" not in kept["problems"]
    gone = (await client.put(f"{API}/{m['id']}/regions", headers=a, json=as_regions(m, three_quarter=None))).json()
    assert gone["problems"] == [] and set(crops(gone)) == {"face_closeup"}


async def test_low_resolution_and_group_photos_cannot_be_the_portrait(client):
    a = await admin_headers(client)
    small = await add_model(client, a, portrait(width=90), "front")
    assert "no_portrait" in small["problems"]
    two = await add_model(client, a, portrait(people=2, width=700), "front")
    assert "no_portrait" in two["problems"]
    assert "several_faces" in crops(two)["front"]["portrait_problems"]


async def test_bad_files_are_refused(client):
    a = await admin_headers(client)
    m = await add_model(client, a)
    r = await client.post(f"{API}/{m['id']}/uploads", headers=a, data={"role": "sheet"},
                          files={"file": ("a.png", b"not an image", "image/png")})  # fmt: skip
    assert r.status_code in (400, 422)
    await send(client, a, m["id"], portrait(size=(300, 300), width=100), expect=422)
    await send(client, a, m["id"], portrait(), role="somewhere", expect=422)


async def test_processing_twice_and_a_dead_worker(client):
    a = await admin_headers(client)
    m = await add_model(client, a, model_sheet())
    mid, n = uuid.UUID(m["id"]), len(m["assets"])
    assert store.process(mid, m["draft_version"]) == "skipped"
    with sync_session() as db:
        db.execute(text("DELETE FROM model_identity_assets WHERE model_id=:m AND asset_type='crop'"), {"m": mid})
        db.execute(text("UPDATE model_identities SET draft_status='processing', "
                        "processing_started_at=now() - interval '1 hour' WHERE id=:m"), {"m": mid})  # fmt: skip
    assert store.requeue_stuck() == 1
    now = (await client.get(f"{API}/{mid}", headers=a)).json()
    assert now["draft_status"] == "needs_review" and len(now["assets"]) == n


# ---------------------------------------------------------------- rights and what customers see
async def test_only_approved_active_authorised_models_reach_customers(client):
    a, h = await admin_headers(client), await customer(client)
    m = await add_model(client, a, portrait(), "face_closeup", authorize=False)
    mid = m["id"]

    async def seen():
        return mid in [x["id"] for x in (await client.get("/v1/model-identities?collection=male", headers=h)).json()]

    assert m["problems"] == ["not_authorized"] and not await seen()
    await approve(client, a, m, expect=409)
    m = (await client.patch(f"{API}/{mid}", headers=a, json={"authorization_status": "authorized"})).json()
    r = await client.post(f"{API}/{mid}/approve", headers=a, json={"draft_version": m["draft_version"]})
    assert r.status_code == 422  # one person: the reviewer has to say so
    assert (await approve(client, a, m, activate=False))["state"] == "inactive" and not await seen()
    await client.patch(f"{API}/{mid}", headers=a, json={"is_active": True})
    assert await seen()
    mine = next(x for x in (await client.get("/v1/model-identities", headers=h)).json() if x["id"] == mid)
    assert set(mine) == {"id", "name", "collection", "thumbnail_url"}
    r = await client.get(mine["thumbnail_url"], headers=h)
    assert r.status_code == 200 and r.headers["cache-control"] == "private, no-store"
    assert mid not in [x["id"] for x in (await client.get("/v1/model-identities?collection=female", headers=h)).json()]
    for change in ({"is_active": False}, {"authorization_status": "revoked"}):
        await client.patch(f"{API}/{mid}", headers=a, json=change)
        assert not await seen()
        assert (await client.get(f"/v1/model-identities/{mid}/thumbnail", headers=h)).status_code == 404
        await client.patch(f"{API}/{mid}", headers=a, json={"is_active": True, "authorization_status": "authorized"})
    await client.patch(f"{API}/{mid}", headers=a, json={"archived": True})
    assert not await seen()


async def test_customers_reach_no_admin_endpoint_and_no_private_file(client):
    a, h = await admin_headers(client), await customer(client)
    m = await add_model(client, a, model_sheet())
    mid, asset = m["id"], m["assets"][0]
    for method, path in (("GET", ""), ("POST", ""), ("GET", f"/{mid}"), ("PATCH", f"/{mid}"), ("PUT", "/order"),
                         ("POST", f"/{mid}/uploads"), ("PUT", f"/{mid}/regions"), ("POST", f"/{mid}/approve"),
                         ("POST", f"/{mid}/draft"), ("DELETE", f"/{mid}/draft"), ("POST", f"/{mid}/reprocess"),
                         ("DELETE", f"/{mid}/photos"), ("GET", f"/{mid}/assets/{asset['id']}/image")):  # fmt: skip
        r = await client.request(method, f"{API}{path}", headers=h, json={})
        assert r.status_code in (401, 403), (method, path, r.status_code)
        assert (await client.request(method, f"{API}{path}", json={})).status_code in (401, 403)
    assert (await client.get(asset["image_url"], headers=a)).status_code == 200
    with sync_session() as db:
        key = db.get(ModelIdentityAsset, uuid.UUID(asset["id"])).storage_key
    assert storage.presign_get(key) is None  # no browser link can be made for these files at all


async def test_photos_can_be_replaced_while_the_approved_version_stays_in_use(client):
    a, h = await admin_headers(client), await customer(client)
    m = await approve(client, a, await add_model(client, a, model_sheet()))
    mid, v1 = m["id"], m["asset_version"]
    with sync_session() as db:
        first = [x.sha256 for x in store.heads(db, uuid.UUID(mid), v1)]
    m = await send(client, a, mid, portrait(width=460), "face_closeup")
    assert m["asset_version"] == v1 and m["draft_version"] > v1 and m["shown_to_customers"]
    assert (await client.get(f"/v1/model-identities/{mid}/thumbnail", headers=h)).status_code == 200
    m = (await client.put(f"{API}/{mid}/regions", headers=a,
                          json=as_regions(m, face_closeup={"is_primary": True, "is_thumbnail": True}))).json()  # fmt: skip
    m = await approve(client, a, m)
    assert m["asset_version"] > v1 and m["draft_version"] is None
    with sync_session() as db:
        assert [x.sha256 for x in store.heads(db, uuid.UUID(mid), v1)] == first  # kept for the shoots that used it
        assert store.heads(db, uuid.UUID(mid), m["asset_version"])[0].sha256 != first[0]
    d = (await client.post(f"{API}/{mid}/draft", headers=a)).json()
    assert d["draft_version"] and (await client.delete(f"{API}/{mid}/draft", headers=a)).json()["draft_version"] is None
    assert (await client.get(f"/v1/model-identities/{mid}/thumbnail", headers=h)).status_code == 200


async def test_withdrawn_photos_are_deleted_for_good(client):
    a = await admin_headers(client)
    m = await approve(client, a, await add_model(client, a, portrait(), "face_closeup"))
    with sync_session() as db:
        keys = [x.storage_key for x in store.assets(db, uuid.UUID(m["id"]), m["asset_version"])]
    assert (await client.delete(f"{API}/{m['id']}/photos", headers=a)).status_code == 409
    await client.patch(f"{API}/{m['id']}", headers=a, json={"archived": True, "authorization_status": "revoked"})
    r = await client.delete(f"{API}/{m['id']}/photos", headers=a)
    assert r.status_code == 200 and r.json()["assets"] == []
    for key in keys:
        with pytest.raises(Exception):  # noqa: B017
            storage.get_bytes(key)


async def test_order_is_the_customers_order(client):
    a, h = await admin_headers(client), await customer(client)
    ids = [(await approve(client, a, await add_model(client, a, portrait(), "front", name=n)))["id"] for n in "AB"]
    assert (await client.put(f"{API}/order", headers=a, json={"ids": ids[::-1]})).status_code == 200
    listed = [x["id"] for x in (await client.get("/v1/model-identities", headers=h)).json() if x["id"] in ids]
    assert listed == ids[::-1]


# ---------------------------------------------------------------- generating
async def test_shoot_uses_the_selected_model_and_nothing_else(client, drawing_provider):  # noqa: F811
    a, h = await admin_headers(client), await customer(client)
    sheet_png = model_sheet()
    m = await approve(client, a, await add_model(client, a, sheet_png))
    g = await _apparel(client, h, "tshirt")
    aim(drawing_provider)
    before = await balance(client, h)
    r = await shoot(client, h, g, m["id"], look={"gender": "man", "hair": "buzz"})
    assert r.status_code == 201, r.text
    s = (await client.get(f"/v1/shoots/{r.json()['id']}", headers=h)).json()
    assert s["generation_mode"] == "MODEL_IDENTITY_REFERENCE" and s["selected_model"] == {"id": m["id"], "name": "Alex"}
    assert s["reference_image_id"] == FRONT and s["params"]["reference_locked"] is False
    assert await balance(client, h) == before - s["credits_held"]

    req = drawing_provider.calls[0]
    with sync_session() as db:
        heads = {x.sha256 for x in store.heads(db, uuid.UUID(m["id"]), m["asset_version"])}
        everything = {x.sha256 for x in store.assets(db, uuid.UUID(m["id"]), m["asset_version"]) if x.asset_type != "head"}
        out = db.get(Output, uuid.UUID(s["outputs"][0]["id"]))
        meta, report = out.generation_meta, out.qa_details["quality_report"]
    sent = [engine.sha256(b) for b in req.reference_pngs]
    assert sent and set(sent) <= heads and not set(sent) & everything
    assert "FRNT" not in req.prompt and "ignore the rules" not in req.prompt and "Alex" not in req.prompt
    assert "buzz" not in req.prompt and req.partial_images == 0
    # the reference person's own face never leaves the building
    master = np.asarray(imaging.load(style_library.library_png(FRONT)))
    face = scene.head_of(style_library.get_entry(FRONT), style_library.library_png(FRONT)).face
    x, y, w, hh = face.box
    x0, y0, fw, fh = (round(v) for v in drawing_provider.face_box)
    sent_face = np.asarray(imaging.load(req.base_png))[y0 : y0 + fh, x0 : x0 + fw]
    assert sent_face.std() < 0.95 * master[y : y + hh, x : x + w].std()

    assert meta["identity"]["model_version"] == m["asset_version"] and meta["identity"]["reference_face_removed"]
    checks = {c["name"]: c for c in report["checks"]}
    for name in ("library_photo_bound", "garment_bound", "model_bound", "framing_preserved"):
        assert checks[name]["verdict"] == "PASS", checks[name]
    assert checks["identity_match"]["verdict"] == "UNKNOWN" and checks["identity_match"]["metric"] == 0.8
    assert s["identity_validation_status"] == "unverified"  # similar is not verified until a threshold was reviewed
    with sync_session() as db:
        n = db.scalar(text("SELECT count(*) FROM v_generation_record_v1 WHERE shoot_id = :s"), {"s": s["id"]})
    assert n == 0


async def test_a_reviewed_threshold_makes_it_verified(client, drawing_provider, monkeypatch):  # noqa: F811
    monkeypatch.setattr(settings, "identity_match_threshold", 0.6)
    a, h = await admin_headers(client), await customer(client)
    m = await approve(client, a, await add_model(client, a, portrait(), "front"))
    aim(drawing_provider)
    s = (await shoot(client, h, await _apparel(client, h, "tshirt"), m["id"])).json()
    s = (await client.get(f"/v1/shoots/{s['id']}", headers=h)).json()
    assert s["identity_validation_status"] == "verified"


async def test_the_wrong_person_is_tried_once_more_then_refunded(client, drawing_provider):  # noqa: F811
    a, h = await admin_headers(client), await customer(client)
    m = await approve(client, a, await add_model(client, a, portrait(), "front"))
    g = await _apparel(client, h, "tshirt")
    aim(drawing_provider)
    drawing_provider.draws = ["other", "model"]
    before = await balance(client, h)
    s = (await client.get(f"/v1/shoots/{(await shoot(client, h, g, m['id'])).json()['id']}", headers=h)).json()
    assert len(drawing_provider.calls) == 2 and s["outputs"][0]["status"] == "needs_review"
    assert await balance(client, h) == before - s["credits_held"]

    drawing_provider.calls.clear()
    drawing_provider.draws = ["other"]
    before = await balance(client, h)
    s = (await client.get(f"/v1/shoots/{(await shoot(client, h, g, m['id'])).json()['id']}", headers=h)).json()
    assert len(drawing_provider.calls) == 2 and s["outputs"][0]["status"] == "failed"
    with sync_session() as db:
        failed = db.get(Output, uuid.UUID(s["outputs"][0]["id"]))
        assert "did not match the selected model" in failed.qa_details["error"] and failed.image_key is None
    assert s["status"] == "failed" and "did not match the selected model" in s["error"]
    assert await balance(client, h) == before


async def test_a_hidden_face_stays_hidden_and_is_not_called_verified(client, drawing_provider):  # noqa: F811
    a, h = await admin_headers(client), await customer(client)
    m = await approve(client, a, await add_model(client, a, model_sheet()))
    entry = style_library.get_entry(HIDDEN)
    collection = "male" if entry.get("subject_gender") == "man" else "female"
    await client.patch(f"{API}/{m['id']}", headers=a, json={"collection": collection})
    r = await shoot(client, h, await _apparel(client, h, "tshirt"), m["id"], HIDDEN)
    assert r.status_code == 201, r.text
    s = (await client.get(f"/v1/shoots/{r.json()['id']}", headers=h)).json()
    assert s["identity_validation_status"] == "not_applicable", s["outputs"]
    req = drawing_provider.calls[0]
    assert "THE FACE STAYS HIDDEN" in req.prompt and len(req.reference_pngs) == 1
    with sync_session() as db:
        meta = db.get(Output, uuid.UUID(s["outputs"][0]["id"])).generation_meta["identity"]
    assert meta["model_views"] == ["back"]


async def test_refusals_come_before_any_charge(client, drawing_provider):  # noqa: F811
    a, h = await admin_headers(client), await customer(client)
    m = await approve(client, a, await add_model(client, a, portrait(), "front"))
    g = await _apparel(client, h, "tshirt")
    before = await balance(client, h)

    async def refused(expect, mid=m["id"], **kw):
        r = await shoot(client, h, g, mid, **kw)
        assert r.status_code == 422 and r.json()["error"]["code"] == expect, r.text

    woman = next(e["id"] for e in style_library.load_library() if e.get("subject_gender") == "woman")
    await refused("incompatible_reference", style=woman)
    await refused("validation_error", style="nope")
    await refused("reference_required", style=None)
    await refused("model_unavailable", mid=str(uuid.uuid4()))
    await refused("mode_conflict", reference_locked=True)
    await refused("mode_conflict", generation_mode="REFERENCE_LOCKED")
    presets = (await client.get("/v1/presets", headers=h)).json()
    r = await client.post("/v1/shoots", headers={**h, "Idempotency-Key": uuid.uuid4().hex},
                          json={"Apparel_id": g["id"], "preset_id": presets[0]["id"], "num_images": 1, "style_id": FRONT,
                                "generation_mode": "MODEL_IDENTITY_REFERENCE"})  # fmt: skip
    assert r.status_code == 422 and r.json()["error"]["code"] == "model_required"
    await client.patch(f"{API}/{m['id']}", headers=a, json={"is_active": False})
    await refused("model_unavailable")
    assert await balance(client, h) == before and drawing_provider.calls == []


async def test_double_click_redo_and_withdrawal(client, drawing_provider):  # noqa: F811
    a, h = await admin_headers(client), await customer(client)
    m = await approve(client, a, await add_model(client, a, portrait(), "front"))
    g = await _apparel(client, h, "tshirt")
    aim(drawing_provider)
    one, two = [(await shoot(client, h, g, m["id"], key="same-key")).json() for _ in range(2)]
    assert one["id"] == two["id"] and len(drawing_provider.calls) == 1
    # new photos afterwards: a redo still uses the version the shoot was made with
    d = await send(client, a, m["id"], portrait(width=460), "front")
    d = (await client.put(f"{API}/{m['id']}/regions", headers=a,
                          json=as_regions(d, front={"is_primary": True, "is_thumbnail": True}))).json()  # fmt: skip
    await approve(client, a, d)
    path = f"/v1/shoots/{one['id']}/outputs/{one['outputs'][0]['id']}/redo"
    assert (await client.post(path, headers=h, json={"reason": "colour"})).status_code == 200
    assert drawing_provider.calls[1].reference_pngs[0] == drawing_provider.calls[0].reference_pngs[0]
    await client.patch(f"{API}/{m['id']}", headers=a, json={"archived": True, "authorization_status": "revoked"})
    assert (await client.post(path, headers=h, json={"reason": "colour"})).status_code == 409
    s = (await client.get(f"/v1/shoots/{one['id']}", headers=h)).json()  # history stays
    assert s["selected_model"]["name"] == "Alex" and s["outputs"][0]["image_url"]


async def test_two_shoots_of_one_model_send_the_same_identity(client, drawing_provider):  # noqa: F811
    a, h = await admin_headers(client), await customer(client)
    m = await approve(client, a, await add_model(client, a, model_sheet()))
    aim(drawing_provider)
    for category in ("tshirt", "shirt"):
        assert (await shoot(client, h, await _apparel(client, h, category), m["id"])).status_code == 201
    first, second = (engine.sha256(c.reference_pngs[0]) for c in drawing_provider.calls)
    assert first == second


async def test_references_are_listed_with_verdict_and_filters(client):
    a, h, other = await admin_headers(client), await customer(client), await customer(client)
    m = await approve(client, a, await add_model(client, a, portrait(), "front"))
    g = await _apparel(client, h, "tshirt")
    url = f"/v1/model-identities/{m['id']}/references?apparel_id={g['id']}"
    rows = {r["style_id"]: r for r in (await client.get(url, headers=h)).json()}
    assert len(rows) == len(style_library.load_library()) and rows[FRONT]["compatible"]
    allowed = {"full_body", "half_body", "sitting", "standing", "side_profile", "outdoor", "studio", "streetwear", "lifestyle"}
    assert all(set(r["filters"]) <= allowed and len({"full_body", "half_body"} & set(r["filters"])) == 1 for r in rows.values())
    women = [r for i, r in rows.items() if style_library.get_entry(i).get("subject_gender") == "woman"]
    assert women and not any(r["compatible"] for r in women)
    assert (await client.get(url, headers=other)).status_code == 404  # somebody else's garment


# ---------------------------------------------------------------- Option 1 is untouched
async def test_option_1_request_and_record_are_what_they_were(client, drawing_provider):  # noqa: F811
    h = await customer(client)
    g = await _apparel(client, h, "tshirt")
    old = (await _locked_shoot(client, h, g, FRONT)).json()
    named = (await _locked_shoot(client, h, g, FRONT, reference_locked=False, generation_mode="REFERENCE_LOCKED")).json()
    assert "generation_mode" not in old["params"] and "model_identity_id" not in old["params"]
    assert old["generation_mode"] == named["generation_mode"] == "REFERENCE_LOCKED"
    a, b = drawing_provider.calls
    assert a.prompt == b.prompt and a.base_png == b.base_png and a.reference_pngs == b.reference_pngs == []
    with sync_session() as db:
        assert db.execute(text("SELECT generation_mode, selected_model_id FROM shoots WHERE id=:i"),
                          {"i": old["id"]}).one() == (None, None)  # fmt: skip


# ---------------------------------------------------------------- parts
def _head(**quality):
    return lambda angle, sha="x": engine.ModelImage(angle, quality, sha, b"")


async def test_the_closest_useful_angle_is_picked():
    front, three, left = _head(yaw=0.0)("front"), _head(yaw=-0.12)("three_quarter"), _head(yaw=-0.22)("left_profile")
    back = _head()("back")

    def at(yaw):
        pts = np.array([[0, 0], [10, 0], [5 + yaw * 10, 5], [2, 9], [8, 9]], np.float32)
        face = faces.Face((0, 0, 10, 12), pts, np.zeros(15, np.float32), 0.9)
        object.__setattr__(face, "points", pts)
        return face

    everything = [front, three, left, back]
    turned = at(-0.2)
    want = min((three, left), key=lambda m: abs(m.quality["yaw"] - turned.yaw))
    assert scene.pick(everything, scene.Head("visible", True, turned)) == [front, want]
    assert scene.pick(everything, scene.Head("visible", True, at(0.0))) == [front]
    assert scene.pick(everything, scene.Head("visible", True, at(0.25))) == [front]  # never a mirrored or opposite side
    assert scene.pick(everything, scene.Head("hidden", True)) == [back]
    assert scene.pick([front, three], scene.Head("hidden", True)) == [front]
    assert scene.pick(everything, scene.Head("hidden", False)) == [front]


async def test_a_printed_face_is_not_taken_for_the_person():
    entry = style_library.get_entry("street_walk")
    master = style_library.library_png(entry)
    with Image.open(io.BytesIO(master)) as im:
        assert scene.head_of(entry, master).face.box[1] < 0.3 * im.height


async def test_background_comes_back_but_never_the_old_face(monkeypatch):
    rng = np.random.default_rng(3)
    master = np.repeat(np.repeat(rng.integers(90, 170, (80, 60, 1)), 10, 0), 10, 1).repeat(3, 2).astype(np.uint8)
    old = faces.Face((250, 120, 90, 110), np.zeros((5, 2), np.float32), np.zeros(15, np.float32), 0.9)
    master[120:230, 250:340] = (10, 200, 10)  # the reference person's face
    made = np.clip(master.astype(int) + 4, 0, 255).astype(np.uint8)
    made[120:230, 250:340] = (200, 10, 10)  # the model's
    mask = np.zeros((800, 600), bool)
    mask[300:600, 200:400] = True
    monkeypatch.setattr(protect, "_garment", lambda img, category: mask)
    monkeypatch.setattr(protect.refine, "skin_likelihood", lambda rgb: np.zeros(rgb.shape[:2], np.float32))
    buf = io.BytesIO()
    Image.fromarray(master).save(buf, "PNG")
    out, rep = protect.restore_background(master, made, master_sha=uuid.uuid4().hex, master_png=buf.getvalue(),
                                          category="top", master_face=old, image_face=old, head_known=True)  # fmt: skip
    assert rep["applied"], rep
    assert np.array_equal(out[120:230, 250:340], made[120:230, 250:340])
    assert np.array_equal(out[350:550, 250:350], made[350:550, 250:350])
    assert np.abs(out[700:780, 50:550].astype(int) - master[700:780, 50:550]).mean() < 1


async def test_prompt_says_what_decides_what():
    entry = style_library.get_entry(FRONT)
    text_ = prompt.build(entry, "upper", views=["front", "three_quarter"], hidden=False, remove_upper_layers=False)
    for part in ("Images 3 and 4", "Do not blend", "FROM IMAGE 1", "Never turn the head"):
        assert part in text_
    with pytest.raises(AppError):
        store_missing()


def store_missing():
    with sync_session() as db:
        store.get(db, uuid.uuid4())
