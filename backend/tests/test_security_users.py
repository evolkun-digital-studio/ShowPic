"""User management, restrictions, blacklist, security events, audit log and the maintenance job."""

import csv
import io
from datetime import UTC, datetime, timedelta

import pytest

from app.security import jobs
from app.security.accounts import may_generate
from tests.security_helpers import PASSWORD, bearer, fresh_email, make_admin, one, register, sql

pytestmark = pytest.mark.asyncio(loop_scope="session")
USERS = "/v1/admin/users"


async def status(client, admin, person, value, **extra):
    return await client.put(f"{USERS}/{person['id']}/status", headers=admin["headers"], json={"status": value, "reason": "testing", **extra})


async def me(client, person):
    return (await client.get("/v1/auth/me", headers=person["headers"])).status_code


async def login(client, person):
    return await client.post("/v1/auth/login", json={"email": person["email"], "password": PASSWORD})


def workspace(person):
    return one("SELECT workspace_id FROM members WHERE user_id = :u", u=person["id"])


def can_generate(person) -> bool:
    from app.db.session import sync_session

    with sync_session() as db:
        return may_generate(db, workspace(person))


# ---------------------------------------------------------------- directory
async def test_metrics_match_the_tables(client):
    admin, person = await make_admin(client), await register(client)
    await status(client, admin, person, "suspended")
    m = (await client.get(f"{USERS}/metrics", headers=admin["headers"])).json()
    assert m["total"] == one("SELECT count(*) FROM users")
    assert m["status_suspended"] == one("SELECT count(*) FROM users WHERE account_status = 'suspended'") >= 1
    assert m["status_active"] + m["status_restricted"] + m["status_suspended"] + m["status_blocked"] == m["total"]
    assert m["verified"] + m["unverified"] == m["total"] and m["registered_today"] >= 2 and m["open_sessions"] > 0


async def test_search_filters_sorting_and_pages(client):
    admin = await make_admin(client)
    tag = fresh_email("dir").split("@")[0]
    people = [await register(client, f"{tag}-{i}@example.com") for i in range(5)]
    await status(client, admin, people[0], "restricted", features=["downloads"])

    async def find(**params):
        r = await client.get(USERS, headers=admin["headers"], params={"q": tag, **params})
        assert r.status_code == 200, r.text
        return r.json()

    first, second = await find(size=2, sort="email", descending=False), await find(size=2, page=2, sort="email", descending=False)
    assert first["total"] == 5 and [u["email"] for u in first["items"] + second["items"]] == [p["email"] for p in people[:4]]
    assert (await find(status="restricted"))["total"] == 1 and (await find(role="admin"))["total"] == 0
    assert (await find(q=people[3]["id"]))["items"][0]["email"] == people[3]["email"]
    assert (await find(q="%"))["total"] == 0 and (await find(q="' OR 1=1 --"))["total"] == 0
    assert (await find(provider="google"))["total"] == 0 and (await find(two_factor=False))["total"] == 5
    today = datetime.now(UTC).date()
    assert (await find(registered_from=str(today)))["total"] == 5 and (await find(registered_to=str(today - timedelta(days=1))))["total"] == 0
    assert (await client.get(USERS, headers=admin["headers"], params={"sort": "password_hash"})).status_code == 422
    row = first["items"][0]
    assert row["credits"] == one("SELECT coalesce(sum(amount), 0) FROM credit_ledger WHERE workspace_id = :w", w=workspace(people[0]))
    assert not {"password_hash"} & set(row)


async def test_detail_shows_only_what_the_administrator_may_see(client):
    person = await register(client)
    full, narrow = await make_admin(client), await make_admin(client, "users.view")
    d = (await client.get(f"{USERS}/{person['id']}", headers=full["headers"])).json()
    assert d["email"] == person["email"] and d["credits"] is not None and "credits" in d["sections"] and "block" in d["actions"]
    for section in d["sections"]:
        r = await client.get(f"{USERS}/{person['id']}/{section}", headers=full["headers"])
        assert r.status_code == 200 and "total" in r.json(), (section, r.text)
        assert not any(x in r.text for x in ("refresh_hash", "password_hash", "email_hash"))
    d = (await client.get(f"{USERS}/{person['id']}", headers=narrow["headers"])).json()
    assert d["credits"] is None and d["plan"] is None and "generations" not in d and d["actions"] == []
    assert d["sections"] == ["logins", "restrictions"]
    for section in ("credits", "sessions", "security", "audit", "generations", "feedback"):
        assert (await client.get(f"{USERS}/{person['id']}/{section}", headers=narrow["headers"])).status_code == 403
    assert (await client.get(f"{USERS}/00000000-0000-0000-0000-000000000000", headers=full["headers"])).status_code == 404


async def test_export_is_filtered_safe_and_recorded(client):
    plain, admin = await make_admin(client), await make_admin(client, "users.view", "users.export")
    person = await register(client)
    sql("UPDATE users SET name = '=HYPERLINK(1)' WHERE id = :u", u=person["id"])
    params = {"q": person["email"]}
    assert (await client.get(f"{USERS}/export", headers=plain["headers"], params=params)).status_code == 403  # off by default
    r = await client.get(f"{USERS}/export", headers=admin["headers"], params=params)
    rows = list(csv.DictReader(io.StringIO(r.text)))
    assert len(rows) == 1 and rows[0]["email"] == person["email"] and rows[0]["name"].startswith("'=") and rows[0]["credits"] == ""
    assert one("SELECT count(*) FROM audit_log WHERE action = 'users_exported' AND actor_id = :u", u=admin["id"]) == 1


async def test_credit_adjustments_go_through_the_ledger(client):
    person, admin = await register(client), await make_admin(client, "users.view", "credits.view", "credits.adjust")
    url, h = f"{USERS}/{person['id']}/credits", admin["headers"]
    before = (await client.get("/v1/credits", headers=person["headers"])).json()["balance"]
    assert (await client.post(url, headers=h, json={"amount": 7, "reason": "goodwill"})).json() == {"balance": before + 7}
    assert (await client.get("/v1/credits", headers=person["headers"])).json()["balance"] == before + 7
    assert (await client.post(url, headers=h, json={"amount": -(before + 8), "reason": "too much"})).status_code == 409
    row = sql("SELECT amount, type FROM credit_ledger WHERE workspace_id = :w ORDER BY created_at DESC LIMIT 1", w=workspace(person))[0]
    assert row == {"amount": 7, "type": "adjust"}


# ---------------------------------------------------------------- restrictions
async def test_suspend_ends_sessions_and_reactivate_restores_access(client):
    admin, person = await make_admin(client), await register(client)
    await client.post("/v1/auth/refresh")
    assert (await status(client, admin, person, "suspended")).status_code == 200
    assert await me(client, person) == 401
    r = await client.post("/v1/auth/refresh", headers={"X-Requested-With": "drapecam", "Cookie": f"dc_refresh={person['cookie']}"})
    assert r.status_code == 401
    r = await login(client, person)
    assert r.status_code == 403 and r.json()["error"]["code"] == "account_unavailable" and "testing" not in r.text
    assert (await status(client, admin, person, "active")).status_code == 200
    assert (await login(client, person)).status_code == 200
    assert (await status(client, admin, person, "active")).status_code == 409
    history = (await client.get(f"{USERS}/{person['id']}/restrictions", headers=admin["headers"])).json()["items"]
    assert len(history) == 1 and history[0]["by"] == history[0]["ended_by"] == admin["email"] and history[0]["reason"] == "testing"


async def test_expiry_works_without_the_worker_and_is_tidied_by_it(client):
    admin, person = await make_admin(client), await register(client)
    until = (datetime.now(UTC) + timedelta(hours=1)).isoformat()
    assert (await status(client, admin, person, "suspended", expires_at=until)).status_code == 200
    past = (datetime.now(UTC) - timedelta(hours=1)).isoformat()
    assert (await status(client, admin, person, "suspended", expires_at=past)).status_code == 422
    assert (await status(client, admin, person, "suspended", expires_at="2030-01-01T00:00:00")).status_code == 422  # no zone
    assert (await status(client, admin, person, "blocked", expires_at=until)).status_code == 422
    sql("UPDATE users SET status_expires_at = now() - interval '1 second' WHERE id = :u", u=person["id"])
    assert (await login(client, person)).status_code == 200
    jobs.run()
    assert one("SELECT account_status FROM users WHERE id = :u", u=person["id"]) == "active"
    assert one("SELECT end_reason FROM account_restrictions WHERE user_id = :u", u=person["id"]) == "expired"


async def test_feature_restrictions_stop_exactly_those_features(client):
    admin, person = await make_admin(client), await register(client)
    sign = lambda: client.post("/v1/uploads/sign", headers=person["headers"], json={"files": [{"content_type": "image/jpeg", "size": 1000}]})  # noqa: E731
    shoot = lambda: client.post("/v1/shoots", headers=person["headers"], json={})  # noqa: E731
    assert (await status(client, admin, person, "restricted")).status_code == 422  # which features?
    assert (await status(client, admin, person, "restricted", features=["garment_uploads"])).status_code == 200
    assert await me(client, person) == 200 and (await sign()).json()["error"]["code"] == "feature_restricted"
    assert (await shoot()).status_code == 422 and can_generate(person)
    assert (await status(client, admin, person, "restricted", features=["image_generation"])).status_code == 200
    assert (await sign()).status_code == 200 and (await shoot()).json()["error"]["code"] == "feature_restricted"
    assert not can_generate(person)


async def test_queued_jobs_of_a_blocked_account_do_not_run_and_are_refunded(client, monkeypatch):
    from app.workers import tasks
    from tests.test_reference_locked import FULL_FRONT, _apparel, _locked_shoot

    admin, person = await make_admin(client), await register(client)
    before = (await client.get("/v1/credits", headers=person["headers"])).json()["balance"]
    garment = await _apparel(client, person["headers"], "top")
    monkeypatch.setattr(tasks.run_shoot, "delay", lambda *a, **k: None)
    monkeypatch.setattr(tasks.run_shoot, "apply_async", lambda *a, **k: None)
    monkeypatch.setattr("app.workers.outbox.dispatch_ready", lambda *a, **k: 0)
    r = await _locked_shoot(client, person["headers"], garment, FULL_FRONT)
    assert r.status_code == 201, r.text
    shoot, ws = r.json()["id"], workspace(person)
    held = one("SELECT coalesce(sum(amount), 0) FROM credit_ledger WHERE workspace_id = :w", w=ws)
    assert one("SELECT status FROM shoots WHERE id = :s", s=shoot) == "queued" and held < before
    assert (await status(client, admin, person, "blocked")).status_code == 200
    calls = one("SELECT count(*) FROM provider_calls")
    monkeypatch.undo()
    tasks.run_shoot.apply(args=[shoot])
    assert one("SELECT status FROM shoots WHERE id = :s", s=shoot) == "failed"
    assert one("SELECT count(*) FROM provider_calls") == calls  # nothing was generated
    assert one("SELECT coalesce(sum(amount), 0) FROM credit_ledger WHERE workspace_id = :w", w=ws) == before
    tasks.run_shoot.apply(args=[shoot])  # delivered twice
    assert one("SELECT coalesce(sum(amount), 0) FROM credit_ledger WHERE workspace_id = :w", w=ws) == before


async def test_each_action_has_its_own_permission(client):
    person, helper = await register(client), await make_admin(client, "users.view", "users.restrict", "users.suspend")
    assert (await status(client, helper, person, "blocked")).status_code == 403
    boss = await make_admin(client)
    assert (await status(client, boss, person, "blocked")).status_code == 200
    # lifting a block by replacing it with something milder needs the permission to reactivate
    assert (await status(client, helper, person, "restricted", features=["downloads"])).status_code == 403
    assert (await status(client, helper, person, "active")).status_code == 403
    sql("UPDATE user_sessions SET recent_auth_at = now() - interval '1 hour' WHERE user_id = :u", u=boss["id"])
    other = await register(client)
    assert (await status(client, boss, other, "blocked")).json()["error"]["code"] == "step_up_required"


# ---------------------------------------------------------------- blacklist
async def test_blacklist_covers_registration_login_and_sessions(client):
    admin, person = await make_admin(client), await register(client)
    url, h = "/v1/admin/blacklist", admin["headers"]
    r = await client.post(url, headers=h, json={"email": f" {person['email'].upper()} ", "reason": "fraud ring"})
    assert r.status_code == 201 and r.json()["email"] == person["email"] and r.json()["user_id"] == person["id"]
    assert await me(client, person) == 401 and (await login(client, person)).status_code == 403 and not can_generate(person)
    assert (await client.post(url, headers=h, json={"email": person["email"], "reason": "again"})).status_code == 409
    new = fresh_email("unwanted")
    entry = (await client.post(url, headers=h, json={"email": new, "reason": "known abuser"})).json()["id"]
    signup = await client.post("/v1/auth/signup", json={"email": new.upper(), "password": PASSWORD, "brand_name": "B"})
    assert signup.status_code >= 400 and "blacklist" not in signup.text.lower() and "abuser" not in signup.text
    assert one("SELECT count(*) FROM users WHERE email = :e", e=new) == 0
    assert (await client.post(f"{url}/{entry}/remove", headers=h, json={"reason": "mistake"})).status_code == 200
    assert (await client.post("/v1/auth/signup", json={"email": new, "password": PASSWORD, "brand_name": "B"})).status_code == 201
    active = (await client.get(url, headers=h, params={"q": new})).json()
    past = (await client.get(url, headers=h, params={"q": new, "history": True})).json()
    assert active["total"] == 0 and past["items"][0]["removal_reason"] == "mistake" and past["items"][0]["removed_by"] == admin["email"]


async def test_removing_from_the_blacklist_does_not_lift_a_block(client):
    admin, person = await make_admin(client), await register(client)
    await status(client, admin, person, "blocked")
    entry = (await client.post("/v1/admin/blacklist", headers=admin["headers"], json={"email": person["email"], "reason": "abuse"})).json()["id"]
    await client.post(f"/v1/admin/blacklist/{entry}/remove", headers=admin["headers"], json={"reason": "checked"})
    assert (await login(client, person)).status_code == 403


async def test_blacklist_entries_expire(client):
    admin, person = await make_admin(client), await register(client)
    until = (datetime.now(UTC) + timedelta(hours=1)).isoformat()
    body = {"email": person["email"], "reason": "cooling off", "expires_at": until}
    assert (await client.post("/v1/admin/blacklist", headers=admin["headers"], json=body)).status_code == 201
    sql("UPDATE email_blacklist SET expires_at = now() - interval '1 second' WHERE email = :e", e=person["email"])
    assert (await login(client, person)).status_code == 200
    assert (await client.post("/v1/admin/blacklist", headers=admin["headers"], json=body)).status_code == 201  # can be added again


async def test_password_reset_does_not_get_around_a_block(client, monkeypatch):
    from app.core import mailer

    sent = []
    monkeypatch.setattr(mailer, "configured", lambda: True)
    monkeypatch.setattr(mailer, "send", lambda to, subject, body: sent.append(to) or True)
    admin, person = await make_admin(client), await register(client)
    await client.post("/v1/admin/blacklist", headers=admin["headers"], json={"email": person["email"], "reason": "abuse"})
    await client.post("/v1/auth/password/forgot", json={"email": person["email"]})
    assert (await login(client, person)).status_code == 403


# ---------------------------------------------------------------- sessions, events, audit
async def test_administrators_end_customer_sessions(client):
    admin, person = await make_admin(client), await register(client)
    second = bearer(await login(client, person))
    found = (await client.get("/v1/admin/sessions", headers=admin["headers"], params={"q": person["email"]})).json()
    assert found["total"] == 2
    target = next(s["id"] for s in found["items"])
    assert (await client.post(f"/v1/admin/sessions/{target}/revoke", headers=admin["headers"], json={"reason": "stolen"})).json() == {"ended": 1}
    r = await client.post(f"{USERS}/{person['id']}/sessions/revoke", headers=admin["headers"], json={"reason": "stolen"})
    assert r.json() == {"ended": 1} and await me(client, person) == 401
    assert (await client.get("/v1/auth/me", headers=second)).status_code == 401
    colleague = await make_admin(client)
    r = await client.post(f"{USERS}/{colleague['id']}/sessions/revoke", headers=admin["headers"], json={"reason": "not allowed"})
    assert r.status_code == 403


async def test_security_events_are_reviewed(client):
    admin, person = await make_admin(client), await register(client)
    for _ in range(6):
        await client.post("/v1/auth/login", json={"email": person["email"], "password": "wrong-wrong"})
    url = "/v1/admin/security/events"
    found = (await client.get(url, headers=admin["headers"], params={"q": person["email"], "status": "open"})).json()
    event = found["items"][0]
    assert found["total"] == 1 and event["type"] == "failed_logins"
    change = lambda **body: client.patch(f"{url}/{event['id']}", headers=admin["headers"], json=body)  # noqa: E731
    assert (await change(status="under_review")).json()["status"] == "under_review"
    assert (await change(status="resolved")).status_code == 422
    r = (await change(status="false_positive", resolution="They forgot their password")).json()
    assert r["status"] == "false_positive" and r["reviewed_by"] == admin["email"]
    viewer = await make_admin(client, "security.view")
    assert (await client.patch(f"{url}/{event['id']}", headers=viewer["headers"], json={"status": "open"})).status_code == 403


async def test_audit_log_cannot_be_changed_and_hides_secrets(client):
    from sqlalchemy.exc import DBAPIError

    from app.db.session import sync_session
    from app.security.records import audit

    admin, person = await make_admin(client, "audit_logs.view", "audit_logs.export", "users.view", "users.suspend"), await register(client)
    await status(client, admin, person, "suspended")
    row = sql("SELECT * FROM audit_log WHERE action = 'user_suspend' AND entity_id = :u", u=person["id"])[0]
    assert str(row["actor_id"]) == admin["id"] and row["reason"] == "testing" and row["request_id"] and row["before"]["status"] == "active"
    for query in ("UPDATE audit_log SET reason = 'x' WHERE id = :i", "DELETE FROM audit_log WHERE id = :i"):
        with pytest.raises(DBAPIError):
            sql(query, i=row["id"])
    with pytest.raises(DBAPIError):
        sql("TRUNCATE audit_log")
    with sync_session() as db:
        audit(db, "redaction_test", "test", "1", after={"password": "hunter2", "nested": {"api_token": "abc"}, "fine": 1})
    found = (await client.get("/v1/admin/audit-logs", headers=admin["headers"], params={"action": "redaction_test"})).json()["items"][0]
    assert found["after"] == {"password": "[redacted]", "nested": {"api_token": "[redacted]"}, "fine": 1}
    mine = (await client.get("/v1/admin/audit-logs", headers=admin["headers"], params={"q": admin["email"], "entity_id": person["id"]})).json()
    assert mine["total"] == 1
    export = await client.get("/v1/admin/audit-logs/export", headers=admin["headers"], params={"action": "redaction_test"})
    assert export.status_code == 200 and "hunter2" not in export.text
    assert "user_suspend" in (await client.get("/v1/admin/audit-logs/actions", headers=admin["headers"])).json()


async def test_policy_is_for_super_admins_and_checks_its_values(client):
    boss, admin = await make_admin(client, role="super_admin"), await make_admin(client)
    url = "/v1/admin/security/settings"
    assert (await client.get(url, headers=admin["headers"])).status_code == 403
    now = (await client.get(url, headers=boss["headers"])).json()
    body = {k: v for k, v in now.items() if k not in ("revision", "updated_at")} | {"expected_revision": now["revision"]}
    assert (await client.put(url, headers=boss["headers"], json={**body, "admin_idle_minutes": 0})).status_code == 422
    r = await client.put(url, headers=boss["headers"], json={**body, "failed_login_alert": 6})
    assert r.status_code == 200 and r.json()["failed_login_alert"] == 6
    assert (await client.put(url, headers=boss["headers"], json=body)).status_code == 409
    await client.put(url, headers=boss["headers"], json={**body, "expected_revision": r.json()["revision"]})


# ---------------------------------------------------------------- mail and cleaning
async def test_security_mail_is_sent_once_retried_and_never_undoes_the_action(client, monkeypatch):
    from app.core import mailer

    sent, works = [], False

    def send(to, subject, body):
        if works:
            sent.append((to, subject, body))
        return works

    monkeypatch.setattr(mailer, "configured", lambda: True)
    monkeypatch.setattr(mailer, "send", send)
    admin, person = await make_admin(client), await register(client)
    sql("UPDATE security_notifications SET status = 'skipped' WHERE status = 'pending'")
    assert (await status(client, admin, person, "suspended")).status_code == 200
    jobs.run()
    row = lambda: sql("SELECT status, attempts, body FROM security_notifications WHERE email = :e", e=person["email"])[0]  # noqa: E731
    assert row()["status"] == "pending" and row()["attempts"] == 1 and await me(client, person) == 401
    jobs.run()
    assert row()["attempts"] == 1  # waits before the next try
    sql("UPDATE security_notifications SET created_at = now() - interval '5 minutes' WHERE email = :e", e=person["email"])
    works = True
    jobs.run()
    jobs.run()
    assert len([s for s in sent if s[0] == person["email"]]) == 1 and row()["status"] == "sent" and row()["body"] == ""
    assert "testing" not in str(sent)  # the internal reason stays internal


async def test_old_security_records_are_removed_but_not_the_audit_log(client):
    from app.core.redis import sync_redis

    person = await register(client)
    sql("UPDATE user_sessions SET expires_at = now() - interval '91 days' WHERE user_id = :u", u=person["id"])
    sql("UPDATE login_events SET created_at = now() - interval '181 days' WHERE user_id = :u", u=person["id"])
    audits = one("SELECT count(*) FROM audit_log")
    sync_redis.delete("security:retention")
    jobs.run()
    assert one("SELECT count(*) FROM user_sessions WHERE user_id = :u", u=person["id"]) == 0
    assert one("SELECT count(*) FROM login_events WHERE user_id = :u", u=person["id"]) == 0
    assert one("SELECT count(*) FROM audit_log") >= audits
