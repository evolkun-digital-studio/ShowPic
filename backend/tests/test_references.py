"""Reference mode (prompt_mode="reference"): generate from model look, outfit styling and pose & scene photos."""

import io
import uuid

import pytest
from PIL import Image
from sqlalchemy import select

from app.ai import prompts
from app.ai.providers.mock import MockProvider
from app.core import storage
from app.db.models import Output, Shoot
from app.db.session import sync_session
from tests.conftest import signup, upload
from tests.test_flow import ready_Apparel

pytestmark = pytest.mark.asyncio(loop_scope="session")


def ref_photo(colour) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (600, 800), colour).save(buf, "JPEG", quality=90)
    return buf.getvalue()


@pytest.fixture
def provider_spy(monkeypatch):
    """Records every request the mock provider receives (image order + prompt)."""
    calls = []
    original = MockProvider.generate

    def spy(self, req):
        calls.append(req)
        return original(self, req)

    monkeypatch.setattr(MockProvider, "generate", spy)
    return calls


async def setup_shoot(client, prefix: str):
    h = await signup(client, f"{prefix}-{uuid.uuid4().hex[:6]}@example.com")
    g = await ready_Apparel(client, h)
    presets = (await client.get("/v1/presets", headers=h)).json()
    studio = next(p for p in presets if p["slug"] == "studio-white")
    return h, {"Apparel_id": g["id"], "preset_id": studio["id"], "num_images": 1}


def shoot_row(shoot_id: str):
    with sync_session() as db:
        s = db.get(Shoot, uuid.UUID(shoot_id))
        out = db.scalars(select(Output).where(Output.shoot_id == s.id)).first()
        row = dict(
            references=s.references,
            model_ref_mode=s.model_ref_mode,
            look=s.look,
            custom_prompt=s.custom_prompt,
            scene=s.preset_snapshot["prompt_template"].strip(),
        )
        return row, out


def has_pose_variation(prompt: str) -> bool:
    return any(v in prompt for v in prompts.POSE_VARIATIONS)


async def test_reference_mode_order_prompt_and_redo(client, provider_spy):
    h, base = await setup_shoot(client, "refs")
    model_key = await upload(client, h, ref_photo((200, 150, 120)))
    outfit_key = await upload(client, h, ref_photo((30, 30, 30)))
    pose_key = await upload(client, h, ref_photo((90, 160, 220)))
    # sent out of order on purpose: the provider must still get product -> model -> outfit -> pose
    refs = [
        {"key": pose_key, "role": "pose"},
        {"key": outfit_key, "role": "outfit"},
        {"key": model_key, "role": "model"},
    ]
    r = await client.post(
        "/v1/shoots",
        headers={**h, "Idempotency-Key": "refs-ok-000001"},
        json={**base, "prompt_mode": "reference", "references": refs},
    )
    assert r.status_code == 201, r.text
    s = r.json()
    assert s["prompt_mode"] == "reference" and s["model_ref_mode"] == "inspiration"
    assert {(x["key"], x["role"]) for x in s["references"]} == {(x["key"], x["role"]) for x in refs}

    shoot, out = shoot_row(s["id"])
    clean = {x["role"]: x["clean_key"] for x in shoot["references"]}
    assert all(clean[role] == key.rsplit(".", 1)[0] + "-clean.png" for role, key in
               (("model", model_key), ("outfit", outfit_key), ("pose", pose_key)))  # fmt: skip
    expected = [storage.get_bytes(clean[role]) for role in ("model", "outfit", "pose")]
    assert len(provider_spy) >= 1
    assert all(req.reference_pngs == expected for req in provider_spy)
    assert Image.open(io.BytesIO(expected[0])).format == "PNG"  # re-encoded, metadata stripped

    p = out.prompt
    assert p.startswith("INPUT IMAGES")
    assert "Image 1 is the PRODUCT" in p and "Image 2 is a MODEL REFERENCE" in p
    assert "Image 3 is an OUTFIT REFERENCE" in p and "Image 4 is a POSE REFERENCE" in p
    assert "do NOT copy their face" in p and "Never copy any Apparel from it" in p
    assert "Apparel (most important)" in p and "PHOTO REALISM" in p
    assert out.generation_meta["prompt_mode"] == "reference"
    assert out.generation_meta["references"] == [
        {"key": model_key, "role": "model"},
        {"key": outfit_key, "role": "outfit"},
        {"key": pose_key, "role": "pose"},
    ]

    # Redo keeps the mode and reuses the same, already cleaned references in the same order
    provider_spy.clear()
    r = await client.post(f"/v1/shoots/{s['id']}/outputs/{out.id}/redo", headers=h, json={"reason": "pose"})
    assert r.status_code == 200, r.text
    assert provider_spy and all(req.reference_pngs == expected for req in provider_spy)
    assert all(req.prompt.startswith("INPUT IMAGES") for req in provider_spy)
    shoot_after, _ = shoot_row(s["id"])
    assert shoot_after["references"] == shoot["references"]


async def test_reference_mode_outfit_and_note(client):
    h, base = await setup_shoot(client, "refnote")
    key = await upload(client, h, ref_photo((30, 30, 30)))
    note = "same vibe but in daylight"
    r = await client.post(
        "/v1/shoots",
        headers={**h, "Idempotency-Key": "refnote-00001"},
        json={
            **base,
            "prompt_mode": "reference",
            "references": [{"key": key, "role": "outfit"}],
            "reference_note": note,
            "look": {"style": "y2k", "region": "east_asian"},  # ignored in reference mode
        },
    )
    assert r.status_code == 201, r.text
    assert r.json()["look"] == {}
    shoot, out = shoot_row(r.json()["id"])
    assert shoot["look"] == {} and shoot["custom_prompt"] == note
    p = out.prompt
    assert "INPUT IMAGES" in p and "OUTFIT REFERENCE" in p and f"Brand note: {note}" in p
    assert f"SCENE: {shoot['scene']}" in p  # no pose reference: the preset still sets the scene
    assert "Apparel (most important)" in p and "PHOTO REALISM" in p
    assert has_pose_variation(p)
    assert prompts.STYLES["y2k"] not in p and "East Asian" not in p


async def test_reference_mode_pose_replaces_scene_and_pose_variations(client):
    h, base = await setup_shoot(client, "refpose")
    key = await upload(client, h, ref_photo((90, 160, 220)))
    r = await client.post(
        "/v1/shoots",
        headers={**h, "Idempotency-Key": "refpose-00001"},
        json={**base, "prompt_mode": "reference", "references": [{"key": key, "role": "pose"}]},
    )
    assert r.status_code == 201, r.text
    shoot, out = shoot_row(r.json()["id"])
    assert "Recreate the scene, pose" in out.prompt
    assert f"SCENE: {shoot['scene']}" not in out.prompt
    assert not has_pose_variation(out.prompt)


async def test_mode_rules(client):
    h, base = await setup_shoot(client, "refmode")
    key = await upload(client, h, ref_photo((30, 30, 30)))

    r = await client.post(
        "/v1/shoots", headers={**h, "Idempotency-Key": "refmode-none01"}, json={**base, "prompt_mode": "reference"}
    )
    assert r.status_code == 400 and r.json()["error"]["code"] == "references_required", r.text
    assert r.json()["error"]["message"] == "Add at least one reference image"

    for mode, extra in (("realistic", {}), ("custom", {"custom_prompt": "A rooftop at dusk, relaxed"})):
        r = await client.post(
            "/v1/shoots",
            headers={**h, "Idempotency-Key": f"refmode-{mode}"},
            json={**base, "prompt_mode": mode, **extra, "references": [{"key": key, "role": "outfit"}]},
        )
        assert r.status_code == 400 and r.json()["error"]["code"] == "references_only_in_reference_mode", r.text

    assert (await client.get("/v1/credits", headers=h)).json()["balance"] == 20  # nothing held


async def test_same_person_needs_consent(client):
    h, base = await setup_shoot(client, "consent")
    key = await upload(client, h, ref_photo((180, 130, 100)))
    body = {
        **base,
        "prompt_mode": "reference",
        "references": [{"key": key, "role": "model"}],
        "model_ref_mode": "same_person",
    }
    r = await client.post("/v1/shoots", headers={**h, "Idempotency-Key": "consent-no-0001"}, json=body)
    assert r.status_code == 422 and r.json()["error"]["code"] == "consent_required", r.text

    r = await client.post(
        "/v1/shoots", headers={**h, "Idempotency-Key": "consent-yes-001"}, json={**body, "consent_confirmed": True}
    )
    assert r.status_code == 201, r.text
    assert r.json()["model_ref_mode"] == "same_person"
    _, out = shoot_row(r.json()["id"])
    assert "keep their face" in out.prompt and "do NOT copy their face" not in out.prompt


async def test_reference_validation(client):
    h, base = await setup_shoot(client, "refval")
    base = {**base, "prompt_mode": "reference"}
    keys = [await upload(client, h, ref_photo((40 * i, 80, 120))) for i in range(4)]

    too_many = [{"key": k, "role": "outfit"} for k in keys]
    r = await client.post(
        "/v1/shoots", headers={**h, "Idempotency-Key": "refval-4-00001"}, json={**base, "references": too_many}
    )
    assert r.status_code == 422 and r.json()["error"]["code"] == "too_many_references", r.text

    other = await signup(client, f"refother-{uuid.uuid4().hex[:6]}@example.com")
    foreign = await upload(client, other, ref_photo((10, 200, 10)))
    r = await client.post(
        "/v1/shoots",
        headers={**h, "Idempotency-Key": "refval-ws-0001"},
        json={**base, "references": [{"key": foreign, "role": "pose"}]},
    )
    assert r.status_code in (400, 403) and r.json()["error"]["code"] == "forbidden_key", r.text

    bm = await client.post("/v1/brand-models", headers=h, json={"name": "House model"})
    assert bm.status_code == 201, bm.text
    r = await client.post(
        "/v1/shoots",
        headers={**h, "Idempotency-Key": "refval-bm-0001"},
        json={**base, "brand_model_id": bm.json()["id"], "references": [{"key": keys[0], "role": "model"}]},
    )
    assert r.status_code == 422 and r.json()["error"]["code"] == "brand_model_and_model_refs", r.text
    assert "brand model OR model references" in r.json()["error"]["message"]

    # nothing above held credits
    assert (await client.get("/v1/credits", headers=h)).json()["balance"] == 20


def test_reference_prompt_labels_brand_model_and_flatlay():
    studio = {"kind": "studio", "prompt_template": "Studio."}
    labels = [prompts.PRODUCT, prompts.BRAND_MODEL, prompts.BRAND_MODEL, prompts.REF_LABELS["outfit"]]
    p = prompts.build_prompt(studio, {}, {"attributes": {}}, mode="reference", image_labels=labels)
    assert "Image 1 is the PRODUCT Apparel. Images 2-3 are BRAND MODEL photos. Image 4 is an OUTFIT REFERENCE." in p
    assert "reference photos" in p and "MODEL REFERENCE:" not in p  # brand model line, no model reference rule
    assert "PRIORITY" in p and "brand note" in p

    p = prompts.build_prompt(studio, {}, None, mode="reference", image_labels=[prompts.PRODUCT, "POSE REFERENCE"])
    assert prompts.MODEL_DEFAULT in p and "Style the rest of the outfit to suit the Apparel and the references" in p

    flat = {"kind": "flatlay", "prompt_template": "Flat lay."}
    p = prompts.build_prompt(flat, {}, None, mode="reference", image_labels=[prompts.PRODUCT, "OUTFIT REFERENCE"])
    assert "MODEL" not in p.replace("MODEL REFERENCE", "") and "PHOTO REALISM" not in p

    # realistic mode no longer has any reference handling, even if labels are passed
    p = prompts.build_prompt(studio, {}, None, image_labels=[prompts.PRODUCT], look={"style": "y2k"})
    assert "INPUT IMAGES" not in p and prompts.STYLES["y2k"] in p
