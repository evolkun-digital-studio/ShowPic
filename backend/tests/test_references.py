"""Customer reference photos were replaced by the built-in style library (see test_style_library.py).
Old clients get a clear 400; shoots made in the old reference mode still list with their photos."""

import io
import uuid

import pytest
from PIL import Image

from app.db.models import Shoot
from app.db.session import sync_session
from tests.conftest import signup, upload
from tests.test_flow import ready_Apparel

pytestmark = pytest.mark.asyncio(loop_scope="session")


def ref_photo(colour) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (600, 800), colour).save(buf, "JPEG", quality=90)
    return buf.getvalue()


async def setup_shoot(client, prefix: str):
    h = await signup(client, f"{prefix}-{uuid.uuid4().hex[:6]}@example.com")
    g = await ready_Apparel(client, h)
    presets = (await client.get("/v1/presets", headers=h)).json()
    studio = next(p for p in presets if p["slug"] == "studio-white")
    return h, {"Apparel_id": g["id"], "preset_id": studio["id"], "num_images": 1}


async def test_reference_mode_removed(client):
    h, base = await setup_shoot(client, "refgone")
    key = await upload(client, h, ref_photo((30, 30, 30)))
    bodies = [
        {**base, "prompt_mode": "reference"},
        {**base, "references": [{"key": key, "role": "outfit"}]},
        {**base, "prompt_mode": "reference", "references": [{"key": key, "role": "pose"}]},
        {**base, "reference_note": "same vibe but in daylight"},
    ]
    for i, body in enumerate(bodies):
        r = await client.post("/v1/shoots", headers={**h, "Idempotency-Key": f"refgone-{i:06d}"}, json=body)
        assert r.status_code == 400 and r.json()["error"]["code"] == "reference_mode_removed", r.text

    # through the tools API too, including the removed per-tool reference keys
    for tool, params in (
        ("change_pose", {"pose_reference_key": key}),
        ("model_changer", {"model_reference_key": key}),
        ("change_scene", {"scene_reference_key": key}),
    ):
        r = await client.post(
            f"/v1/tools/{tool}/jobs",
            headers={**h, "Idempotency-Key": f"refgone-{tool}"},
            json={"source_keys": [key], "params": params},
        )
        assert r.status_code == 400 and r.json()["error"]["code"] == "reference_mode_removed", r.text

    assert (await client.get("/v1/credits", headers=h)).json()["balance"] == 20  # nothing held


async def test_empty_legacy_fields_are_ignored(client):
    """Old clients that always sent empty reference fields keep working."""
    h, base = await setup_shoot(client, "refempty")
    body = {**base, "references": [], "reference_note": "", "model_ref_mode": "inspiration"}
    r = await client.post("/v1/shoots", headers={**h, "Idempotency-Key": "refempty-0001"}, json=body)
    assert r.status_code == 201, r.text
    assert r.json()["references"] == []


async def test_old_reference_shoots_still_list(client):
    h, base = await setup_shoot(client, "refold")
    key = await upload(client, h, ref_photo((90, 160, 220)))
    r = await client.post("/v1/shoots", headers={**h, "Idempotency-Key": "refold-00001"}, json=base)
    assert r.status_code == 201, r.text
    sid = r.json()["id"]
    # what a shoot made before the change looks like in the database
    with sync_session() as db:
        s = db.get(Shoot, uuid.UUID(sid))
        s.prompt_mode = "reference"
        s.model_ref_mode = "same_person"
        s.references = [{"key": key, "role": "pose", "clean_key": None}]

    one = (await client.get(f"/v1/shoots/{sid}", headers=h)).json()
    assert one["prompt_mode"] == "reference" and one["model_ref_mode"] == "same_person"
    assert [(x["key"], x["role"]) for x in one["references"]] == [(key, "pose")]
    assert one["references"][0]["url"]

    listed = next(s for s in (await client.get("/v1/shoots", headers=h)).json() if s["id"] == sid)
    assert listed["references"] == one["references"]
