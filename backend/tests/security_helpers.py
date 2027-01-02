"""Signing in with 2FA, and raw looks at the database, for the account security tests."""

import importlib.util
import os
import uuid
from contextlib import contextmanager

import pyotp
from sqlalchemy import text

from alembic.migration import MigrationContext
from alembic.operations import Operations
from app.db.session import sync_engine, sync_session

PASSWORD = "password123"
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def sql(query: str, **params):
    with sync_session() as db:
        result = db.execute(text(query), params)
        return [dict(r._mapping) for r in result] if result.returns_rows else result.rowcount


def one(query: str, **params):
    return next(iter(sql(query, **params)[0].values()))


def fresh_email(prefix="person") -> str:
    return f"{prefix}-{uuid.uuid4().hex[:10]}@example.com"


async def register(client, email=None) -> dict:
    email = email or fresh_email()
    r = await client.post("/v1/auth/signup", json={"email": email, "password": PASSWORD, "brand_name": "Brand"})
    assert r.status_code == 201, r.text
    return {"email": email, "id": str(one("SELECT id FROM users WHERE email = :e", e=email)),
            "headers": bearer(r), "cookie": r.cookies.get("dc_refresh")}


def bearer(response) -> dict:
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def code(secret: str, user_id=None) -> str:
    """The current code. Codes work once, so the record of the last one is cleared instead of waiting 30 seconds."""
    if user_id:
        sql("UPDATE user_two_factor SET last_step = 0 WHERE user_id = :u", u=str(user_id))
    return pyotp.TOTP(secret).now()


async def enroll(client, challenge: str, area="/v1/admin/auth"):
    setup = await client.post(f"{area}/2fa/enroll", json={"challenge": challenge})
    assert setup.status_code == 200, setup.text
    secret = setup.json()["secret"]
    done = await client.post(f"{area}/2fa/enroll/confirm", json={"challenge": challenge, "code": code(secret)})
    assert done.status_code == 200, done.text
    return secret, done


async def admin_login(client, email: str, password: str = PASSWORD) -> dict:
    """First login of an administrator: password, then setting up the authenticator."""
    r = await client.post("/v1/admin/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200 and r.json()["two_factor"] == "enroll", r.text
    secret, done = await enroll(client, r.json()["challenge"])
    return {"headers": bearer(done), "secret": secret, "recovery_codes": done.json()["recovery_codes"]}


async def make_admin(client, *permissions: str, role="admin") -> dict:
    """An administrator who holds exactly `permissions` when some are given, otherwise the defaults."""
    from app.security.permissions import CONFIGURABLE

    person = await register(client, fresh_email(role.replace("_", "-")))
    sql("UPDATE users SET site_role = :r WHERE id = :u", r=role, u=person["id"])
    for key in CONFIGURABLE if permissions else ():
        sql("INSERT INTO admin_permission_overrides (user_id, permission, allowed) VALUES (:u, :p, :a)",
            u=person["id"], p=key, a=key in permissions)
    return {**person, **await admin_login(client, person["email"]), "customer": person["headers"]}


def _migration():
    spec = importlib.util.spec_from_file_location("m0039", os.path.join(HERE, "alembic", "versions", "0039_admin_security.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@contextmanager
def login_tables():
    """For tests that go back to an older schema to check another feature: nobody can log in without migration 0039
    (it is applied before its code is deployed), so its tables are added on top of the old schema for a while."""
    def run(step: str) -> None:
        with sync_engine.begin() as conn, Operations.context(MigrationContext.configure(conn)):
            getattr(_migration(), step)()

    run("upgrade")
    try:
        yield
    finally:
        run("downgrade")
