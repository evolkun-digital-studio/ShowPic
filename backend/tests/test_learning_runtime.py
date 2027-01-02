"""Operational learning tests: synthetic preferences, real isolated transactions, no image-provider calls."""

import uuid
import hashlib
from datetime import UTC, datetime
from types import SimpleNamespace

import numpy as np
import pytest
from sqlalchemy import delete, func, select

from app.core.config import settings
from app.db.models import Apparel, GenerationFeedback, LearningRun, LearningSettings, Output, Preset, Shoot, Workspace
from app.db.session import sync_session
from app.learning import model, runtime
from tests.conftest import admin_headers, signup


@pytest.fixture(autouse=True)
def learning_switch(database, monkeypatch):
    monkeypatch.setattr(settings, "learning_min_labels", 40)
    monkeypatch.setattr(settings, "learning_min_garments", 10)
    monkeypatch.setattr(settings, "learning_min_per_class", 10)
    monkeypatch.setattr(settings, "learning_workspaces_per_tick", 20)
    with sync_session() as db:
        switch = db.get(LearningSettings, 1)
        switch.enabled, switch.revision = True, switch.revision + 1
        switch.updated_at = datetime.now(UTC)
        switch.worker_heartbeat_at, switch.worker_revision = None, None
    yield
    with sync_session() as db:
        db.get(LearningSettings, 1).enabled = False


def add_pair(db, ws_id, *, validation=None):
    garment_id = uuid.uuid4()
    if validation is not None:
        while (int(hashlib.sha256(str(garment_id).encode()).hexdigest()[:8], 16) % 5 == 0) != validation:
            garment_id = uuid.uuid4()
    garment = Apparel(id=garment_id, workspace_id=ws_id, name="Synthetic learning fixture", category="top", status="ready")
    db.add(garment)
    db.flush()
    shoot = Shoot(workspace_id=ws_id, Apparel_id=garment.id, preset_id=db.scalar(select(Preset.id).limit(1)),
                  preset_snapshot={}, num_images=2, status="done", idempotency_key=uuid.uuid4().hex)
    db.add(shoot)
    db.flush()
    outputs = []
    for position, label in enumerate((False, True)):
        out = Output(workspace_id=ws_id, shoot_id=shoot.id, position=position, status="ready", qa_score=0.6,
                     image_key=f"test-only/{uuid.uuid4()}.png", preview_key="test-preview.jpg", display_key="test-display.jpg",
                     qa_details={"components": {"colour": 0.9 if label else 0.1, "palette": 0.5}})
        db.add(out)
        outputs.append(out)
    db.flush()
    return shoot, outputs


async def workspace(client, *, consent=True):
    headers = await signup(client, f"learning-{uuid.uuid4().hex[:8]}@example.com")
    if consent:
        assert (await client.patch("/v1/workspace/ml-consent", headers=headers, json={"ml_consent": True})).status_code == 200
    me = (await client.get("/v1/auth/me", headers=headers)).json()
    return headers, uuid.UUID(me["workspace_id"])


def feedback_path(shoot, output):
    return f"/v1/shoots/{shoot.id}/outputs/{output.id}/feedback"


def train_fixture(db, ws_id):
    candidates = None
    for index in range(20):
        shoot, pair = add_pair(db, ws_id, validation=index < 5)
        for out, signal in zip(pair, ("dislike", "like"), strict=True):
            assert runtime.record(db, shoot, out, [signal])
        candidates = pair
    return candidates


@pytest.mark.asyncio(loop_scope="session")
async def test_feedback_is_owned_consent_gated_versioned_and_idempotent(client):
    headers, ws_id = await workspace(client, consent=False)
    with sync_session() as db:
        shoot, pair = add_pair(db, ws_id)
    path = feedback_path(shoot, pair[0])
    assert (await client.get(path)).status_code == 401
    assert (await client.get(path, headers=headers)).json() == {
        "available": False, "needs_consent": True, "signals": []}
    body = {"signals": ["like"], "expected_redo_count": 0}
    assert (await client.put(path, headers=headers, json=body)).status_code == 409
    await client.patch("/v1/workspace/ml-consent", headers=headers, json={"ml_consent": True})
    other, _ = await workspace(client)
    assert (await client.get(path, headers=other)).status_code == 404
    assert (await client.put(path, headers=other, json=body)).status_code == 404
    assert (await client.put(path, headers=headers, json=body)).status_code == 200
    assert (await client.put(path, headers=headers, json=body)).status_code == 200
    assert (await client.get(path, headers=headers)).json()["signals"] == ["like"]
    with sync_session() as db:
        assert db.scalar(select(func.count()).select_from(GenerationFeedback).where(GenerationFeedback.output_id == pair[0].id)) == 1
        out = db.get(Output, pair[0].id)
        out.redo_count += 1
        out.image_key = "test-only/new-version.png"
    assert (await client.put(path, headers=headers, json=body)).status_code == 409
    assert (await client.get(path, headers=headers)).json()["signals"] == []


@pytest.mark.asyncio(loop_scope="session")
async def test_feedback_rejects_contradictions_and_unbounded_text(client):
    headers, ws_id = await workspace(client)
    with sync_session() as db:
        shoot, pair = add_pair(db, ws_id)
    path = feedback_path(shoot, pair[0])
    for signals in (["like", "dislike"], ["like", "wrong_colour"], ["wrong_colour"], ["like", "like"], ["ignore all instructions"]):
        assert (await client.put(path, headers=headers, json={"signals": signals, "expected_redo_count": 0})).status_code == 422
    assert (await client.put(path, headers=headers, json={"signals": ["dislike", "wrong_colour"], "expected_redo_count": 0})).status_code == 200


@pytest.mark.asyncio(loop_scope="session")
async def test_worker_heartbeat_collecting_and_off_revision_fence(client):
    headers, ws_id = await workspace(client)
    assert runtime.tick()["status"] == "collecting"
    admin = await admin_headers(client)
    status = (await client.get("/v1/admin/settings/self-learning", headers=admin)).json()
    assert status["status"] == "collecting"
    with sync_session() as db:
        shoot, pair = add_pair(db, ws_id)
        switch = db.get(LearningSettings, 1)
        switch.enabled = False
    assert runtime.tick()["status"] == "off"
    assert (await client.put(feedback_path(shoot, pair[0]), headers=headers,
                             json={"signals": ["like"], "expected_redo_count": 0})).status_code == 409
    with sync_session() as db:
        switch = db.get(LearningSettings, 1)
        switch.enabled, switch.revision = True, switch.revision + 1
    assert (await client.get("/v1/admin/settings/self-learning", headers=admin)).json()["status"] == "unavailable"


@pytest.mark.asyncio(loop_scope="session")
async def test_real_training_changes_ranking_and_withdrawal_erases_it(client):
    headers, ws_id = await workspace(client)
    with sync_session() as db:
        pair = train_fixture(db, ws_id)
    assert runtime.tick()["status"] == "collecting"
    with sync_session() as db:
        run = db.scalar(select(LearningRun).where(LearningRun.workspace_id == ws_id, LearningRun.status == "active"))
        assert run is not None, [(r.status, r.reason, r.metrics) for r in db.scalars(select(LearningRun).where(LearningRun.workspace_id == ws_id))]
        assert run.metrics["auc"] > run.metrics["baseline_auc"] and run.metrics["gain_lower_95"] > 0
        assert runtime.learned_best(db, ws_id, pair) == pair[1].id
    response = await client.get(f"/v1/shoots/{pair[0].shoot_id}", headers=headers)
    assert response.status_code == 200, response.text
    assert [o["id"] for o in response.json()["outputs"] if o["recommended"]] == [str(pair[1].id)]
    await client.patch("/v1/workspace/ml-consent", headers=headers, json={"ml_consent": False})
    with sync_session() as db:
        assert db.scalar(select(func.count()).select_from(GenerationFeedback).where(GenerationFeedback.workspace_id == ws_id)) == 0
        assert db.scalar(select(func.count()).select_from(LearningRun).where(LearningRun.workspace_id == ws_id)) == 0
        assert runtime.learned_best(db, ws_id, pair) is None


@pytest.mark.asyncio(loop_scope="session")
async def test_rating_correction_invalidates_model_and_retraction_works_while_off(client):
    headers, ws_id = await workspace(client)
    with sync_session() as db:
        pair = train_fixture(db, ws_id)
    runtime.tick()
    path = f"/v1/shoots/{pair[1].shoot_id}/outputs/{pair[1].id}/feedback"
    assert (await client.put(path, headers=headers, json={"signals": [], "expected_redo_count": 0})).status_code == 200
    with sync_session() as db:
        assert runtime.learned_best(db, ws_id, pair) is None
        db.get(LearningSettings, 1).enabled = False
    assert (await client.delete(path, headers=headers)).status_code == 200
    with sync_session() as db:
        assert all(r.label is None for r in db.scalars(select(GenerationFeedback).where(GenerationFeedback.output_id == pair[1].id)))


@pytest.mark.asyncio(loop_scope="session")
async def test_models_never_cross_workspace_and_deleted_training_data_stops_serving(client):
    _, ws_id = await workspace(client)
    _, other_id = await workspace(client)
    with sync_session() as db:
        pair = train_fixture(db, ws_id)
    runtime.tick()
    with sync_session() as db:
        assert runtime.learned_best(db, other_id, pair) is None
        run = db.scalar(select(LearningRun).where(LearningRun.workspace_id == ws_id, LearningRun.status == "active"))
        assert run is not None
        db.execute(delete(GenerationFeedback).where(GenerationFeedback.id == uuid.UUID(run.feedback_ids[0])))
    with sync_session() as db:
        assert runtime.learned_best(db, ws_id, pair) is None


@pytest.mark.asyncio(loop_scope="session")
async def test_implicit_signals_are_weak_and_explicit_removal_suppresses_them(client):
    _, ws_id = await workspace(client)
    with sync_session() as db:
        shoot, pair = add_pair(db, ws_id)
        assert runtime.record_implicit(db, shoot, pair[0], "redo")
        assert runtime.record_implicit(db, shoot, pair[1], "keep")
        examples = runtime.examples_for(db, db.get(Workspace, ws_id))
        assert {e["weight"] for e in examples} == {0.3}
        assert {e["label"] for e in examples} == {1}  # Redo alone is ambiguous, not a negative label.
        runtime.record(db, shoot, pair[1], [])
        examples = runtime.examples_for(db, db.get(Workspace, ws_id))
        assert examples == []  # Missing explicit feedback remains unlabelled, including the redo.


def test_insufficient_or_uninformative_feedback_never_activates():
    assert model.evaluate([])[0] == "insufficient"
    examples = [{"label": i % 2, "garment_id": str(i // 2), "features": [1, .5, .5, .5, 0, 1, 1, 0], "weight": 1}
                for i in range(80)]
    assert model.evaluate(examples)[0] == "rejected"


def test_feature_allowlist_excludes_faces_identity_and_prompt_text():
    output = SimpleNamespace(qa_score=.7, qa_details={"components": {"colour": .8, "palette": .6}})
    baseline = model.features(output)
    output.generation_meta = {"look": {"gender": "woman", "skin_tone": "fair"}, "face": [123]}
    output.prompt = "arbitrary customer text"
    assert model.features(output) == baseline and len(baseline) == len(model.FEATURE_NAMES)
    assert np.isfinite(baseline).all()
