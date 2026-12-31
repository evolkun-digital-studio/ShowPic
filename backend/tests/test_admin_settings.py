"""Admin self-learning settings use real transactions in a disposable test database; no provider calls."""

import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.exc import OperationalError

from app.db.models import AuditLog, LearningSettings
from app.db.session import sync_session
from app.modules.admin import settings as settings_api
from tests.conftest import admin_headers, signup

PATH = "/v1/admin/settings/self-learning"


@pytest.fixture(autouse=True)
def reset_setting(database):
    with sync_session() as db:
        row = db.get(LearningSettings, 1)
        row.enabled, row.revision, row.updated_at = False, 1, None


@pytest.mark.asyncio(loop_scope="session")
async def test_default_saved_switch_is_off_and_admin_only(client):
    assert (await client.get(PATH)).status_code == 401
    website = await signup(client, f"settings-customer-{uuid.uuid4().hex[:8]}@example.com")
    assert (await client.get(PATH, headers=website)).status_code == 403
    assert (await client.patch(PATH, headers=website, json={"enabled": True, "expected_revision": 1})).status_code == 403
    response = await client.get(PATH, headers=await admin_headers(client))
    assert response.status_code == 200
    assert response.json() == {
        "enabled": False, "revision": 1, "updated_at": None, "status": "off",
        "status_reason": "New shoots use standard generation.",
    }


@pytest.mark.asyncio(loop_scope="session")
async def test_enable_persists_audits_and_does_not_claim_training_is_running(client):
    headers = await admin_headers(client)
    response = await client.patch(PATH, headers=headers, json={"enabled": True, "expected_revision": 1})
    assert response.status_code == 200, response.text
    state = response.json()
    assert state["enabled"] is True and state["revision"] == 2 and state["updated_at"]
    assert state["status"] == "unavailable" and "report in" in state["status_reason"]
    assert (await client.get(PATH, headers=headers)).json() == state
    with sync_session() as db:
        row = db.get(LearningSettings, 1)
        assert row.enabled is True and row.revision == 2
        audit = db.scalar(select(AuditLog).where(AuditLog.action == "self_learning_on").order_by(AuditLog.created_at.desc()))
        assert audit.actor_id and audit.entity == "learning_settings"
        assert audit.before == {"enabled": False, "revision": 1}
        assert audit.after == {"enabled": True, "revision": 2}
    response = await client.patch(PATH, headers=headers, json={"enabled": False, "expected_revision": 2})
    assert response.status_code == 200 and response.json()["status"] == "off"
    assert (await client.get(PATH, headers=headers)).json()["revision"] == 3


@pytest.mark.asyncio(loop_scope="session")
async def test_stale_edit_is_rejected_and_same_value_is_idempotent(client):
    headers = await admin_headers(client)
    same = await client.patch(PATH, headers=headers, json={"enabled": False, "expected_revision": 1})
    assert same.status_code == 200 and same.json()["revision"] == 1
    assert (await client.patch(PATH, headers=headers, json={"enabled": True, "expected_revision": 1})).status_code == 200
    stale = await client.patch(PATH, headers=headers, json={"enabled": False, "expected_revision": 1})
    assert stale.status_code == 409 and stale.json()["error"]["code"] == "stale_revision"
    assert (await client.get(PATH, headers=headers)).json()["enabled"] is True


@pytest.mark.parametrize("body", [
    {"enabled": "false", "expected_revision": 1},
    {"enabled": 1, "expected_revision": 1},
    {"enabled": True, "expected_revision": True},
    {"enabled": True, "expected_revision": "1"},
    {"enabled": True, "expected_revision": 0},
    {"enabled": True, "expected_revision": 1, "status": "active"},
])
@pytest.mark.asyncio(loop_scope="session")
async def test_setting_rejects_coercion_and_unknown_fields(client, body):
    headers = await admin_headers(client)
    assert (await client.patch(PATH, headers=headers, json=body)).status_code == 422
    assert (await client.get(PATH, headers=headers)).json()["revision"] == 1


@pytest.mark.asyncio(loop_scope="session")
async def test_missing_migration_is_explicit_and_never_fakes_a_saved_value(client, monkeypatch):
    headers = await admin_headers(client)

    async def unavailable(*args, **kwargs):
        raise OperationalError("SELECT learning_settings", {}, RuntimeError("missing table"))

    monkeypatch.setattr(settings_api, "read_setting", unavailable)
    response = await client.get(PATH, headers=headers)
    assert response.status_code == 200
    assert response.json()["enabled"] is None and response.json()["status"] == "unavailable"
    response = await client.patch(PATH, headers=headers, json={"enabled": True, "expected_revision": 1})
    assert response.status_code == 503 and response.json()["error"]["code"] == "learning_unavailable"


@pytest.mark.asyncio(loop_scope="session")
async def test_failed_audit_commit_rolls_back_the_setting(client, monkeypatch):
    headers = await admin_headers(client)
    from sqlalchemy.ext.asyncio import AsyncSession

    async def failed_commit(self):
        await self.flush()  # both the setting and audit were written inside the transaction
        raise OperationalError("COMMIT", {}, RuntimeError("simulated failure"))

    monkeypatch.setattr(AsyncSession, "commit", failed_commit)
    response = await client.patch(PATH, headers=headers, json={"enabled": True, "expected_revision": 1})
    assert response.status_code == 503
    with sync_session() as db:
        setting = db.get(LearningSettings, 1)
        assert setting.enabled is False and setting.revision == 1
