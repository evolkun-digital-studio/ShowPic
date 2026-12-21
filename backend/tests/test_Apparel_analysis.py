"""Garment analysis always ends (ready or rejected), so the upload screen never waits forever."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import update

from app.ai.providers.base import PermanentProviderError
from app.db.models import Apparel
from app.db.session import sync_session
from app.workers import pipeline, tasks
from tests.conftest import Apparel_photo, signup, upload

pytestmark = pytest.mark.asyncio(loop_scope="session")


async def _create(client, h) -> str:
    key = await upload(client, h, Apparel_photo())
    r = await client.post("/v1/Apparels", headers=h, json={"name": "check", "category": "shirt", "source_keys": [key]})
    assert r.status_code in (200, 201), r.text
    return r.json()["id"]


async def test_failed_analysis_rejects_instead_of_hanging(client, monkeypatch):
    h = await signup(client, f"analysis-{uuid.uuid4().hex[:6]}@example.com")

    def expired_key(_id):
        raise PermanentProviderError("401: Your API key has expired.")

    monkeypatch.setattr(pipeline, "analyse_Apparel", expired_key)
    gid = await _create(client, h)
    g = (await client.get(f"/v1/Apparels/{gid}", headers=h)).json()
    assert g["status"] == "rejected"
    assert g["input_quality"]["issues"] == ["analysis_unavailable"]


async def test_unexpected_error_also_rejects(client, monkeypatch):
    h = await signup(client, f"analysis-{uuid.uuid4().hex[:6]}@example.com")
    monkeypatch.setattr(pipeline, "analyse_Apparel", lambda _id: 1 / 0)
    gid = await _create(client, h)
    g = (await client.get(f"/v1/Apparels/{gid}", headers=h)).json()
    assert g["status"] == "rejected"
    assert g["input_quality"]["issues"] == ["analysis_unavailable"]


async def test_sweep_ends_analysis_stuck_after_timeout(client, monkeypatch):
    h = await signup(client, f"analysis-{uuid.uuid4().hex[:6]}@example.com")
    monkeypatch.setattr(pipeline, "analyse_Apparel", lambda _id: None)  # task "lost": stays analysing
    fresh = await _create(client, h)
    old = await _create(client, h)
    with sync_session() as db:
        db.execute(
            update(Apparel)
            .where(Apparel.id == uuid.UUID(old))
            .values(created_at=datetime.now(UTC) - timedelta(minutes=30))
        )
    tasks.sweep()
    assert (await client.get(f"/v1/Apparels/{old}", headers=h)).json()["status"] == "rejected"
    assert (await client.get(f"/v1/Apparels/{fresh}", headers=h)).json()["status"] == "analysing"
