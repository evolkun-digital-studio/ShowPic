"""Admin bootstrap identity, transaction and authorization regressions; disposable local DB only."""
from concurrent.futures import ThreadPoolExecutor
import uuid

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError

from app.core.security import verify_password
from app.db.models import User
from app.db.session import sync_session
from app.scripts.create_admin import BootstrapError, bootstrap_admin
from tests.conftest import signup


def address():
    return f"bootstrap-{uuid.uuid4().hex}@example.com"


def counts(db):
    return tuple(db.execute(text("SELECT (SELECT count(*) FROM workspaces),"
                                 "(SELECT count(*) FROM members),(SELECT count(*) FROM credit_ledger),"
                                 "(SELECT count(*) FROM workspace_balances),(SELECT count(*) FROM shoots)")).one())


def test_create_and_repeat_preserve_identity_password_and_customer_data():
    email = address()
    with sync_session() as db:
        before = counts(db)
        first = bootstrap_admin(db, email=email.upper(), password="initial-test-secret", name="Evolkun Admin")
        original_hash = db.get(User, first.user_id).password_hash
        assert original_hash != "initial-test-secret" and verify_password("initial-test-secret", original_hash)
    with sync_session() as db:
        again = bootstrap_admin(db, email=email, password="different-test-secret", name="Do not overwrite")
        user = db.get(User, first.user_id)
        assert first.created and not again.created and first.user_id == again.user_id
        assert user.name == "Evolkun Admin" and user.site_role == "admin"
        assert user.password_hash == original_hash
        assert db.scalar(select(func.count()).select_from(User).where(User.email == email)) == 1
        assert counts(db) == before


@pytest.mark.asyncio(loop_scope="session")
async def test_promote_preserves_existing_password_profile_workspace_and_credits(client):
    email = address()
    h = await signup(client, email)
    identity = (await client.get("/v1/auth/me", headers=h)).json()
    balance = (await client.get("/v1/credits", headers=h)).json()
    with sync_session() as db:
        user = db.get(User, uuid.UUID(identity["user_id"]))
        old_hash, old_name, old_created = user.password_hash, user.name, user.created_at
        before = counts(db)
    with pytest.raises(BootstrapError, match="authorize promotion"):
        with sync_session() as db:
            bootstrap_admin(db, email=email, password="different-test-secret")
    with sync_session() as db:
        result = bootstrap_admin(db, email=email, password="different-test-secret", name="Not overwritten",
                                 promote_existing=True)
        user = db.get(User, result.user_id)
        assert result.promoted and not result.password_reset
        assert user.password_hash == old_hash and user.name == old_name and user.created_at == old_created
        assert counts(db) == before
    assert (await client.get("/v1/auth/me", headers=h)).json() == identity
    assert (await client.get("/v1/credits", headers=h)).json() == balance
    assert (await client.post("/v1/admin/auth/login", json={"email": email, "password": "password123"})).status_code == 200
    assert (await client.post("/v1/admin/auth/login", json={"email": email, "password": "different-test-secret"})).status_code == 401


def test_concurrent_bootstraps_create_one_account():
    email = address()

    def run(_):
        with sync_session() as db:
            return bootstrap_admin(db, email=email, password="initial-test-secret", name="Admin")

    with ThreadPoolExecutor(6) as pool:
        results = list(pool.map(run, range(6)))
    assert sum(r.created for r in results) == 1 and len({r.user_id for r in results}) == 1
    with sync_session() as db:
        assert db.scalar(select(func.count()).select_from(User).where(User.email == email)) == 1


@pytest.mark.parametrize("password", [None, "short", "x" * 73, "界" * 25])
def test_invalid_initial_password_cannot_create_an_account(password):
    email = address()
    with pytest.raises(BootstrapError, match="12 to 72"):
        with sync_session() as db:
            bootstrap_admin(db, email=email, password=password)
    with sync_session() as db:
        assert db.scalar(select(User.id).where(User.email == email)) is None


def test_existing_admin_requires_no_password_and_rollbacks_are_atomic():
    email = address()
    with pytest.raises(RuntimeError, match="abort"):
        with sync_session() as db:
            bootstrap_admin(db, email=email, password="initial-test-secret")
            raise RuntimeError("abort")
    with sync_session() as db:
        assert db.scalar(select(User.id).where(User.email == email)) is None
        first = bootstrap_admin(db, email=email, password="initial-test-secret")
    with sync_session() as db:
        assert bootstrap_admin(db, email=email).user_id == first.user_id


def test_explicit_reset_is_the_only_way_to_replace_existing_password():
    email = address()
    with sync_session() as db:
        first = bootstrap_admin(db, email=email, password="initial-test-secret")
    with sync_session() as db:
        result = bootstrap_admin(db, email=email, password="explicit-new-secret", reset_existing_password=True)
        assert result.password_reset and verify_password("explicit-new-secret", db.get(User, first.user_id).password_hash)


def test_ambiguous_case_insensitive_duplicates_are_refused():
    email = address()
    from app.core.security import hash_password
    # Since migration 0039 the database itself refuses them, so the bootstrap never has to choose between two accounts
    with pytest.raises(IntegrityError, match="uq_users_email_normalized"):
        with sync_session() as db:
            db.add_all([User(email=email, password_hash=hash_password("initial-test-secret")),
                        User(email=email.upper(), password_hash=hash_password("other-initial-secret"))])


# Used before there is a session: the password, the 2FA challenge or the invitation token is what they check
PUBLIC = {f"/v1/admin/auth/{path}" for path in ("login", "2fa/verify", "2fa/enroll", "2fa/enroll/confirm", "invitations/accept")}


@pytest.mark.asyncio(loop_scope="session")
async def test_every_existing_admin_operation_rejects_a_normal_user(client):
    from app.main import app
    from fastapi.routing import APIRoute
    h = await signup(client, address())
    checked = 0
    for route in app.routes:
        if not isinstance(route, APIRoute) or not route.path.startswith("/v1/admin/") or route.path in PUBLIC:
            continue
        path = route.path
        for param in route.param_convertors:
            value = "apparel" if param == "slot" else "garage" if param == "entry_id" else str(uuid.UUID(int=0))
            path = path.replace("{" + param + "}", value)
        for method in route.methods:
            if method in {"HEAD", "OPTIONS"}:
                continue
            response = await client.request(method, path, headers=h)
            assert response.status_code == 403, (method, route.path, response.status_code)
            checked += 1
    assert checked >= 20
