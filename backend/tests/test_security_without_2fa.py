"""TWO_FACTOR_ENABLED=false (local testing): the password alone, and everything else stays as strict as before."""

import pytest

from app.core.config import settings
from app.security import startup
from tests.security_helpers import PASSWORD, bearer, fresh_email, make_admin, sql

pytestmark = pytest.mark.asyncio(loop_scope="session")


async def _login(client, email, password=PASSWORD):
    return await client.post("/v1/admin/auth/login", json={"email": email, "password": password})


async def test_password_alone_opens_the_panel_and_confirms_changes(client, monkeypatch):
    boss = await make_admin(client, role="super_admin")
    monkeypatch.setattr(settings, "two_factor_enabled", False)
    assert (await _login(client, boss["email"], "wrong-password")).status_code == 401
    answer = await _login(client, boss["email"])
    assert answer.status_code == 200 and "two_factor" not in answer.json()
    headers = bearer(answer)
    me = (await client.get("/v1/admin/auth/me", headers=headers)).json()
    assert me["role"] == "super_admin" and me["two_factor"] is False

    invite = {"email": fresh_email("new"), "name": None}
    sql("UPDATE user_sessions SET recent_auth_at = now() - interval '1 hour'")
    refused = await client.post("/v1/admin/admins/invitations", headers=headers, json=invite)
    assert refused.status_code == 403 and refused.json()["error"]["code"] == "step_up_required"
    wrong = await client.post("/v1/admin/auth/step-up", headers=headers, json={"password": "wrong-password"})
    assert wrong.status_code == 401
    assert (await client.post("/v1/admin/auth/step-up", headers=headers, json={"password": PASSWORD})).status_code == 200
    assert (await client.post("/v1/admin/admins/invitations", headers=headers, json=invite)).status_code in (200, 201)

    # Switched on again: a session without a code is worth nothing, and the login asks for one
    monkeypatch.setattr(settings, "two_factor_enabled", True)
    assert (await client.get("/v1/admin/auth/me", headers=headers)).status_code == 401
    assert (await _login(client, boss["email"])).json()["two_factor"] == "verify"


async def test_customers_still_cannot_enter_and_passwords_never_replace_a_code(client, monkeypatch):
    customer = fresh_email()
    await client.post("/v1/auth/signup", json={"email": customer, "password": PASSWORD, "brand_name": "B"})
    boss = await make_admin(client, role="super_admin")
    step_up = await client.post("/v1/admin/auth/step-up", headers=boss["headers"], json={"password": PASSWORD})
    assert step_up.status_code == 401
    monkeypatch.setattr(settings, "two_factor_enabled", False)
    assert (await _login(client, customer)).status_code == 401
    login = await client.post("/v1/auth/login", json={"email": customer, "password": PASSWORD})
    status = await client.get("/v1/account/2fa", headers=bearer(login))
    assert status.json()["available"] is False
    enrol = await client.post("/v1/account/2fa/enroll", headers=bearer(login), json={"password": PASSWORD})
    assert enrol.status_code == 409


async def test_production_refuses_to_start_without_it(monkeypatch):
    for name, value in {"environment": "production", "jwt_secret": "x" * 32, "two_factor_keys": "set"}.items():
        monkeypatch.setattr(settings, name, value)
    startup.check_configuration()
    monkeypatch.setattr(settings, "two_factor_enabled", False)
    with pytest.raises(RuntimeError, match="TWO_FACTOR_ENABLED"):
        startup.check_configuration()
