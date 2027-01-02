"""The code may be deployed before migration 0026. Shoot Option 1, redos and history have to work on a 0025 database;
only the model shoot itself may be missing. The upgrade and downgrade keep existing rows."""

import os
import uuid

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text

from app.ai import imaging
from app.core.config import settings
from app.db.session import async_engine, sync_engine, sync_session
from tests.conftest import signup
from tests.fixtures import HERE
from tests.security_helpers import PASSWORD, login_tables
from tests.test_reference_locked import FULL_FRONT, _apparel, _locked_shoot


@pytest.mark.asyncio(loop_scope="session")
async def test_option_1_works_on_the_old_schema_and_rows_survive(client, monkeypatch):
    monkeypatch.setattr(imaging, "output_Apparel_mask", lambda img, category: (imaging.Apparel_mask(img), "cloth_seg"))
    monkeypatch.setattr(settings, "qa_retry_threshold", 0.0)
    cfg = Config(os.path.join(HERE, "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(HERE, "alembic"))
    command.downgrade(cfg, "0025")
    await async_engine.dispose()
    sync_engine.dispose()
    try:
        with login_tables():
            email = f"old26-{uuid.uuid4().hex[:8]}@example.com"
            h = await signup(client, email)
            r = await _locked_shoot(client, h, await _apparel(client, h, "top"), FULL_FRONT)
            assert r.status_code == 201, r.text
            shoot = (await client.get(f"/v1/shoots/{r.json()['id']}", headers=h)).json()
            assert shoot["status"] == "done" and shoot["generation_mode"] == "REFERENCE_LOCKED"
            path = f"/v1/shoots/{shoot['id']}/outputs/{shoot['outputs'][0]['id']}"
            assert (await client.post(f"{path}/redo", headers=h, json={"reason": "colour"})).status_code == 200
            with sync_session() as db:
                before = db.scalar(text("SELECT count(*) FROM shoots"))
    finally:
        command.upgrade(cfg, "head")
        await async_engine.dispose()
        sync_engine.dispose()
    with sync_session() as db:
        assert db.scalar(text("SELECT count(*) FROM shoots")) == before
        assert db.scalar(text("SELECT generation_mode FROM shoots WHERE id = :i"), {"i": shoot["id"]}) is None
        assert db.scalar(text("SELECT count(*) FROM pg_class WHERE relname IN ('model_identities', "
                              "'model_identity_assets') AND relrowsecurity")) == 2  # fmt: skip
    # The session went with its table: log in again, as everyone does after the real deployment
    login = await client.post("/v1/auth/login", json={"email": email, "password": PASSWORD})
    h = {"Authorization": f"Bearer {login.json()['access_token']}"}
    assert (await client.get(f"/v1/shoots/{shoot['id']}", headers=h)).json()["status"] == "done"
