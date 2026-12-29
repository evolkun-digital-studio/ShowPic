"""Site administration requires its own token and a current database role."""

import uuid

import pytest

from app.core.config import settings
from app.db.models import User
from app.db.session import sync_session
from tests.conftest import admin_from_user, signup

pytestmark = pytest.mark.asyncio(loop_scope="session")


async def test_admin_login_role_and_token_separation(client, monkeypatch):
    monkeypatch.setattr(settings, "site_admin_user_ids", "")
    email = f"auth-{uuid.uuid4().hex[:8]}@example.com"
    website = await signup(client, email)
    credentials = {"email": email, "password": "password123"}

    assert (await client.post("/v1/admin/auth/login", json=credentials)).status_code == 401
    assert (await client.get("/v1/admin/auth/me", headers=website)).status_code == 403
    assert (await client.get("/v1/admin/style-library/schema", headers=website)).status_code == 403

    admin = await admin_from_user(client, website)
    assert (await client.get("/v1/admin/auth/me", headers=admin)).json()["role"] == "admin"
    assert (await client.get("/v1/admin/style-library/schema", headers=admin)).status_code == 200
    assert (await client.get("/v1/auth/me", headers=admin)).status_code == 403
    assert (await client.get("/v1/admin/style-library/schema", headers=website)).status_code == 403

    with sync_session() as db:
        db.get(User, uuid.UUID((await client.get("/v1/auth/me", headers=website)).json()["user_id"])).site_role = "user"
    assert (await client.get("/v1/admin/auth/me", headers=admin)).status_code == 403
    assert (await client.get("/v1/admin/style-library/schema", headers=admin)).status_code == 403
