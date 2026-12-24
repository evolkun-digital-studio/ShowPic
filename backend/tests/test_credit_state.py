"""R1: per-output credit state and the ledger stay consistent; failed images return their credit exactly once;
duplicate requests never charge twice. Invariant (output_credits.shoot_credit_mismatch):
ledger.remaining_hold(shoot) == credits_per_image * count(outputs WHERE credit_state='held')."""

import uuid
from concurrent.futures import ThreadPoolExecutor
from unittest import mock

import pytest
from sqlalchemy import text

from app.db.session import sync_session
from app.modules.credits import output_credits
from app.workers import pipeline
from tests.conftest import signup
from tests.test_flow import ready_Apparel

pytestmark = pytest.mark.asyncio(loop_scope="session")


async def _balance(client, h) -> int:
    return (await client.get("/v1/credits", headers=h)).json()["balance"]


def _states(shoot_id) -> list[tuple[str, str]]:
    with sync_session() as db:
        return [
            tuple(r)
            for r in db.execute(
                text("SELECT status, credit_state FROM outputs WHERE shoot_id=:s ORDER BY position"), {"s": shoot_id}
            )
        ]


def _consistent(shoot_id) -> None:
    with sync_session() as db:
        assert output_credits.shoot_credit_mismatch(db, shoot_id) is None


def _output_ids(shoot_id) -> list[uuid.UUID]:
    with sync_session() as db:
        return list(db.scalars(text("SELECT id FROM outputs WHERE shoot_id=:s ORDER BY position"), {"s": shoot_id}))


async def _queued_shoot(client, h, n=3, slug="studio-white") -> str:
    """A shoot whose run job was never delivered: outputs stay pending, credits held."""
    g = await ready_Apparel(client, h)
    preset = next(p for p in (await client.get("/v1/presets", headers=h)).json() if p["slug"] == slug)
    with mock.patch("app.modules.shoots.router._enqueue_shoot"):
        r = await client.post(
            "/v1/shoots",
            headers={**h, "Idempotency-Key": f"cs-{uuid.uuid4().hex}"},
            json={"Apparel_id": g["id"], "preset_id": preset["id"], "num_images": n},
        )
    assert r.status_code == 201, r.text
    return r.json()["id"]


async def _done_shoot(client, h, n=2) -> dict:
    g = await ready_Apparel(client, h)
    preset = next(p for p in (await client.get("/v1/presets", headers=h)).json() if p["slug"] == "studio-white")
    r = await client.post(
        "/v1/shoots",
        headers={**h, "Idempotency-Key": f"cs-{uuid.uuid4().hex}"},
        json={"Apparel_id": g["id"], "preset_id": preset["id"], "num_images": n},
    )
    assert r.status_code == 201, r.text
    s = (await client.get(f"/v1/shoots/{r.json()['id']}", headers=h)).json()
    assert s["status"] == "done", s
    return s


def _adjust(workspace_id, amount: int) -> None:
    """A manual ledger adjustment (both the ledger row and the materialised balance, as ledger._insert does)."""
    with sync_session() as db:
        db.execute(
            text(
                "INSERT INTO credit_ledger (id, workspace_id, amount, type) "
                "VALUES (gen_random_uuid(), :ws, :a, 'adjust')"
            ),
            {"ws": workspace_id, "a": amount},
        )
        db.execute(
            text("UPDATE workspace_balances SET balance = balance + :a WHERE workspace_id=:ws"),
            {"ws": workspace_id, "a": amount},
        )


def _set_generating(output_id) -> None:
    with sync_session() as db:
        db.execute(text("UPDATE outputs SET status='generating' WHERE id=:id"), {"id": output_id})


async def test_failed_output_releases_its_credit_exactly_once(client):
    h = await signup(client, f"cs-fail-{uuid.uuid4().hex[:6]}@example.com")
    sid = await _queued_shoot(client, h, n=3)
    assert await _balance(client, h) == 17
    oid = _output_ids(sid)[0]
    _set_generating(oid)

    pipeline.fail_output(oid, "provider exploded")
    assert await _balance(client, h) == 18  # returned immediately, not at finalise
    # a retried task, the sweeper and a second fail all run again: nothing more comes back
    pipeline.fail_output(oid, "again")
    with sync_session() as db:
        assert output_credits.release_failed(db, oid) == 0
        assert output_credits.release_failed_in_shoot(db, uuid.UUID(sid)) == 0
    assert await _balance(client, h) == 18
    assert _states(sid)[0] == ("failed", "released")
    _consistent(sid)


async def test_concurrent_release_of_one_failed_output_is_single(client):
    h = await signup(client, f"cs-race-{uuid.uuid4().hex[:6]}@example.com")
    sid = await _queued_shoot(client, h, n=2)
    oid = _output_ids(sid)[0]
    with sync_session() as db:
        db.execute(text("UPDATE outputs SET status='failed' WHERE id=:id"), {"id": oid})

    def release(_):
        with sync_session() as db:
            return output_credits.release_failed(db, oid)

    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(release, range(8)))
    assert sorted(results) == [0] * 7 + [1]
    assert await _balance(client, h) == 19
    _consistent(sid)


async def test_keep_captures_and_finalise_releases_the_rest(client):
    h = await signup(client, f"cs-keep-{uuid.uuid4().hex[:6]}@example.com")
    s = await _done_shoot(client, h, n=2)
    keep = s["outputs"][0]
    url = f"/v1/shoots/{s['id']}/outputs/{keep['id']}/keep"
    results = [await client.post(url, headers=h) for _ in range(3)]  # duplicate requests
    assert all(r.status_code == 200 for r in results)
    assert await _balance(client, h) == 18  # still 2 held, one of them now captured
    assert sorted(st for _, st in _states(s["id"])) == ["captured", "held"]
    _consistent(s["id"])

    for _ in range(2):  # duplicate finalise
        r = await client.post(f"/v1/shoots/{s['id']}/finalize", headers=h)
        assert r.status_code == 200
    assert await _balance(client, h) == 19  # charged exactly the one kept image
    assert sorted(st for _, st in _states(s["id"])) == ["captured", "released"]
    _consistent(s["id"])


async def test_partial_shoot_failure_refunds_only_failed_images(client):
    h = await signup(client, f"cs-part-{uuid.uuid4().hex[:6]}@example.com")
    sid = await _queued_shoot(client, h, n=3)
    a, b, c = _output_ids(sid)
    with sync_session() as db:
        db.execute(text("UPDATE shoots SET status='processing' WHERE id=:id"), {"id": sid})
        db.execute(text("UPDATE outputs SET status='ready' WHERE id=:id"), {"id": a})
        db.execute(text("UPDATE outputs SET status='generating' WHERE id IN (:b, :c)"), {"b": b, "c": c})
    pipeline.fail_shoot(uuid.UUID(sid), "spend cap reached")
    assert _states(sid) == [("ready", "held"), ("failed", "released"), ("failed", "released")]
    assert await _balance(client, h) == 19  # the ready image stays reserved until kept or finalised
    _consistent(sid)


async def test_shoot_with_no_image_returns_everything(client):
    h = await signup(client, f"cs-none-{uuid.uuid4().hex[:6]}@example.com")
    sid = await _queued_shoot(client, h, n=2)
    with sync_session() as db:
        db.execute(text("UPDATE shoots SET status='processing' WHERE id=:id"), {"id": sid})
        db.execute(text("UPDATE outputs SET status='generating' WHERE shoot_id=:id"), {"id": sid})
    for oid in _output_ids(sid):
        pipeline.fail_output(oid, "boom")
    assert pipeline.finish_shoot(uuid.UUID(sid)) == "failed"
    assert await _balance(client, h) == 20
    assert all(st == "released" for _, st in _states(sid))
    _consistent(sid)


async def test_keep_after_refund_reserves_again_or_refuses(client):
    """A failed image whose credit went back and that later became usable (rescore) can be kept only by
    reserving again; with no balance left the keep is refused and nothing changes."""
    h = await signup(client, f"cs-rekeep-{uuid.uuid4().hex[:6]}@example.com")
    s = await _done_shoot(client, h, n=2)
    oid = s["outputs"][0]["id"]
    with sync_session() as db:
        db.execute(text("UPDATE outputs SET status='failed' WHERE id=:id"), {"id": oid})
        output_credits.release_failed(db, uuid.UUID(oid))
        db.execute(text("UPDATE outputs SET status='ready' WHERE id=:id"), {"id": oid})  # rescored usable
    assert await _balance(client, h) == 19
    _consistent(s["id"])

    with sync_session() as db:
        ws = db.execute(text("SELECT workspace_id FROM shoots WHERE id=:id"), {"id": s["id"]}).scalar_one()
    _adjust(ws, -19)  # spend everything else
    r = await client.post(f"/v1/shoots/{s['id']}/outputs/{oid}/keep", headers=h)
    assert r.status_code == 402 and r.json()["error"]["code"] == "insufficient_credits"
    assert _states(s["id"])[0] == ("ready", "released")
    _consistent(s["id"])

    _adjust(ws, 5)
    r = await client.post(f"/v1/shoots/{s['id']}/outputs/{oid}/keep", headers=h)
    assert r.status_code == 200, r.text
    assert _states(s["id"])[0] == ("ready", "captured")
    assert await _balance(client, h) == 4
    _consistent(s["id"])


async def test_sweeper_refunds_each_lost_image_once_after_max_reclaims(client):
    """An image whose worker died more than MAX_LEASE_RECLAIMS times is failed by the sweeper; its credit comes back
    once, however often the sweeper runs. (Before that it is handed back, see test_outbox_leases.)"""
    from app.workers.tasks import sweep

    h = await signup(client, f"cs-sweep-{uuid.uuid4().hex[:6]}@example.com")
    sid = await _queued_shoot(client, h, n=2)
    with sync_session() as db:
        db.execute(
            text(
                "UPDATE outputs SET status='generating', lease_expires_at = now() - interval '1 minute', "
                "generation_meta = jsonb_build_object('lease_reclaims', CAST(:n AS int)) WHERE shoot_id=:id"
            ),
            {"id": sid, "n": pipeline.MAX_LEASE_RECLAIMS},
        )
    sweep()
    sweep()
    assert await _balance(client, h) == 20
    assert _states(sid) == [("failed", "released"), ("failed", "released")]
    _consistent(sid)
