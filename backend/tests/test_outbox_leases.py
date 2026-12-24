"""R2: durable job outbox, output leases and crash recovery. Jobs committed with their business change are never
lost; a dead worker's images are handed back (bounded); a worker that lost its lease can't overwrite the new owner."""

import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from unittest import mock

import pytest
from sqlalchemy import text

from app.db.session import sync_session
from app.workers import outbox, pipeline
from app.workers import tasks as _tasks  # noqa: F401 - registers the named Celery tasks
from app.workers.celery_app import app as celery_app
from tests.conftest import signup
from tests.test_flow import ready_Apparel

pytestmark = pytest.mark.asyncio(loop_scope="session")


def _rows(shoot_id) -> list:
    with sync_session() as db:
        return db.execute(
            text(
                "SELECT logical_key, published_at, attempt_count, last_error FROM job_outbox "
                "WHERE payload->>'shoot_id' = :sid ORDER BY created_at"
            ),
            {"sid": str(shoot_id)},
        ).all()


async def _create(client, h, n=2, key=None):
    g = await ready_Apparel(client, h)
    studio = next(p for p in (await client.get("/v1/presets", headers=h)).json() if p["slug"] == "studio-white")
    return await client.post(
        "/v1/shoots",
        headers={**h, "Idempotency-Key": key or f"ob-{uuid.uuid4().hex}"},
        json={"Apparel_id": g["id"], "preset_id": studio["id"], "num_images": n},
    )


async def test_shoot_job_survives_a_dead_broker(client):
    """Broker down at publish time: the request still succeeds (shoot + hold + job committed together); the job is
    published later by the dispatcher and the shoot completes."""
    h = await signup(client, f"ob-broker-{uuid.uuid4().hex[:6]}@example.com")
    task = celery_app.tasks["shoots.run"]
    with mock.patch.object(task, "apply_async", side_effect=ConnectionError("broker down")):
        r = await _create(client, h)
    assert r.status_code == 201, r.text
    sid = r.json()["id"]
    [row] = _rows(sid)
    assert row.published_at is None and row.attempt_count == 1 and "broker down" in row.last_error
    assert (await client.get(f"/v1/shoots/{sid}", headers=h)).json()["status"] == "queued"

    with sync_session() as db:  # skip the backoff
        db.execute(text("UPDATE job_outbox SET available_at = now() WHERE payload->>'shoot_id' = :s"), {"s": sid})
    from app.workers.tasks import dispatch_outbox

    assert dispatch_outbox()["published"] >= 1
    assert _rows(sid)[0].published_at is not None
    assert (await client.get(f"/v1/shoots/{sid}", headers=h)).json()["status"] == "done"


async def test_job_commits_only_with_its_shoot(client):
    """No credit, no shoot, no job: a refused shoot leaves nothing to publish. A replayed Idempotency-Key does not
    add a second job."""
    h = await signup(client, f"ob-atomic-{uuid.uuid4().hex[:6]}@example.com")
    with sync_session() as db:
        before = db.execute(text("SELECT count(*) FROM job_outbox")).scalar_one()
    r = await _create(client, h, n=4, key="ob-atomic-0001")
    assert r.status_code == 201
    again = await _create(client, h, n=4, key="ob-atomic-0001")
    assert again.json()["id"] == r.json()["id"]
    assert len(_rows(r.json()["id"])) == 1
    created = 1
    for i in range(10):  # spend the 20 signup credits until a shoot is refused
        last = await _create(client, h, n=4, key=f"ob-atomic-1{i:03d}")
        if last.status_code != 201:
            break
        created += 1
    assert last.status_code == 402 and created == 5  # 5 x 4 images x 1 credit = 20
    with sync_session() as db:
        after = db.execute(text("SELECT count(*) FROM job_outbox")).scalar_one()
    assert after - before == created  # one job per committed shoot; the refused one added nothing


def test_concurrent_dispatchers_publish_each_row_once():
    keys = [f"test.concurrent:{uuid.uuid4().hex}" for _ in range(20)]
    with sync_session() as db:
        for k in keys:
            outbox.add(db, job_type="maintenance.dispatch_outbox", kwargs={}, queue="maintenance", logical_key=k)
            assert not outbox.add(
                db, job_type="maintenance.dispatch_outbox", kwargs={}, queue="maintenance", logical_key=k
            )
    calls = []
    fake_app = mock.MagicMock()  # nothing really runs: other tests' unpublished rows are only recorded
    fake_app.tasks.__getitem__.return_value.apply_async.side_effect = lambda **kw: calls.append(kw["task_id"])
    with mock.patch.object(outbox, "app", fake_app):
        with ThreadPoolExecutor(4) as pool:
            list(pool.map(lambda _: outbox.dispatch_ready(limit=500), range(4)))
    with sync_session() as db:
        ids = db.scalars(text("SELECT CAST(id AS text) FROM job_outbox WHERE logical_key = ANY(:k)"), {"k": keys}).all()
    assert len(calls) == len(set(calls))  # no row published twice
    assert sorted(c for c in calls if c in ids) == sorted(ids)  # every row published


async def _pending_output(client, h):
    with mock.patch("app.modules.shoots.router._enqueue_shoot"):
        r = await _create(client, h, n=1)
    sid = r.json()["id"]
    with sync_session() as db:
        oid = db.execute(text("SELECT id FROM outputs WHERE shoot_id=:s"), {"s": sid}).scalar_one()
    return sid, oid


def _lease(oid):
    with sync_session() as db:
        return db.execute(
            text("SELECT status, claim_owner, lease_expires_at, heartbeat_at FROM outputs WHERE id=:id"), {"id": oid}
        ).one()


async def test_lease_claim_renew_and_fence(client):
    h = await signup(client, f"ob-lease-{uuid.uuid4().hex[:6]}@example.com")
    _, oid = await _pending_output(client, h)
    with sync_session() as db:
        owner = pipeline.claim_output(db, oid)
    with sync_session() as db:
        assert pipeline.claim_output(db, oid) is None  # one owner at a time
    first = _lease(oid)
    assert first.status == "generating" and first.claim_owner == owner and first.lease_expires_at is not None

    assert not pipeline.renew_lease(oid, uuid.uuid4())  # a stranger cannot renew
    with pipeline.lease_keeper(oid, owner, interval=0.1):
        time.sleep(0.45)
    assert _lease(oid).lease_expires_at > first.lease_expires_at  # the keeper renewed it

    # the worker looks dead: the sweeper hands the image to someone else
    from app.workers.tasks import sweep

    with sync_session() as db:
        db.execute(text("UPDATE outputs SET lease_expires_at = now() - interval '1 second' WHERE id=:id"), {"id": oid})
    with mock.patch("app.workers.outbox.nudge"):
        sweep()
    with sync_session() as db:
        new_owner = pipeline.claim_output(db, oid)
    assert new_owner and new_owner != owner
    pipeline.fail_output(oid, "late failure from the old worker", lease_owner=owner)  # fenced out
    assert _lease(oid).status == "generating" and _lease(oid).claim_owner == new_owner
    pipeline.fail_output(oid, "real failure", lease_owner=new_owner)
    assert _lease(oid).status == "failed" and _lease(oid).claim_owner is None


async def test_old_owner_result_is_discarded_after_reclaim(client):
    """generate_output of a worker that lost its lease writes nothing (returns 'discarded')."""
    h = await signup(client, f"ob-fence-{uuid.uuid4().hex[:6]}@example.com")
    sid, oid = await _pending_output(client, h)
    with sync_session() as db:
        owner = pipeline.claim_output(db, oid)
        db.execute(text("UPDATE outputs SET claim_owner = gen_random_uuid() WHERE id=:id"), {"id": oid})  # reclaimed
    assert pipeline.generate_output(uuid.UUID(sid), oid, lease_owner=owner) == "discarded"
    with sync_session() as db:
        assert db.execute(text("SELECT image_key FROM outputs WHERE id=:id"), {"id": oid}).scalar_one() is None


async def test_lost_redo_is_regenerated(client):
    h = await signup(client, f"ob-redo-{uuid.uuid4().hex[:6]}@example.com")
    r = await _create(client, h, n=1)
    s = (await client.get(f"/v1/shoots/{r.json()['id']}", headers=h)).json()
    oid = s["outputs"][0]["id"]
    with mock.patch("app.workers.outbox.nudge"):  # redo committed, publish lost
        r = await client.post(f"/v1/shoots/{s['id']}/outputs/{oid}/redo", headers=h, json={"reason": "colour"})
    assert r.status_code == 200
    with sync_session() as db:
        db.execute(
            text("UPDATE outputs SET updated_at = now() - interval '1 hour' WHERE id=:id AND status='pending'"),
            {"id": oid},
        )
        db.execute(text("UPDATE job_outbox SET published_at = now() WHERE payload->>'output_id' = :o"), {"o": oid})
    from app.workers.tasks import sweep

    assert sweep()["recovered_redos"] >= 1
    out = next(o for o in (await client.get(f"/v1/shoots/{s['id']}", headers=h)).json()["outputs"] if o["id"] == oid)
    assert out["status"] in ("ready", "needs_review") and out["redo_count"] == 1
