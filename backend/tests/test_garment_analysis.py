"""Garment analysis always reaches a terminal state, and stale analysis is recovered without touching live work."""

import threading
import uuid
from datetime import UTC, datetime, timedelta
from unittest import mock

import pytest
from sqlalchemy import text, update

from app.ai.providers.base import PermanentProviderError, ProviderError
from app.core.config import settings
from app.db.models import Apparel
from app.db.session import sync_engine, sync_session
from app.workers import garment_analysis, pipeline
from tests.conftest import Apparel_photo, signup, upload

pytestmark = pytest.mark.asyncio(loop_scope="session")


async def create(client, h, *, run=True) -> str:
    key = await upload(client, h, Apparel_photo())
    body = {"name": "Jacket", "category": "jacket", "source_keys": [key]}
    if run:
        r = await client.post("/v1/Apparels", headers=h, json=body)
    else:  # committed + outbox row, but never delivered (lost message / dead worker)
        with mock.patch("app.workers.outbox.nudge"):
            r = await client.post("/v1/Apparels", headers=h, json=body)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def row(gid) -> Apparel:
    with sync_session() as db:
        return db.get(Apparel, uuid.UUID(gid))


def make_stale(gid, minutes=60, heartbeat=True):
    with sync_session() as db:
        db.execute(
            update(Apparel)
            .where(Apparel.id == uuid.UUID(gid))
            .values(
                analysis_heartbeat_at=(datetime.now(UTC) - timedelta(minutes=minutes)) if heartbeat else None,
                created_at=datetime.now(UTC) - timedelta(minutes=minutes),
            )
        )


async def test_successful_analysis_is_ready_with_lifecycle_recorded(client):
    h = await signup(client, f"ga-ok-{uuid.uuid4().hex[:6]}@example.com")
    gid = await create(client, h)
    g = row(gid)
    assert g.status == "ready" and g.analysis_attempts == 1 and g.analysis_heartbeat_at is not None


async def test_temporary_errors_exhaust_retries_then_fail_retryably_without_leaking_details(client):
    from celery.exceptions import Retry

    from app.workers.tasks import MAX_RETRIES, analyse_Apparel

    h = await signup(client, f"ga-tmp-{uuid.uuid4().hex[:6]}@example.com")
    gid = await create(client, h, run=False)
    with mock.patch.object(pipeline, "analyse_Apparel", side_effect=ProviderError("upstream said: sk-secret 500")):
        # a temporary error with retries left schedules a retry and stays analysing
        with pytest.raises(Retry):
            analyse_Apparel.apply(kwargs={"garment_id": gid}, retries=0).get()
        assert row(gid).status == "analysing"
        # the last retry fails terminally
        assert analyse_Apparel.apply(kwargs={"garment_id": gid}, retries=MAX_RETRIES).get() == "failed"
    body = (await client.get(f"/v1/Apparels/{gid}", headers=h)).json()
    assert body["status"] == "rejected"
    assert body["input_quality"]["issues"] == ["analysis_failed"]
    assert body["input_quality"]["analysis_error"] == "provider_unavailable"
    assert "secret" not in str(body)

    # retry is supported and succeeds once the provider is back
    r = await client.post(f"/v1/Apparels/{gid}/reanalyse", headers=h)
    assert r.status_code == 200
    assert row(gid).status == "ready"


@pytest.mark.parametrize(
    "exc, code",
    [(PermanentProviderError("moderation 401"), "provider_rejected"), (RuntimeError("boom at /internal/path"), "internal_error")],
)
async def test_permanent_or_unexpected_error_is_terminal_immediately(client, exc, code):
    h = await signup(client, f"ga-perm-{uuid.uuid4().hex[:6]}@example.com")
    with mock.patch.object(pipeline, "analyse_Apparel", side_effect=exc) as m:
        gid = await create(client, h)
    assert m.call_count == 1
    g = row(gid)
    assert g.status == "rejected" and g.input_quality["analysis_error"] == code
    assert "internal" not in str(g.input_quality).replace("internal_error", "")


async def test_duplicate_delivery_after_completion_is_a_noop(client):
    from app.workers.tasks import analyse_Apparel

    h = await signup(client, f"ga-dup-{uuid.uuid4().hex[:6]}@example.com")
    gid = await create(client, h)
    before = row(gid)
    with mock.patch.object(pipeline, "analyse_Apparel") as m:
        assert analyse_Apparel.apply(kwargs={"garment_id": gid}).get() == "not-analysing"
    m.assert_not_called()
    assert row(gid).status == before.status == "ready"


async def test_duplicate_delivery_during_a_live_analysis_skips_the_locked_garment(client):
    h = await signup(client, f"ga-lock-{uuid.uuid4().hex[:6]}@example.com")
    gid = await create(client, h, run=False)
    with sync_engine.connect() as conn:  # another worker is analysing it right now
        conn.execute(text("BEGIN"))
        conn.execute(text("SELECT 1 FROM garments WHERE id=:id FOR UPDATE"), {"id": gid})
        pipeline.analyse_Apparel(uuid.UUID(gid))  # returns immediately instead of analysing twice
        assert row(gid).status == "analysing"
        conn.execute(text("ROLLBACK"))


async def test_lost_job_is_redispatched_by_the_sweeper_and_completes(client):
    from app.workers.tasks import sweep

    h = await signup(client, f"ga-lost-{uuid.uuid4().hex[:6]}@example.com")
    gid = await create(client, h, run=False)
    assert row(gid).status == "analysing"
    make_stale(gid)
    sweep()
    g = row(gid)
    assert g.status == "ready" and g.analysis_attempts == 2


async def test_garment_stuck_before_the_upgrade_is_recovered(client):
    """Rows from before migration 0010 have no heartbeat: created_at decides staleness."""
    h = await signup(client, f"ga-legacy-{uuid.uuid4().hex[:6]}@example.com")
    gid = await create(client, h, run=False)
    with sync_session() as db:
        db.execute(update(Apparel).where(Apparel.id == uuid.UUID(gid)).values(analysis_attempts=0))
    make_stale(gid, minutes=60 * 24, heartbeat=False)
    assert garment_analysis.recover_stale()["redispatched"] >= 1
    assert row(gid).status == "ready"


async def test_live_long_running_analysis_is_not_touched_by_the_sweeper(client):
    h = await signup(client, f"ga-live-{uuid.uuid4().hex[:6]}@example.com")
    gid = await create(client, h, run=False)
    make_stale(gid)
    locked, release = threading.Event(), threading.Event()

    def worker():  # holds the analysis lease like a slow but alive worker
        with sync_engine.connect() as conn:
            conn.execute(text("BEGIN"))
            conn.execute(text("SELECT 1 FROM garments WHERE id=:id FOR UPDATE"), {"id": gid})
            locked.set()
            release.wait(10)
            conn.execute(text("ROLLBACK"))

    t = threading.Thread(target=worker)
    t.start()
    try:
        assert locked.wait(5)
        garment_analysis.recover_stale()
        g = row(gid)
        assert g.status == "analysing" and g.analysis_attempts == 1  # neither re-dispatched nor failed
    finally:
        release.set()
        t.join()


async def test_stale_analysis_fails_retryably_after_max_dispatches(client):
    h = await signup(client, f"ga-max-{uuid.uuid4().hex[:6]}@example.com")
    gid = await create(client, h, run=False)
    with sync_session() as db:
        db.execute(
            update(Apparel)
            .where(Apparel.id == uuid.UUID(gid))
            .values(analysis_attempts=settings.garment_analysis_max_dispatches)
        )
    make_stale(gid)
    assert garment_analysis.recover_stale()["failed"] >= 1
    body = (await client.get(f"/v1/Apparels/{gid}", headers=h)).json()
    assert body["status"] == "rejected" and body["input_quality"]["analysis_error"] == "timed_out"
    assert (await client.post(f"/v1/Apparels/{gid}/reanalyse", headers=h)).status_code == 200
    g = row(gid)
    assert g.status == "ready" and g.analysis_attempts == 1


async def test_mark_failed_never_overwrites_a_finished_result(client):
    h = await signup(client, f"ga-cas-{uuid.uuid4().hex[:6]}@example.com")
    gid = await create(client, h)
    assert garment_analysis.mark_failed(uuid.UUID(gid), "timed_out") is False
    assert row(gid).status == "ready"


def test_failure_codes_are_sanitised():
    assert garment_analysis.failure_code(ProviderError("x")) == "provider_unavailable"
    assert garment_analysis.failure_code(PermanentProviderError("x")) == "provider_rejected"
    assert garment_analysis.failure_code(ValueError("x")) == "internal_error"
