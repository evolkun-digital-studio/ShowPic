"""Phase 1 regression tests: lineage, transactional outbox, redo credits, worker leases/recovery, SSE, direct-upload
authorisation and the versioned artifact cache."""

import asyncio
import contextlib
import json
import uuid
from datetime import UTC, datetime, timedelta
from unittest import mock

import pytest
from celery.app.task import Task
from kombu.exceptions import OperationalError
from sqlalchemy import func, select, text, update

from app.ai.providers.base import PermanentProviderError
from app.ai.providers.mock import MockProvider
from app.core import storage
from app.db.models import GenerationAttempt, JobOutbox, Output, Shoot, UploadIntent, VersionedArtifact
from app.db.session import sync_session
from app.modules.credits import ledger
from app.workers import artifacts, outbox, pipeline
from tests.conftest import Apparel_photo, put_url, signup, upload
from tests.test_flow import ready_Apparel

pytestmark = pytest.mark.asyncio(loop_scope="session")


# ---------------------------------------------------------------- helpers
async def studio_preset(client, h) -> dict:
    return next(p for p in (await client.get("/v1/presets", headers=h)).json() if p["slug"] == "studio-white")


async def new_shoot(client, h, g, n=1, expect=201):
    preset = await studio_preset(client, h)
    r = await client.post(
        "/v1/shoots",
        headers={**h, "Idempotency-Key": f"p1-{uuid.uuid4().hex}"},
        json={"Apparel_id": g["id"], "preset_id": preset["id"], "num_images": n},
    )
    assert r.status_code == expect, r.text
    return r.json()


async def get_shoot(client, h, sid) -> dict:
    return (await client.get(f"/v1/shoots/{sid}", headers=h)).json()


async def balance(client, h) -> int:
    return (await client.get("/v1/credits", headers=h)).json()["balance"]


def workspace_of(sid) -> uuid.UUID:
    with sync_session() as db:
        return db.scalar(select(Shoot.workspace_id).where(Shoot.id == uuid.UUID(str(sid))))


def assert_ledger_consistent(workspace_id) -> None:
    with sync_session() as db:
        assert ledger.balance(db, workspace_id) == ledger.ledger_balance(db, workspace_id)


def outbox_rows(prefix: str) -> list[JobOutbox]:
    with sync_session() as db:
        return list(db.scalars(select(JobOutbox).where(JobOutbox.logical_key.like(f"{prefix}%"))))


def broker_down():
    return mock.patch.object(Task, "apply_async", side_effect=OperationalError("broker unavailable"))


def make_ready(row_filter) -> None:
    with sync_session() as db:
        db.execute(update(JobOutbox).where(row_filter).values(available_at=func.now()))


def attempts(output_id) -> list[GenerationAttempt]:
    with sync_session() as db:
        return list(
            db.scalars(
                select(GenerationAttempt)
                .where(GenerationAttempt.output_id == uuid.UUID(str(output_id)))
                .order_by(GenerationAttempt.attempt_number)
            )
        )


def output_row(output_id) -> Output:
    with sync_session() as db:
        return db.get(Output, uuid.UUID(str(output_id)))


def expire_lease(output_id) -> None:
    with sync_session() as db:
        db.execute(
            update(Output)
            .where(Output.id == uuid.UUID(str(output_id)))
            .values(lease_expires_at=datetime.now(UTC) - timedelta(seconds=5))
        )


async def pending_output(client):
    """A shoot whose single output is back to pending, as if its job had not run yet."""
    h = await signup(client, f"p1-{uuid.uuid4().hex[:6]}@example.com")
    g = await ready_Apparel(client, h)
    shoot = await new_shoot(client, h, g, n=1)
    oid = uuid.UUID(shoot["outputs"][0]["id"])
    with sync_session() as db:
        db.execute(update(Output).where(Output.id == oid).values(status="pending", credit_state="held"))
        db.execute(update(Shoot).where(Shoot.id == uuid.UUID(shoot["id"])).values(status="processing"))
    return h, shoot, oid


class WorkerDied(BaseException):
    """Stands in for SIGKILL/OOM: not an Exception, so no cleanup handler in the worker runs."""


# ---------------------------------------------------------------- lineage + instrumentation
async def test_every_output_has_durable_attempt_lineage_and_stage_timings(client):
    h = await signup(client, f"lineage-{uuid.uuid4().hex[:6]}@example.com")
    g = await ready_Apparel(client, h)
    shoot = await get_shoot(client, h, (await new_shoot(client, h, g, n=2))["id"])
    assert shoot["status"] == "done"
    with sync_session() as db:
        s = db.get(Shoot, uuid.UUID(shoot["id"]))
        perf = s.performance
        assert "performance" not in (s.params or {})
        assert perf["shoot_total_ms"] >= perf["first_preview_ms"] > 0
        trace = s.trace_id
    for o in shoot["outputs"]:
        out = output_row(o["id"])
        rows = attempts(o["id"])
        selected = [a for a in rows if a.selected]
        assert len(selected) == 1 and all(a.discarded for a in rows if not a.selected)
        a = selected[0]
        assert a.trace_id == out.trace_id == trace
        assert (a.shoot_id, a.garment_id, a.output_id) == (s.id, uuid.UUID(g["id"]), out.id)
        assert a.provider == "mock" and a.provider_model == "mock-1" and a.prompt and a.prompt_version
        assert a.provider_status == "succeeded" and a.completed_at and a.qa_result["score"] is not None
        assert a.candidate_key == out.image_key  # the selected candidate is the output (uploaded once)
        assert a.input_artifact_versions["input_hash"] and a.input_artifact_versions["ab_signature"]
        assert out.generation_meta["generation_attempt_id"] == str(a.id)
        for stage in (
            "queue_wait_ms", "storage_read_ms", "prompt_build_ms", "provider_generation_ms", "segmentation_ms",
            "qa_ms", "image_decode_ms", "image_encode_ms", "postprocess_ms", "storage_write_ms",
            "provider_to_preview_ms", "first_preview_ms", "shoot_total_ms",
        ):  # fmt: skip
            assert stage in a.timings, stage
    metrics = (await client.get("/v1/admin/metrics", headers=h)).json()
    assert metrics["stage_latency_ms"]["provider_generation_ms"]["p50"] is not None
    assert set(metrics["stage_latency_ms"]["first_preview_ms"]) == {"p50", "p95", "p99"}


async def test_seed_is_sent_only_when_the_provider_uses_it(client, monkeypatch):
    """attempt_nonce (column "seed") is always recorded and is NOT a seed; a provider gets one in its settings only
    when it really accepts a seed."""
    monkeypatch.setattr(MockProvider, "supports_seed", False)
    h = await signup(client, f"seed-{uuid.uuid4().hex[:6]}@example.com")
    g = await ready_Apparel(client, h)
    shoot = await new_shoot(client, h, g, n=1)
    out = output_row(shoot["outputs"][0]["id"])
    assert out.attempt_nonce is not None and "seed" not in out.generation_meta
    assert all("seed" not in a.provider_settings for a in attempts(out.id))


# ---------------------------------------------------------------- outbox
async def test_shoot_committed_while_broker_down_is_published_by_the_outbox_later(client):
    h = await signup(client, f"broker-{uuid.uuid4().hex[:6]}@example.com")
    g = await ready_Apparel(client, h)
    with broker_down():
        shoot = await new_shoot(client, h, g, n=2)  # the request succeeds: state + hold + outbox row committed
    sid = shoot["id"]
    assert (await get_shoot(client, h, sid))["status"] == "queued"
    assert await balance(client, h) == 18  # credits held, not lost
    [row] = outbox_rows(f"shoots.run:{sid}")
    assert row.published_at is None and row.attempt_count == 1 and "broker unavailable" in row.last_error
    assert row.available_at > datetime.now(UTC)  # backed off

    # Outbox retry: still down -> attempt_count grows, nothing published, no duplicate rows
    make_ready(JobOutbox.id == row.id)
    with broker_down():
        assert outbox.dispatch_ready(logical_key=row.logical_key) == {"published": 0, "failed": 1}
    [row] = outbox_rows(f"shoots.run:{sid}")
    assert row.attempt_count == 2 and row.published_at is None

    # Broker back: the dispatcher publishes; the (eager) worker runs the shoot to completion
    make_ready(JobOutbox.id == row.id)
    assert outbox.dispatch_ready(logical_key=row.logical_key)["published"] == 1
    [row] = outbox_rows(f"shoots.run:{sid}")
    assert row.published_at is not None and row.last_error is None
    done = await get_shoot(client, h, sid)
    assert done["status"] == "done" and all(o["status"] in ("ready", "needs_review") for o in done["outputs"])
    assert await balance(client, h) == 18
    assert_ledger_consistent(workspace_of(sid))


async def test_duplicate_outbox_delivery_does_not_regenerate_or_charge_twice(client):
    h = await signup(client, f"dup-{uuid.uuid4().hex[:6]}@example.com")
    g = await ready_Apparel(client, h)
    shoot = await new_shoot(client, h, g, n=1)
    oid = shoot["outputs"][0]["id"]
    before = output_row(oid)
    n_attempts = len(attempts(oid))
    # Re-publish every logical job of this shoot (as after a dispatcher crash between publish and published_at)
    with sync_session() as db:
        db.execute(
            update(JobOutbox)
            .where(JobOutbox.payload["output_id"].astext == oid)
            .values(published_at=None, available_at=func.now())
        )
        db.execute(
            update(JobOutbox)
            .where(JobOutbox.payload["shoot_id"].astext == shoot["id"])
            .values(published_at=None, available_at=func.now())
        )
    outbox.dispatch_ready()
    from app.workers.tasks import generate_output_task

    assert generate_output_task.apply(kwargs={"output_id": oid}).get() == "already-finished"
    after = output_row(oid)
    assert after.image_key == before.image_key and after.cost_usd == before.cost_usd
    assert len(attempts(oid)) == n_attempts
    assert await balance(client, h) == 19


async def test_garment_analysis_is_committed_through_the_outbox(client):
    h = await signup(client, f"obx-{uuid.uuid4().hex[:6]}@example.com")
    key = await upload(client, h, Apparel_photo())
    with broker_down():
        r = await client.post("/v1/Apparels", headers=h, json={"name": "x", "category": "shirt", "source_keys": [key]})
    assert r.status_code == 201
    gid = r.json()["id"]
    assert (await client.get(f"/v1/Apparels/{gid}", headers=h)).json()["status"] == "analysing"
    [row] = outbox_rows(f"garments.analyse:{gid}")
    make_ready(JobOutbox.id == row.id)
    outbox.dispatch_ready(logical_key=row.logical_key)
    assert (await client.get(f"/v1/Apparels/{gid}", headers=h)).json()["status"] == "ready"


# ---------------------------------------------------------------- redo + credits
async def test_failed_then_redo_then_keep_charges_exactly_once(client, monkeypatch):
    """The audited defect: failure released the hold, redo created none, keep raised hold_exhausted."""
    h = await signup(client, f"redo-{uuid.uuid4().hex[:6]}@example.com")
    g = await ready_Apparel(client, h)
    real_generate = MockProvider.generate
    monkeypatch.setattr(MockProvider, "generate", mock.Mock(side_effect=PermanentProviderError("content blocked")))
    shoot = await get_shoot(client, h, (await new_shoot(client, h, g, n=1))["id"])
    o = shoot["outputs"][0]
    assert o["status"] == "failed" and shoot["status"] == "failed"
    assert await balance(client, h) == 20  # the failed image's hold went back
    assert output_row(o["id"]).credit_state == "released"
    assert attempts(o["id"])[0].provider_status == "failed"

    monkeypatch.setattr(MockProvider, "generate", real_generate)
    r = await client.post(f"/v1/shoots/{shoot['id']}/outputs/{o['id']}/redo", headers=h, json={"reason": "other"})
    assert r.status_code == 200, r.text
    redone = await get_shoot(client, h, shoot["id"])
    assert redone["outputs"][0]["status"] in ("ready", "needs_review") and redone["status"] == "done"
    assert await balance(client, h) == 19  # re-reserved for the redo
    assert output_row(o["id"]).credit_state == "held"

    r = await client.post(f"/v1/shoots/{shoot['id']}/outputs/{o['id']}/keep", headers=h)
    assert r.status_code == 200, r.text
    assert output_row(o["id"]).credit_state == "captured"
    await client.post(f"/v1/shoots/{shoot['id']}/finalize", headers=h)
    assert await balance(client, h) == 19  # charged exactly the one kept image
    assert_ledger_consistent(workspace_of(shoot["id"]))


async def test_redo_without_credits_for_refunded_image_is_402_and_changes_nothing(client, monkeypatch):
    h = await signup(client, f"redo402-{uuid.uuid4().hex[:6]}@example.com")
    g = await ready_Apparel(client, h)
    monkeypatch.setattr(MockProvider, "generate", mock.Mock(side_effect=PermanentProviderError("blocked")))
    shoot = await new_shoot(client, h, g, n=1)
    oid = shoot["outputs"][0]["id"]
    ws = workspace_of(shoot["id"])
    with sync_session() as db:  # spend everything
        ledger._insert(db, ws, -ledger.balance(db, ws), "adjust")
    r = await client.post(f"/v1/shoots/{shoot['id']}/outputs/{oid}/redo", headers=h, json={"reason": "other"})
    assert r.status_code == 402
    out = output_row(oid)
    assert out.status == "failed" and out.redo_count == 0 and out.credit_state == "released"


async def test_keep_cannot_consume_another_outputs_hold(client):
    h = await signup(client, f"steal-{uuid.uuid4().hex[:6]}@example.com")
    g = await ready_Apparel(client, h)
    shoot = await new_shoot(client, h, g, n=2)
    a, b = (o["id"] for o in shoot["outputs"])
    # A's reservation was returned (e.g. failed), then A became visible again without a new reservation
    with sync_session() as db:
        db.execute(update(Output).where(Output.id == uuid.UUID(a)).values(status="generating"))
    pipeline.fail_output(uuid.UUID(a), "provider error")
    with sync_session() as db:
        db.execute(update(Output).where(Output.id == uuid.UUID(a)).values(status="ready"))
    r = await client.post(f"/v1/shoots/{shoot['id']}/outputs/{a}/keep", headers=h)
    assert r.status_code == 409 and r.json()["error"]["code"] == "hold_exhausted"
    assert (await client.post(f"/v1/shoots/{shoot['id']}/outputs/{b}/keep", headers=h)).status_code == 200
    assert await balance(client, h) == 19
    # a second failure of an output that holds nothing releases nothing from the shared shoot hold
    with sync_session() as db:
        db.execute(update(Output).where(Output.id == uuid.UUID(a)).values(status="generating"))
    pipeline.fail_output(uuid.UUID(a), "again")
    assert await balance(client, h) == 19
    assert_ledger_consistent(workspace_of(shoot["id"]))


async def test_redo_is_idempotent_per_key(client):
    h = await signup(client, f"idem-{uuid.uuid4().hex[:6]}@example.com")
    g = await ready_Apparel(client, h)
    shoot = await new_shoot(client, h, g, n=1)
    oid = shoot["outputs"][0]["id"]
    hdr = {**h, "Idempotency-Key": f"redo-{uuid.uuid4().hex}"}
    url = f"/v1/shoots/{shoot['id']}/outputs/{oid}/redo"
    first = await client.post(url, headers=hdr, json={"reason": "colour"})
    second = await client.post(url, headers=hdr, json={"reason": "colour"})
    assert first.status_code == second.status_code == 200
    out = output_row(oid)
    assert out.redo_count == 1 and len(out.redo_reasons) == 1
    assert len(outbox_rows(f"shoots.regenerate_output:{oid}")) == 1
    # concurrent duplicates with one key also collapse to one redo (row lock + key check)
    hdr2 = {**h, "Idempotency-Key": f"redo-{uuid.uuid4().hex}"}
    results = await asyncio.gather(*(client.post(url, headers=hdr2, json={"reason": "fit"}) for _ in range(3)))
    assert all(r.status_code == 200 for r in results)
    assert output_row(oid).redo_count == 2
    assert await balance(client, h) == 19


# ---------------------------------------------------------------- leases and worker recovery
async def test_duplicate_claim_is_refused(client):
    _, _, oid = await pending_output(client)
    with sync_session() as db:
        first = pipeline.claim_output(db, oid, uuid.uuid4())
    with sync_session() as db:
        second = pipeline.claim_output(db, oid, uuid.uuid4())
    assert first and second is None
    assert output_row(oid).claim_owner == first


async def test_live_lease_is_renewed_and_not_reclaimed(client):
    from app.workers.tasks import sweep

    _, _, oid = await pending_output(client)
    owner = uuid.uuid4()
    with sync_session() as db:
        pipeline.claim_output(db, oid, owner)
    first_expiry = output_row(oid).lease_expires_at
    with sync_session() as db:
        shoot_id = db.scalar(select(Output.shoot_id).where(Output.id == oid))
    with pipeline.lease_keeper(oid, owner, shoot_id, interval=0.05):
        await asyncio.sleep(0.3)
    assert output_row(oid).lease_expires_at > first_expiry
    sweep()
    row = output_row(oid)
    assert row.status == "generating" and row.claim_owner == owner


@pytest.mark.parametrize("stage", ["before_provider", "provider", "after_result", "qa", "storage"])
async def test_worker_death_at_any_stage_is_reclaimed_and_completed_once(client, monkeypatch, stage):
    from app.ai import qa
    from app.workers.tasks import sweep

    h, shoot, oid = await pending_output(client)
    sid = uuid.UUID(shoot["id"])
    owner = uuid.uuid4()
    with sync_session() as db:
        assert pipeline.claim_output(db, oid, owner) == owner

    targets = {
        "before_provider": (pipeline, "_generate_with_fallback"),
        "provider": (MockProvider, "generate"),
        "after_result": (pipeline.imaging, "load"),
        "qa": (qa, "score"),
        "storage": (pipeline, "_timed_put"),
    }
    obj, name = targets[stage]
    original = getattr(obj, name)

    def die(*a, **k):
        raise WorkerDied(stage)

    monkeypatch.setattr(obj, name, die)
    with pytest.raises(WorkerDied):
        pipeline.generate_output(sid, oid, lease_owner=owner)
    monkeypatch.setattr(obj, name, original)

    stranded = output_row(oid)
    assert stranded.status == "generating" and stranded.claim_owner == owner  # nothing cleaned up: it "died"
    expire_lease(oid)
    summary = sweep()  # reclaims and re-publishes; the eager worker completes it
    assert summary["reclaimed_outputs"] >= 1
    done = output_row(oid)
    assert done.status in ("ready", "needs_review") and done.claim_owner is None and done.image_key
    rows = attempts(oid)
    # exactly one attempt is the current image; history (the fixture's first generation) stays as lineage
    assert [a.id for a in rows if a.selected and a.candidate_key == done.image_key] == [
        uuid.UUID(done.generation_meta["generation_attempt_id"])
    ]
    assert all(a.discarded for a in rows if not a.selected)
    dead = [a for a in rows if a.worker_owner == owner]
    assert not any(a.selected for a in dead)
    if stage == "before_provider":
        assert dead == []  # died before any provider request: no lineage row, nothing billed
    elif stage == "storage":
        assert dead and dead[0].provider_status == "succeeded" and dead[0].discarded
    else:
        assert dead and dead[0].provider_status == "abandoned"
    assert (await get_shoot(client, h, shoot["id"]))["status"] == "done"
    assert await balance(client, h) == 19


async def test_late_result_after_another_worker_completed_is_discarded(client, monkeypatch):
    from app.workers import previews

    _, shoot, oid = await pending_output(client)
    sid = uuid.UUID(shoot["id"])
    owner_a = uuid.uuid4()
    with sync_session() as db:
        pipeline.claim_output(db, oid, owner_a)
    real_build = previews.build_preview
    winner_key = "ws/other/outputs/winner.png"

    def build_then_lose(*a, **k):
        shown = real_build(*a, **k)
        # meanwhile A's lease was reclaimed and worker B committed the output
        with sync_session() as db:
            db.execute(
                update(Output).where(Output.id == oid).values(status="ready", image_key=winner_key, claim_owner=None)
            )
        return shown

    monkeypatch.setattr(previews, "build_preview", build_then_lose)
    assert pipeline.generate_output(sid, oid, lease_owner=owner_a) == "discarded"
    out = output_row(oid)
    assert out.image_key == winner_key  # B's result is untouched
    rows = [a for a in attempts(oid) if a.worker_owner == owner_a]
    assert rows and all(a.discarded and not a.selected for a in rows)


async def test_redelivered_task_while_another_worker_holds_the_lease_does_not_double_generate(client):
    from app.workers.tasks import generate_output_task

    _, _, oid = await pending_output(client)
    with sync_session() as db:
        pipeline.claim_output(db, oid, uuid.uuid4())
    with mock.patch.object(pipeline, "generate_output") as gen, contextlib.suppress(Exception):
        # the claim fails, the task backs off and finally gives up; the sweep owns recovery from there
        generate_output_task.apply(kwargs={"output_id": str(oid)}, retries=generate_output_task.max_retries)
    gen.assert_not_called()


async def test_repeatedly_dying_worker_fails_output_once_and_refunds(client):
    from app.workers.tasks import MAX_LEASE_RECLAIMS, sweep

    h, shoot, oid = await pending_output(client)
    with sync_session() as db:
        db.execute(
            update(Output)
            .where(Output.id == oid)
            .values(
                status="generating", claim_owner=uuid.uuid4(), generation_meta={"lease_reclaims": MAX_LEASE_RECLAIMS}
            )
        )
    expire_lease(oid)
    assert sweep()["failed_after_reclaims"] == 1
    out = output_row(oid)
    assert out.status == "failed" and out.credit_state == "released"
    assert await balance(client, h) == 20
    sweep()
    assert await balance(client, h) == 20


async def test_queued_shoot_whose_job_was_lost_is_recovered(client):
    from app.workers.tasks import sweep

    h = await signup(client, f"lost-{uuid.uuid4().hex[:6]}@example.com")
    g = await ready_Apparel(client, h)
    with broker_down():
        shoot = await new_shoot(client, h, g, n=1)
    # the row was "published" but the broker lost the message
    with sync_session() as db:
        db.execute(
            update(JobOutbox).where(JobOutbox.payload["shoot_id"].astext == shoot["id"]).values(published_at=func.now())
        )
        db.execute(
            update(Shoot).where(Shoot.id == uuid.UUID(shoot["id"])).values(created_at=func.now() - timedelta(hours=1))
        )
    sweep()
    assert (await get_shoot(client, h, shoot["id"]))["status"] == "done"


async def test_workspace_and_global_inflight_caps(client, monkeypatch):
    from app.core.config import settings

    _, shoot, oid = await pending_output(client)
    monkeypatch.setattr(settings, "max_workspace_inflight_generations", 0)
    with sync_session() as db:
        assert pipeline.claim_output(db, oid, uuid.uuid4()) is None
    monkeypatch.setattr(settings, "max_workspace_inflight_generations", 4)
    monkeypatch.setattr(settings, "max_global_inflight_generations", 0)
    with sync_session() as db:
        assert pipeline.claim_output(db, oid, uuid.uuid4()) is None
    monkeypatch.setattr(settings, "max_global_inflight_generations", 8)
    with sync_session() as db:
        assert pipeline.claim_output(db, oid, uuid.uuid4())


async def test_queue_depth_backpressure_rejects_new_shoots(client, monkeypatch):
    from app.core.config import settings

    h = await signup(client, f"busy-{uuid.uuid4().hex[:6]}@example.com")
    g = await ready_Apparel(client, h)
    monkeypatch.setattr(settings, "max_realtime_queue_depth", 0)
    r = await new_shoot(client, h, g, n=1, expect=503)
    assert r["error"]["code"] == "generation_busy"
    assert await balance(client, h) == 20


# ---------------------------------------------------------------- SSE
async def _first_frame(shoot_id, headers=None, token=None):
    from app.core.security import current_user_sse
    from app.db.session import AsyncSessionLocal
    from app.modules.shoots.router import shoot_events

    class Req:
        async def is_disconnected(self):
            return True

    async with AsyncSessionLocal() as db:
        auth = (headers or {}).get("Authorization")
        user = await current_user_sse(authorization=auth, token=token, db=db)
        resp = await shoot_events(uuid.UUID(shoot_id), Req(), user=user, db=db)
        frames = [chunk async for chunk in resp.body_iterator]
    return frames


async def test_sse_snapshot_on_every_connect_with_header_auth(client):
    h = await signup(client, f"sse-{uuid.uuid4().hex[:6]}@example.com")
    g = await ready_Apparel(client, h)
    shoot = await new_shoot(client, h, g, n=1)
    for _ in range(2):  # connect, then reconnect: both start from an authoritative snapshot
        frames = await _first_frame(shoot["id"], headers=h)
        assert frames[0].startswith("event: ready\n")
        payload = json.loads(frames[0].split("data: ", 1)[1])
        assert payload["type"] == "snapshot" and payload["shoot"]["id"] == shoot["id"]
        assert payload["shoot"]["outputs"][0]["status"] in ("ready", "needs_review")


async def test_sse_requires_credentials_and_workspace_ownership(client):
    from app.core.errors import AppError

    h = await signup(client, f"sse2-{uuid.uuid4().hex[:6]}@example.com")
    other = await signup(client, f"sse3-{uuid.uuid4().hex[:6]}@example.com")
    g = await ready_Apparel(client, h)
    shoot = await new_shoot(client, h, g, n=1)
    with pytest.raises(AppError):
        await _first_frame(shoot["id"])
    with pytest.raises(AppError) as exc:
        await _first_frame(shoot["id"], headers=other)
    assert exc.value.status == 404
    r = await client.get(f"/v1/shoots/{shoot['id']}/events")
    assert r.status_code == 401


async def test_polling_fallback_reads_authoritative_state(client):
    """With no live stream the client polls GET /shoots/{id}; it reflects DB state, not missed events."""
    h = await signup(client, f"poll-{uuid.uuid4().hex[:6]}@example.com")
    g = await ready_Apparel(client, h)
    with mock.patch.object(pipeline, "publish_shoot_event"):  # every live event is lost
        shoot = await new_shoot(client, h, g, n=2)
    s = await get_shoot(client, h, shoot["id"])
    assert s["status"] == "done" and all(o["image_url"] for o in s["outputs"])


# ---------------------------------------------------------------- uploads
async def test_direct_upload_requires_an_intent_for_this_workspace(client):
    h = await signup(client, f"up-{uuid.uuid4().hex[:6]}@example.com")
    other = await signup(client, f"up2-{uuid.uuid4().hex[:6]}@example.com")
    data = Apparel_photo()
    key = await upload(client, h, data)
    ws = key.split("/")[1]

    # unsigned object placed in the workspace prefix (e.g. a leaked bucket credential): refused
    rogue = f"ws/{ws}/uploads/{uuid.uuid4()}.jpg"
    storage.put_bytes(rogue, data, "image/jpeg")
    r = await client.post("/v1/Apparels", headers=h, json={"name": "x", "category": "shirt", "source_keys": [rogue]})
    assert r.status_code == 403 and r.json()["error"]["code"] == "invalid_upload_intent"

    # cross-workspace: another tenant cannot register (or read through) this workspace's object
    r = await client.post("/v1/Apparels", headers=other, json={"name": "x", "category": "shirt", "source_keys": [key]})
    assert r.status_code == 403 and r.json()["error"]["code"] == "forbidden_key"
    r = await client.post(
        "/v1/Apparels",
        headers=h,
        json={"name": "x", "category": "shirt", "source_keys": [f"ws/{ws}/uploads/../outputs/x"]},
    )
    assert r.status_code == 403

    # the owner can
    r = await client.post("/v1/Apparels", headers=h, json={"name": "x", "category": "shirt", "source_keys": [key]})
    assert r.status_code == 201


async def test_upload_that_does_not_match_its_authorisation_is_rejected_and_deleted(client):
    h = await signup(client, f"up3-{uuid.uuid4().hex[:6]}@example.com")
    data = Apparel_photo()
    # declared 100 bytes, uploaded more
    r = await client.post("/v1/uploads/sign", headers=h, json={"files": [{"content_type": "image/jpeg", "size": 100}]})
    signed = r.json()[0]
    storage.put_bytes(signed["key"], data, "image/jpeg")
    r = await client.post(
        "/v1/Apparels", headers=h, json={"name": "x", "category": "shirt", "source_keys": [signed["key"]]}
    )
    assert r.status_code == 422 and r.json()["error"]["code"] == "upload_mismatch"
    assert storage.head(signed["key"]) is None

    # signed for PNG, stored as JPEG
    r = await client.post(
        "/v1/uploads/sign", headers=h, json={"files": [{"content_type": "image/png", "size": len(data)}]}
    )
    signed = r.json()[0]
    storage.put_bytes(signed["key"], data, "image/jpeg")
    r = await client.post(
        "/v1/Apparels", headers=h, json={"name": "x", "category": "shirt", "source_keys": [signed["key"]]}
    )
    assert r.status_code == 422
    assert storage.head(signed["key"]) is None


async def test_expired_upload_intent_is_refused(client):
    h = await signup(client, f"up4-{uuid.uuid4().hex[:6]}@example.com")
    data = Apparel_photo()
    r = await client.post(
        "/v1/uploads/sign", headers=h, json={"files": [{"content_type": "image/jpeg", "size": len(data)}]}
    )
    signed = r.json()[0]
    assert (await put_url(client, signed["url"], data, "image/jpeg")).status_code in (200, 204)
    with sync_session() as db:
        db.execute(
            update(UploadIntent)
            .where(UploadIntent.object_key == signed["key"])
            .values(expires_at=datetime.now(UTC) - timedelta(minutes=1))
        )
    r = await client.post(
        "/v1/Apparels", headers=h, json={"name": "x", "category": "shirt", "source_keys": [signed["key"]]}
    )
    assert r.status_code == 403


async def test_brand_model_references_need_authorised_uploads(client):
    h = await signup(client, f"bm-{uuid.uuid4().hex[:6]}@example.com")
    other = await signup(client, f"bm2-{uuid.uuid4().hex[:6]}@example.com")
    key = await upload(client, h, Apparel_photo())
    body = {"name": "M", "reference_keys": [key]}
    assert (await client.post("/v1/brand-models", headers=other, json=body)).status_code == 400
    assert (await client.post("/v1/brand-models", headers=h, json=body)).status_code == 201


async def test_candidate_objects_are_never_signed_for_the_browser(client):
    assert storage.is_raw_output("ws/a/candidates/s/o/x.png")
    assert storage.presign_get("ws/a/candidates/s/o/x.png") is None


# ---------------------------------------------------------------- artifact cache
async def test_garment_artifacts_are_reused_across_outputs(client):
    artifacts.clear_memory_cache()
    h = await signup(client, f"cache-{uuid.uuid4().hex[:6]}@example.com")
    g = await ready_Apparel(client, h)
    await new_shoot(client, h, g, n=3)
    with sync_session() as db:
        rows = db.scalars(
            select(VersionedArtifact).where(
                VersionedArtifact.entity_id == uuid.UUID(g["id"]), VersionedArtifact.kind == "ab_signature"
            )
        ).all()
    assert len(rows) == 1  # computed once, not once per output
    assert artifacts.stats["hits"] >= 2  # the clean garment PNG was downloaded once for three outputs


async def test_artifacts_are_invalidated_by_source_or_version_change(client, monkeypatch):
    artifacts.clear_memory_cache()
    h = await signup(client, f"inval-{uuid.uuid4().hex[:6]}@example.com")
    g = await ready_Apparel(client, h)
    await new_shoot(client, h, g, n=1)
    gid = uuid.UUID(g["id"])
    with sync_session() as db:
        from app.db.models import Apparel

        clean_key = db.get(Apparel, gid).clean_key

    def ab_rows():
        with sync_session() as db:
            return db.scalars(
                select(VersionedArtifact).where(
                    VersionedArtifact.entity_id == gid, VersionedArtifact.kind == "ab_signature"
                )
            ).all()

    # 1. the source object changes (new ETag): the in-memory copy is not reused and a new hash row is computed
    misses = artifacts.stats["misses"]
    storage.put_bytes(clean_key, pipeline.imaging.reencode(Apparel_photo(colour=(150, 20, 20)))[0])
    await new_shoot(client, h, g, n=1)
    assert artifacts.stats["misses"] > misses
    assert len({r.input_hash for r in ab_rows()}) == 2

    # 2. the algorithm version is bumped: recomputed under the new version
    monkeypatch.setattr(artifacts, "AB_SIGNATURE_VERSION", "lab-ab-64-v2-test")
    await new_shoot(client, h, g, n=1)
    assert {r.algorithm_version for r in ab_rows()} >= {"lab-ab-64-v1", "lab-ab-64-v2-test"}


async def test_artifact_table_does_not_fix_vector_dimensions():
    """Future embeddings of any width fit: payload/object storage, no fixed-width vector column."""
    cols = {c.name for c in VersionedArtifact.__table__.columns}
    assert "embedding" not in cols and {"kind", "algorithm_version", "payload", "object_key"} <= cols
    with sync_session() as db:
        assert db.execute(text("SELECT 1")).scalar() == 1
