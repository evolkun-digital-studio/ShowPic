"""Mock-provider security/workflow tests. No real classification accuracy claims."""
import uuid

import pytest
from sqlalchemy import update

from app.ai import garment_analysis as vision
from app.ai.providers.base import PermanentProviderError
from app.core import storage
from app.db.models import Apparel, LearningSettings
from app.db.session import sync_session
from app.workers import pipeline
from tests.conftest import Apparel_photo, signup, upload
from tests.vision_fixtures import details, observation

pytestmark = pytest.mark.asyncio(loop_scope="session")


async def create(client, h, keys=None):
    keys = keys or [await upload(client, h, Apparel_photo())]
    response = await client.post("/v1/Apparels", headers=h, json={
        "name": "shirt.jpg", "category": "shirt", "source_keys": keys})
    assert response.status_code == 201, response.text
    return (await client.get(f"/v1/Apparels/{response.json()['id']}", headers=h)).json()


async def cannot_proceed(client, h, g):
    before = (await client.get("/v1/credits", headers=h)).json()["balance"]
    response = await client.post(f"/v1/Apparels/{g['id']}/confirm", headers=h, json={"material": "cotton"})
    assert response.status_code == 409, response.text
    preset = (await client.get("/v1/presets", headers=h)).json()[0]
    for mode in ({}, {"reference_locked": True, "style_id": "garage"},
                 {"generation_mode": "MODEL_IDENTITY_REFERENCE", "model_identity_id": str(uuid.uuid4()), "style_id": "garage"}):
        response = await client.post("/v1/shoots", headers={**h, "Idempotency-Key": str(uuid.uuid4())},
            json={"Apparel_id": g["id"], "preset_id": preset["id"], "num_images": 1, **mode})
        assert response.status_code == 409, response.text
    assert (await client.get("/v1/credits", headers=h)).json()["balance"] == before
    for tool, params in (("dress_tryon", {"length": "floor", "occasion": "studio"}),
                         ("flatlay", {"surface": "linen", "arrangement": "laid_flat", "props": "none", "shadow": "soft"})):
        response = await client.post(f"/v1/tools/{tool}/jobs",
            headers={**h, "Idempotency-Key": str(uuid.uuid4())},
            json={"garment_id": g["id"], "params": params})
        assert response.status_code == 409, response.text
    assert (await client.get("/v1/credits", headers=h)).json()["balance"] == before


async def test_frying_pan_rejected_before_details_and_no_credits(client, monkeypatch):
    calls = []
    def pan(images, details=False):
        calls.append(details)
        return observation(object_detected="Frying pan", category="non_garment", subcategory=None, garment_count=0)
    monkeypatch.setattr(vision, "infer", pan)
    h = await signup(client, f"pan-{uuid.uuid4().hex}@example.com")
    g = await create(client, h)
    assert g["status"] == "REJECTED"
    assert g["Apparel_json"]["analysis"]["rejection_reason"] == "NON_GARMENT_OBJECT"
    assert calls == [False]  # no expensive detail call
    await cannot_proceed(client, h, g)
    assert (await client.post(f"/v1/Apparels/{g['id']}/reanalyse", headers=h)).status_code == 409


@pytest.mark.parametrize("kind", ["unknown", "multiple", "accessory", "footwear", "conflict", "timeout", "malformed"])
async def test_uncertain_unsupported_failed_scans_are_blocked(client, monkeypatch, kind):
    def inference(images, details=False):
        if kind == "timeout": raise TimeoutError("provider timed out")
        if kind == "malformed": return vision.Observation.model_validate({"object_detected": "shirt"})
        changes = {
            "unknown": dict(category="unknown", subcategory=None, evidence="uncertain"),
            "multiple": dict(garment_count=2),
            "accessory": dict(category="accessories", subcategory="bag"),
            "footwear": dict(category="footwear", subcategory="shoes"),
        }.get(kind, {})
        o = observation(**changes)
        if details:
            return vision.Verification(observation=observation(category="lower_body", subcategory="jeans"),
                                       details=globals()["details"]())
        return o
    monkeypatch.setattr(vision, "infer", inference)
    h = await signup(client, f"blocked-{uuid.uuid4().hex}@example.com")
    g = await create(client, h)
    assert g["status"] in ("REJECTED", "NEEDS_REVIEW", "FAILED")
    await cannot_proceed(client, h, g)


async def test_verified_hashes_user_policy_and_source_replacement(client):
    h = await signup(client, f"proof-{uuid.uuid4().hex}@example.com")
    g = await create(client, h)
    assert g["status"] == "VERIFIED"
    assert g["Apparel_json"]["analysis"]["confidence"] is None
    assert (await client.post(f"/v1/Apparels/{g['id']}/confirm", headers=h, json={})).status_code == 200
    proof = g["Apparel_json"]["verification"]
    assert proof["source_hashes"] and proof["model_version"] == "test-vision"
    storage.put_bytes(proof["source_keys"][0], Apparel_photo(colour=(200, 50, 60)), "image/jpeg")
    await cannot_proceed(client, h, g)
    with sync_session() as db:
        with pytest.raises(Exception):
            vision.require_verified(db.get(Apparel, uuid.UUID(g["id"])))


async def test_scanning_remains_enabled_when_learning_is_disabled(client):
    with sync_session() as db:
        db.execute(update(LearningSettings).where(LearningSettings.id == 1).values(enabled=False))
    h = await signup(client, f"off-{uuid.uuid4().hex}@example.com")
    g = await create(client, h)
    assert g["status"] == "VERIFIED"


async def test_legacy_ready_and_forged_verified_are_blocked(client):
    h = await signup(client, f"legacy-{uuid.uuid4().hex}@example.com")
    g = await create(client, h)
    for state in ("ready", "VERIFIED"):
        with sync_session() as db:
            row = db.get(Apparel, uuid.UUID(g["id"]))
            row.status, row.Apparel_json = state, {"analysis": {"status": "ACCEPTED", "can_proceed": True}}
        await cannot_proceed(client, h, g)


async def test_duplicate_task_delivery_does_not_repeat_inference(client, monkeypatch):
    h = await signup(client, f"duplicate-{uuid.uuid4().hex}@example.com")
    g = await create(client, h)
    monkeypatch.setattr(vision, "infer", lambda *a, **kw: pytest.fail("duplicate inference"))
    pipeline.analyse_Apparel(uuid.UUID(g["id"]))
    assert (await client.get(f"/v1/Apparels/{g['id']}", headers=h)).json()["status"] == "VERIFIED"


async def test_generation_worker_refuses_legacy_before_provider_call(client, monkeypatch):
    # Any stale photoshoot ID referencing an unverified garment is stopped in the common worker gate.
    from app.db.models import Output, Preset, Shoot
    h = await signup(client, f"worker-{uuid.uuid4().hex}@example.com")
    g = await create(client, h)
    with sync_session() as db:
        row = db.get(Apparel, uuid.UUID(g["id"]))
        row.status = "ready"
        preset = db.query(Preset).first()
        shoot = Shoot(workspace_id=row.workspace_id, Apparel_id=row.id, preset_id=preset.id,
                      idempotency_key=str(uuid.uuid4()), preset_snapshot={}, num_images=1)
        db.add(shoot); db.flush()
        output = Output(workspace_id=row.workspace_id, shoot_id=shoot.id, position=0)
        db.add(output); db.flush()
        sid, oid = shoot.id, output.id
    with pytest.raises(PermanentProviderError, match="garment_not_verified"):
        pipeline.generate_output(sid, oid)


async def test_sse_snapshot_is_authenticated_and_terminal(client):
    h = await signup(client, f"sse-{uuid.uuid4().hex}@example.com")
    g = await create(client, h)
    response = await client.get(f"/v1/Apparels/{g['id']}/events", headers=h)
    assert response.status_code == 200
    assert '"status":"VERIFIED"' in response.text
    assert response.headers["content-type"].startswith("text/event-stream")
    assert (await client.get(f"/v1/Apparels/{g['id']}/events")).status_code == 401


async def test_retention_keeps_verification_and_masters_but_removes_raw_uploads(client):
    from datetime import UTC, datetime, timedelta
    from app.workers import tasks
    h = await signup(client, f"retention-{uuid.uuid4().hex}@example.com")
    g = await create(client, h)
    with sync_session() as db:
        row = db.get(Apparel, uuid.UUID(g["id"]))
        row.created_at = datetime.now(UTC) - timedelta(days=31)
    tasks.cleanup_uploads()
    proof = g["Apparel_json"]["verification"]
    assert storage.head(proof["source_keys"][0]) is None
    assert storage.head(proof["clean_key"]) is not None
    with sync_session() as db:
        assert vision.require_verified(db.get(Apparel, uuid.UUID(g["id"]))) == proof
    assert (await client.post(f"/v1/Apparels/{g['id']}/confirm", headers=h, json={})).status_code == 200


@pytest.mark.parametrize("field,value", [("model_version", "stale-model"), ("policy_version", "stale-policy"),
    ("asset_version", "stale-asset"), ("user_id", str(uuid.uuid4())), ("back_key", "unverified-back.png")])
async def test_verification_binding_cannot_be_reused(client, field, value):
    h = await signup(client, f"bound-{uuid.uuid4().hex}@example.com")
    g = await create(client, h)
    with sync_session() as db:
        row = db.get(Apparel, uuid.UUID(g["id"]))
        data = dict(row.Apparel_json)
        data["verification"] = {**data["verification"], field: value}
        row.Apparel_json = data
    await cannot_proceed(client, h, g)


async def test_learning_disabled_does_not_collect_customer_labels(client):
    with sync_session() as db:
        db.execute(update(LearningSettings).where(LearningSettings.id == 1).values(enabled=False))
    h = await signup(client, f"no-collect-{uuid.uuid4().hex}@example.com")
    g = await create(client, h)
    response = await client.post(f"/v1/Apparels/{g['id']}/classification-correction", headers=h,
        json={"category": "non_garment", "problem": "incorrectly_accepted"})
    assert response.status_code == 409
    assert g["status"] == "VERIFIED"


async def test_a_superseded_worker_cannot_publish_a_result(client):
    from app.workers.garment_analysis import _write
    h = await signup(client, f"fence-{uuid.uuid4().hex}@example.com")
    g = await create(client, h)
    with sync_session() as db:
        row = db.get(Apparel, uuid.UUID(g["id"]))
        row.status = "CLASSIFYING"
        row.Apparel_json = {**row.Apparel_json, "analysis_run": "new-run"}
    with pytest.raises(RuntimeError, match="superseded"):
        _write(uuid.UUID(g["id"]), "old-run", "VERIFIED", g["Apparel_json"])
    assert (await client.get(f"/v1/Apparels/{g['id']}", headers=h)).json()["status"] == "CLASSIFYING"


async def test_can_proceed_is_only_published_with_the_final_verified_state(client, monkeypatch):
    from app.workers import garment_analysis as worker
    original = worker._write
    stages = []
    def write(gid, run, stage, data, **fields):
        stages.append((stage, data.get("analysis", {}).get("can_proceed", False)))
        return original(gid, run, stage, data, **fields)
    monkeypatch.setattr(worker, "_write", write)
    h = await signup(client, f"stages-{uuid.uuid4().hex}@example.com")
    assert (await create(client, h))["status"] == "VERIFIED"
    assert stages[-1] == ("VERIFIED", True)
    assert all(not can_proceed for stage, can_proceed in stages if stage != "VERIFIED")
