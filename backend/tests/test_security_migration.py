"""Migration 0039 on a database with data from before it, the Super Admin command and the startup checks."""

import os
import uuid

import pytest
from sqlalchemy import inspect

from alembic import command
from alembic.config import Config
from app.core.config import settings
from app.db.session import async_engine, sync_engine
from app.scripts import super_admin
from app.security import startup
from tests.fixtures import HERE
from tests.security_helpers import PASSWORD, admin_login, fresh_email, one, register, sql

pytestmark = pytest.mark.asyncio(loop_scope="session")


def config():
    cfg = Config(os.path.join(HERE, "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(HERE, "alembic"))
    return cfg


async def dispose():
    await async_engine.dispose()
    sync_engine.dispose()


async def test_existing_accounts_keep_everything_and_nobody_is_promoted(client):
    person, admin = await register(client), await register(client)
    sql("UPDATE users SET site_role = 'admin' WHERE id = :u", u=admin["id"])
    keep = ("SELECT id, email, password_hash, name, site_role, created_at FROM users ORDER BY id",
            "SELECT id, amount, type FROM credit_ledger ORDER BY id", "SELECT user_id, workspace_id, role FROM members ORDER BY 1, 2")
    sql("UPDATE users SET site_role = 'admin' WHERE site_role = 'super_admin'")
    before = [sql(q) for q in keep]
    command.downgrade(config(), "0038")
    try:
        assert "user_sessions" not in inspect(sync_engine).get_table_names()
        assert [sql(q) for q in keep] == before
    finally:
        command.upgrade(config(), "head")
        await dispose()
    assert [sql(q) for q in keep] == before
    assert one("SELECT count(*) FROM users WHERE site_role = 'super_admin'") == 0
    assert sql("SELECT DISTINCT account_status, permissions_revision FROM users") == [{"account_status": "active", "permissions_revision": 0}]
    assert (await client.get("/v1/auth/me", headers=person["headers"])).status_code == 401  # everyone logs in once more
    r = await client.post("/v1/auth/login", json={"email": person["email"], "password": PASSWORD})
    assert r.status_code == 200 and r.json()["access_token"]
    assert (await admin_login(client, admin["email"]))["headers"]


async def test_duplicate_emails_stop_the_migration_before_it_changes_anything(client):
    email = fresh_email("twice")
    command.downgrade(config(), "0038")
    ids = [uuid.uuid4(), uuid.uuid4()]
    try:
        for i, address in zip(ids, (email, email.upper()), strict=True):
            sql("INSERT INTO users (id, email, password_hash, locale) VALUES (:i, :e, 'x', 'en')", i=i, e=address)
        with pytest.raises(Exception, match="more than one account"):
            command.upgrade(config(), "head")
        assert one("SELECT version_num FROM alembic_version") == "0038"
        assert "user_sessions" not in inspect(sync_engine).get_table_names()
        assert one("SELECT count(*) FROM users WHERE lower(email) = :e", e=email) == 2  # left for a person to decide
    finally:
        sql("DELETE FROM users WHERE id = ANY(:i)", i=ids)
        command.upgrade(config(), "head")
        await dispose()


async def test_every_security_table_is_closed_to_the_data_api():
    tables = ("user_sessions", "login_challenges", "login_events", "admin_permission_overrides", "admin_invitations", "account_restrictions",
              "email_blacklist", "user_two_factor", "two_factor_recovery_codes", "security_events", "security_settings",
              "security_notifications", "audit_log", "users")
    closed = sql("SELECT relname FROM pg_class WHERE relname = ANY(:t) AND relkind = 'r' AND relrowsecurity", t=list(tables))
    assert {r["relname"] for r in closed} == set(tables)
    assert sql("SELECT tablename FROM pg_policies WHERE tablename = ANY(:t)", t=list(tables)) == []


async def test_models_and_migrations_agree():
    from alembic.autogenerate import compare_metadata
    from alembic.migration import MigrationContext
    from app.db.models import Base

    mine = {"user_sessions", "login_challenges", "login_events", "admin_permission_overrides", "admin_invitations", "account_restrictions",
            "email_blacklist", "user_two_factor", "two_factor_recovery_codes", "security_events", "security_settings", "security_notifications"}
    with sync_engine.connect() as conn:
        differences = compare_metadata(MigrationContext.configure(conn), Base.metadata)
    found = [d for d in differences if isinstance(d, tuple) and d[0] in ("add_table", "add_column", "remove_column")
             and (getattr(d[1], "name", None) in mine or (len(d) > 2 and d[2] in mine | {"users", "audit_log"}))]
    assert found == []


async def test_super_admin_command(client, monkeypatch, capsys):
    person = await register(client)
    monkeypatch.setattr("builtins.input", lambda _: "someone-else@example.com")
    with pytest.raises(SystemExit):
        super_admin.main(["promote", person["email"]])
    assert one("SELECT site_role FROM users WHERE id = :u", u=person["id"]) == "user"
    with pytest.raises(SystemExit):
        super_admin.main(["promote", fresh_email(), "--yes"])
    monkeypatch.setattr("builtins.input", lambda _: person["email"].upper())
    super_admin.main(["promote", person["email"]])
    assert one("SELECT site_role FROM users WHERE id = :u", u=person["id"]) == "super_admin"
    assert one("SELECT reason FROM audit_log WHERE action = 'role_changed' AND entity_id = :u", u=person["id"]) == "server command"
    first = await admin_login(client, person["email"])
    super_admin.main(["reset-2fa", person["email"], "--yes"])
    assert (await client.get("/v1/admin/auth/me", headers=first["headers"])).status_code == 401
    assert (await admin_login(client, person["email"]))["secret"] != first["secret"]
    super_admin.main(["list"])
    assert person["email"] in capsys.readouterr().out


async def test_environment_allow_list_no_longer_opens_the_admin_panel(client, monkeypatch):
    person = await register(client)
    monkeypatch.setattr(settings, "site_admin_user_ids", person["id"])
    r = await client.post("/v1/admin/auth/login", json={"email": person["email"], "password": PASSWORD})
    assert r.status_code == 401
    assert (await client.get("/v1/admin/blogs", headers=person["headers"])).status_code == 403


async def test_production_refuses_weak_secrets(monkeypatch):
    monkeypatch.setattr(settings, "environment", "production")
    monkeypatch.setattr(settings, "jwt_secret", "short")
    monkeypatch.setattr(settings, "two_factor_keys", "")
    with pytest.raises(RuntimeError, match="JWT_SECRET.*TWO_FACTOR_KEYS"):
        startup.check_configuration()
    monkeypatch.setattr(settings, "jwt_secret", "x" * 32)
    monkeypatch.setattr(settings, "two_factor_keys", "set")
    startup.check_configuration()
