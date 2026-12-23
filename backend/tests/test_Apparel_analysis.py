"""Garment analysis always ends (ready or rejected), so the upload screen never waits forever.

Merged from feat/ui: the same guarantees, now through the unified lifecycle in app/workers/garment_analysis.py
(issue code "analysis_failed" + sanitised analysis_error). See also tests/test_garment_analysis.py.
"""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import update

from app.ai.providers.base import PermanentProviderError
from app.core.config import settings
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
    assert g["input_quality"]["issues"] == ["analysis_failed"]
    assert g["input_quality"]["analysis_error"] == "provider_rejected"
    assert "API key" not in str(g)  # provider messages never reach the client


async def test_unexpected_error_also_rejects(client, monkeypatch):
    h = await signup(client, f"analysis-{uuid.uuid4().hex[:6]}@example.com")
    monkeypatch.setattr(pipeline, "analyse_Apparel", lambda _id: 1 / 0)
    gid = await _create(client, h)
    g = (await client.get(f"/v1/Apparels/{gid}", headers=h)).json()
    assert g["status"] == "rejected"
    assert g["input_quality"]["issues"] == ["analysis_failed"]
    assert g["input_quality"]["analysis_error"] == "internal_error"


async def test_sweep_ends_analysis_stuck_after_timeout(client, monkeypatch):
    h = await signup(client, f"analysis-{uuid.uuid4().hex[:6]}@example.com")
    monkeypatch.setattr(pipeline, "analyse_Apparel", lambda _id: None)  # task "lost": stays analysing
    fresh = await _create(client, h)
    old = await _create(client, h)

    def age(gid):
        with sync_session() as db:
            db.execute(
                update(Apparel)
                .where(Apparel.id == uuid.UUID(gid))
                .values(
                    created_at=datetime.now(UTC) - timedelta(minutes=30),
                    analysis_heartbeat_at=datetime.now(UTC) - timedelta(minutes=30),
                )
            )

    # stale work is first re-dispatched (a lost job may just need delivering again) ...
    for _ in range(settings.garment_analysis_max_dispatches - 1):
        age(old)
        tasks.sweep()
        assert (await client.get(f"/v1/Apparels/{old}", headers=h)).json()["status"] == "analysing"
    # ... and ends in a retryable rejection once the dispatch budget is spent
    age(old)
    tasks.sweep()
    g = (await client.get(f"/v1/Apparels/{old}", headers=h)).json()
    assert g["status"] == "rejected" and g["input_quality"]["analysis_error"] == "timed_out"
    assert (await client.get(f"/v1/Apparels/{fresh}", headers=h)).json()["status"] == "analysing"
