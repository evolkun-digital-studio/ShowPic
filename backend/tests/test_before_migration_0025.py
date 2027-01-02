"""The code may be deployed before migration 0025. Only the feedback card may be missing then: signing in, shoots,
redos, keeping and consent have to work on a 0024 database."""

import os
import uuid

import pytest
from alembic import command
from alembic.config import Config

from app.ai import imaging
from app.core.config import settings
from app.db.models import LearningSettings
from app.db.session import async_engine, sync_engine, sync_session
from tests.conftest import signup
from tests.fixtures import HERE
from tests.security_helpers import login_tables
from tests.test_generation_speed import provider_spy  # noqa: F401 (fixture)
from tests.test_reference_locked import FULL_FRONT, _apparel, _locked_shoot


@pytest.mark.asyncio(loop_scope="session")
async def test_everything_but_the_card_works_on_the_old_schema(client, provider_spy, monkeypatch):  # noqa: F811
    monkeypatch.setattr(imaging, "output_Apparel_mask", lambda img, category: (imaging.Apparel_mask(img), "cloth_seg"))
    monkeypatch.setattr(settings, "qa_retry_threshold", 0.0)
    cfg = Config(os.path.join(HERE, "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(HERE, "alembic"))
    with sync_session() as db:
        db.get(LearningSettings, 1).enabled = True
    command.downgrade(cfg, "0024")
    await async_engine.dispose()  # connections remember the columns of the newer schema
    sync_engine.dispose()
    try:
        with login_tables():
            h = await signup(client, f"old-{uuid.uuid4().hex[:8]}@example.com")
            assert (await client.patch("/v1/workspace/ml-consent", headers=h, json={"ml_consent": True})).status_code == 200
            assert (await client.get("/v1/auth/me", headers=h)).status_code == 200
            r = await _locked_shoot(client, h, await _apparel(client, h, "top"), FULL_FRONT)
            assert r.status_code == 201, r.text
            shoot = (await client.get(f"/v1/shoots/{r.json()['id']}", headers=h)).json()
            path = f"/v1/shoots/{shoot['id']}/outputs/{shoot['outputs'][0]['id']}"
            assert shoot["status"] == "done"
            assert (await client.post(f"{path}/redo", headers=h, json={"reason": "colour"})).status_code == 200
            shoot = (await client.get(f"/v1/shoots/{shoot['id']}", headers=h)).json()
            assert shoot["status"] == "done" and shoot["outputs"][0]["redo_count"] == 1
            assert "CORRECTIONS" not in provider_spy[-1].prompt  # the standard prompt, not a failure
            kept = await client.post(f"{path}/keep", headers=h)
            # The quality gate refuses the mock image; what matters is that this is its answer and not a server error
            assert kept.status_code == 409 and kept.json()["error"]["code"] == "qa_blocked", kept.text
            assert (await client.patch("/v1/workspace/ml-consent", headers=h, json={"ml_consent": False})).status_code == 200
    finally:
        command.upgrade(cfg, "head")
        await async_engine.dispose()
        sync_engine.dispose()
        with sync_session() as db:
            db.get(LearningSettings, 1).enabled = False
