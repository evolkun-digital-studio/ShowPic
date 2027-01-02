"""Lifecycle integration against local services, explicit fake vision and no image-provider calls."""
import uuid
from unittest import mock

import pytest
from sqlalchemy import select

from app.core.config import settings
from app.db.models import Output
from app.db.session import sync_session
from app.intelligence.models import GenerationLearningEvent
from tests.conftest import signup
from tests.test_outbox_leases import _create
from tests.test_flow import ready_Apparel

pytestmark = pytest.mark.asyncio(loop_scope="session")


async def test_cancel_is_owned_idempotent_refunds_once_and_records_each_output(client, monkeypatch):
    monkeypatch.setattr(settings, "intelligence_enabled", True)
    owner = await signup(client, f"cancel-{uuid.uuid4().hex}@example.com")
    other = await signup(client, f"cancel-other-{uuid.uuid4().hex}@example.com")
    with mock.patch("app.modules.shoots.router._enqueue_shoot"):
        created = await _create(client, owner, n=2)
    assert created.status_code == 201, created.text
    shoot = created.json()
    path = f"/v1/shoots/{shoot['id']}/cancel"
    assert (await client.post(path, headers=other)).status_code == 404
    assert (await client.get("/v1/credits", headers=owner)).json()["balance"] == 18
    response = await client.post(path, headers=owner)
    assert response.status_code == 200, response.text
    assert response.json()["finalized"] is True
    assert (await client.get("/v1/credits", headers=owner)).json()["balance"] == 20
    assert (await client.post(path, headers=owner)).status_code == 200
    assert (await client.get("/v1/credits", headers=owner)).json()["balance"] == 20
    with sync_session() as db:
        events = db.scalars(select(GenerationLearningEvent).where(
            GenerationLearningEvent.shoot_id == uuid.UUID(shoot["id"]),
            GenerationLearningEvent.event_type == "generation_cancelled")).all()
        assert len(events) == 2
        assert all(event.training_eligible is False for event in events)
        outputs = db.scalars(select(Output).where(Output.shoot_id == uuid.UUID(shoot["id"]))).all()
        assert all(out.status == "failed" for out in outputs)
        event_ids = [event.id for event in events]
    from app.intelligence.events import process_event
    from app.intelligence.models import GenerationFailureEvent
    for event_id in event_ids:
        process_event(event_id)
    with sync_session() as db:
        assert all(db.get(GenerationFailureEvent, event_id) is None for event_id in event_ids)


async def test_generation_keep_and_download_are_connected_to_operational_events(client, monkeypatch):
    from app.ai import imaging
    from app.intelligence.models import GenerationFeatureSnapshot
    from app.workers import outbox
    monkeypatch.setattr(settings, "intelligence_enabled", True)
    monkeypatch.setattr(settings, "qa_retry_threshold", 0)
    # This test checks lifecycle wiring, not segmentation accuracy.
    monkeypatch.setattr(imaging, "output_Apparel_mask", lambda img, category: (imaging.Apparel_mask(img), "fixture"))
    owner = await signup(client, f"events-{uuid.uuid4().hex}@example.com")
    garment = await ready_Apparel(client, owner)
    preset = (await client.get("/v1/presets", headers=owner)).json()[0]
    created = await client.post("/v1/shoots", headers={**owner, "Idempotency-Key": uuid.uuid4().hex}, json={
        "Apparel_id": garment["id"], "preset_id": preset["id"], "num_images": 1, "style_id": "none"})
    assert created.status_code == 201, created.text
    shoot = (await client.get(f"/v1/shoots/{created.json()['id']}", headers=owner)).json()
    assert shoot["status"] == "done", shoot
    output = shoot["outputs"][0]
    path = f"/v1/shoots/{shoot['id']}/outputs/{output['id']}"
    assert (await client.post(path + "/keep", headers=owner)).status_code == 200
    assert (await client.get(path + "/download", headers=owner)).status_code == 200
    outbox.dispatch_ready(limit=100)
    with sync_session() as db:
        events = db.scalars(select(GenerationLearningEvent).where(
            GenerationLearningEvent.output_id == uuid.UUID(output["id"]))).all()
        assert {"generation_completed", "customer_saved", "download_requested"} <= {e.event_type for e in events}
        assert all(e.status == "processed" for e in events)
        assert all(not e.training_eligible for e in events)  # no customer ML consent
        assert all(db.get(GenerationFeatureSnapshot, e.id) is not None for e in events)
