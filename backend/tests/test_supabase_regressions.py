"""Transaction release and lease-loss boundaries; real Postgres and object storage, mock AI only."""
import uuid
from unittest import mock

import pytest
from sqlalchemy import select, text, update

from app.core import storage
from app.db.models import Output, OutputAttempt, Workspace
from app.db.session import SyncSessionLocal, sync_session
from app.workers import pipeline
from tests.conftest import signup
from tests.test_outbox_leases import _pending_output

@pytest.mark.parametrize("mutation", ["dirty", "new", "deleted"])
def test_release_refuses_uncommitted_writes(mutation):
    with sync_session() as seed:
        ws = Workspace(name="release-original")
        seed.add(ws)
        seed.flush()
        wid = ws.id
    with SyncSessionLocal() as db:
        row = db.get(Workspace, wid)
        if mutation == "dirty":
            row.name = "must-not-commit"
        elif mutation == "new":
            db.add(Workspace(name="must-not-commit"))
        else:
            db.delete(row)
        with pytest.raises(RuntimeError, match="pending writes"):
            pipeline.release_connection(db)
        db.rollback()
    with sync_session() as check:
        assert check.get(Workspace, wid).name == "release-original"


def test_release_returns_connection_without_overwriting_concurrent_update():
    with sync_session() as seed:
        ws = Workspace(name="before-release")
        seed.add(ws)
        seed.flush()
        wid = ws.id
    with SyncSessionLocal() as db:
        row = db.get(Workspace, wid)
        pipeline.release_connection(db)
        assert not db.in_transaction()
        assert row.name == "before-release"  # retained snapshot, no implicit reload
        with sync_session() as other:
            other.execute(update(Workspace).where(Workspace.id == wid).values(name="concurrent-update"))
        row.plan = "pro"  # write one column from a retained snapshot; do not clobber the other writer
        db.commit()
    with sync_session() as check:
        assert check.get(Workspace, wid).name == "concurrent-update"
        assert check.get(Workspace, wid).plan == "pro"


@pytest.mark.asyncio(loop_scope="session")
async def test_lost_lease_during_upload_deletes_only_losing_objects(client, monkeypatch):
    h = await signup(client, f"orphan-{uuid.uuid4().hex[:8]}@example.com")
    sid, oid = await _pending_output(client, h)
    sid = uuid.UUID(sid)
    with sync_session() as db:
        owner = pipeline.claim_output(db, oid)
        ws = db.get(Output, oid).workspace_id
    # Speed only this lifecycle test's QA: actual model inference is checked independently.
    from app.ai import imaging
    monkeypatch.setattr(imaging, "output_Apparel_mask", lambda img, cat: (imaging.Apparel_mask(img), "fallback"))
    prefix = f"ws/{ws}/"
    winner_key = storage.output_key(ws, sid, 0)
    storage.put_bytes(winner_key, b"new owner's file")
    before = {k for k, _ in storage.list_keys(prefix)}
    real_put = storage.put_bytes
    owner2 = uuid.uuid4()
    uploads = []

    def steal_lease(key, data, content_type="image/png"):
        real_put(key, data, content_type)
        uploads.append(key)
        if "/outputs/" in key:
            with sync_session() as db:
                db.execute(text("UPDATE outputs SET claim_owner=:owner,image_key=:key WHERE id=:id"),
                           {"owner": owner2, "key": winner_key, "id": oid})

    monkeypatch.setattr(storage, "put_bytes", steal_lease)
    assert pipeline.generate_output(sid, oid, lease_owner=owner) == "discarded"
    assert len(uploads) >= 3  # preview, display, full-resolution upload really happened
    assert {k for k, _ in storage.list_keys(prefix)} == before
    assert storage.get_bytes(winner_key) == b"new owner's file"
    with sync_session() as db:
        row = db.get(Output, oid)
        current_owner = db.scalar(text("SELECT claim_owner FROM outputs WHERE id=:id"), {"id": oid})
        assert current_owner == owner2 and row.image_key == winner_key and row.status == "generating"
        assert not db.scalars(select(OutputAttempt).where(OutputAttempt.output_id == oid)).all()


@pytest.mark.asyncio(loop_scope="session")
async def test_sse_releases_read_transaction_before_streaming(client):
    from app.modules.shoots import router
    from app.db.session import AsyncSessionLocal
    user = mock.Mock()
    request = mock.Mock()
    async with AsyncSessionLocal() as db:
        async def read(*args):
            await db.execute(text("SELECT 1"))
        with mock.patch.object(router, "get_shoot", side_effect=read):
            response = await router.shoot_events(uuid.uuid4(), request, user, db)
        assert response.media_type == "text/event-stream"
        assert not db.in_transaction()


@pytest.mark.asyncio(loop_scope="session")
async def test_moderation_release_never_commits_business_state(client, monkeypatch):
    from app.ai.tools import ShootIn
    from app.core.errors import AppError
    from app.core.security import CurrentUser, decode_token
    from app.db.session import AsyncSessionLocal
    from app.modules.shoots import router
    from tests.test_flow import ready_Apparel

    h = await signup(client, f"moderation-release-{uuid.uuid4().hex[:8]}@example.com")
    claims = decode_token(h["Authorization"][7:])
    user = CurrentUser(uuid.UUID(claims["sub"]), uuid.UUID(claims["ws"]), "owner")
    garment = await ready_Apparel(client, h)
    preset = next(p for p in (await client.get("/v1/presets", headers=h)).json() if p["slug"] == "studio-white")
    body = ShootIn.model_validate({"Apparel_id": garment["id"], "preset_id": preset["id"], "num_images": 1,
                                  "prompt_mode": "custom", "custom_prompt": "A sufficiently long custom scene"})
    with sync_session() as db:
        before = tuple(db.execute(text("SELECT (SELECT count(*) FROM shoots),(SELECT count(*) FROM credit_ledger),(SELECT count(*) FROM job_outbox)")).one())
    async with AsyncSessionLocal() as db:
        async def refuse(_):
            assert not db.in_transaction(), "moderation must run without a checked-out connection"
            raise AppError("prompt_blocked", "blocked for regression test", 422)
        monkeypatch.setattr(router, "_moderate_text", refuse)
        with pytest.raises(AppError, match="blocked for regression test"):
            await router.create_shoot(body, "moderation-release-0001", user, db)
    with sync_session() as db:
        after = tuple(db.execute(text("SELECT (SELECT count(*) FROM shoots),(SELECT count(*) FROM credit_ledger),(SELECT count(*) FROM job_outbox)")).one())
    assert after == before  # no shoot, hold or job was committed by the read-only release
