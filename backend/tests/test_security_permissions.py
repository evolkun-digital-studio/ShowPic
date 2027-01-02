"""Roles, permissions, administrator management and the security of the admin area itself."""

import asyncio
import re

import pytest

from app.main import app
from app.security.permissions import ACTIONS, CONFIGURABLE, DEFAULTS, PROTECTED, effective
from tests.security_helpers import PASSWORD, admin_login, bearer, code, fresh_email, make_admin, one, register, sql

pytestmark = pytest.mark.asyncio(loop_scope="session")
ADMINS = "/v1/admin/admins"
# Every administrator needs these, or the permission depends on the body and the endpoint checks it itself
NO_SINGLE_PERMISSION = {"/v1/admin/auth/me", "/v1/admin/auth/step-up", "/v1/admin/auth/logout", "/v1/admin/users/{user_id}/status",
                        "/v1/admin/auth/sessions", "/v1/admin/auth/sessions/revoke-others", "/v1/admin/auth/recovery-codes",
                        "/v1/admin/auth/device", "/v1/admin/auth/device/confirm"}
PUBLIC = {"/v1/admin/auth/login", "/v1/admin/auth/2fa/verify", "/v1/admin/auth/2fa/enroll", "/v1/admin/auth/2fa/enroll/confirm",
          "/v1/admin/auth/invitations/accept"}


def _calls(dependant):
    for d in dependant.dependencies:
        yield d.call
        yield from _calls(d)


def _admin_routes():
    for route in app.routes:
        calls = list(_calls(route.dependant)) if hasattr(route, "dependant") else []
        if "/admin" in route.path or any(getattr(c, "__name__", "") == "current_admin" for c in calls):
            yield route, calls


async def test_every_admin_endpoint_declares_a_permission():
    missing, used, count = [], set(), 0
    for route, calls in _admin_routes():
        count += 1
        found = {c.permission for c in calls if hasattr(c, "permission")}
        used |= found
        if not found and route.path not in NO_SINGLE_PERMISSION | PUBLIC:
            missing.append(route.path)
        if route.path in NO_SINGLE_PERMISSION:
            assert any(getattr(c, "__name__", "") == "current_admin" for c in calls), route.path
    assert not missing and count > 100
    # Nothing in the registry is decoration: the rest is checked inside endpoints
    inside = {"blogs.publish", "blogs.delete", "credits.view", "subscriptions.view", "generations.view", "feedback.view", "users.restrict",
              "users.suspend", "users.block", "users.reactivate", "dashboard.view"}
    assert set(ACTIONS) - used <= inside, set(ACTIONS) - used - inside


async def test_admin_endpoints_refuse_visitors_customers_and_admins_without_the_permission(client):
    """Each endpoint is really called; path parameters are made up because the refusal comes first."""
    customer = (await register(client))["headers"]
    nobody = await make_admin(client, "dashboard.view")
    for route, calls in _admin_routes():
        permission = next((c.permission for c in calls if hasattr(c, "permission")), None)
        if not permission or not route.path.startswith("/v1"):
            continue
        path = re.sub(r"{[^}]*}", "00000000-0000-0000-0000-000000000000", route.path)
        for method in route.methods - {"HEAD"}:
            assert (await client.request(method, path)).status_code == 401, path
            assert (await client.request(method, path, headers=customer)).status_code == 403, path
            r = await client.request(method, path, headers=nobody["headers"])
            assert r.status_code == 403 and r.json()["error"]["code"] == "permission_denied", (method, path, r.text)
    assert one("SELECT count(*) FROM security_events WHERE type = 'permission_denied' AND user_id = :u", u=nobody["id"]) > 30


async def test_evaluation_order():
    assert effective("user", {k: True for k in ACTIONS}) == frozenset()
    assert effective("admin", {}) == DEFAULTS
    some, off = next(iter(DEFAULTS)), next(iter(CONFIGURABLE - DEFAULTS))
    assert some not in effective("admin", {some: False}) and off in effective("admin", {off: True})
    assert not effective("admin", {k: True for k in PROTECTED}) & PROTECTED  # not even with a row in the database
    assert effective("super_admin", {k: False for k in ACTIONS}) == frozenset(ACTIONS)
    assert effective("admin", {"no.such": True}) == DEFAULTS


async def test_permission_changes_apply_to_the_next_request(client):
    boss, admin = await make_admin(client, role="super_admin"), await make_admin(client)
    blogs = lambda: client.get("/v1/admin/blogs", headers=admin["headers"])  # noqa: E731
    detail = (await client.get(f"{ADMINS}/{admin['id']}", headers=boss["headers"])).json()
    url, allowed = f"{ADMINS}/{admin['id']}/permissions", sorted(DEFAULTS - {"blogs.view"})
    assert (await blogs()).status_code == 200
    body = {"allowed": allowed, "expected_revision": detail["revision"], "reason": "left the blog team"}
    r = await client.put(url, headers=boss["headers"], json=body)
    assert r.status_code == 200 and r.json()["revoked"] == 1 and r.json()["granted"] == 0, r.text
    assert (await blogs()).status_code == 403
    me = (await client.get("/v1/admin/auth/me", headers=admin["headers"])).json()
    assert "blogs.view" not in me["permissions"] and "admins.manage" not in me["permissions"]
    assert (await client.put(url, headers=boss["headers"], json=body)).json()["error"]["code"] == "stale_revision"
    r = await client.post(f"{url}/restore", headers=boss["headers"], json={"reason": "back again"})
    assert r.json()["overrides"] == {} and (await blogs()).status_code == 200
    history = (await client.get(f"{ADMINS}/{admin['id']}/history", headers=boss["headers"])).json()
    assert [h["action"] for h in history][:2] == ["permissions_restored", "permissions_changed"]
    assert history[1]["after"]["revoked"] == ["blogs.view"] and history[1]["by"] == boss["email"]
    assert one("SELECT count(*) FROM security_notifications WHERE email = :e AND subject LIKE '%permissions%'", e=admin["email"]) == 2


async def test_grant_all_and_revoke_all(client):
    boss, admin = await make_admin(client, role="super_admin"), await make_admin(client)
    url = f"{ADMINS}/{admin['id']}/permissions"
    for allowed, expected in ((sorted(CONFIGURABLE), CONFIGURABLE), ([], set())):
        revision = (await client.get(f"{ADMINS}/{admin['id']}", headers=boss["headers"])).json()["revision"]
        r = await client.put(url, headers=boss["headers"], json={"allowed": allowed, "expected_revision": revision, "reason": "all of them"})
        assert r.status_code == 200 and set(r.json()["effective"]) == set(expected)
    body = {"allowed": ["admins.manage"], "expected_revision": r.json()["revision"], "reason": "not allowed"}
    assert (await client.put(url, headers=boss["headers"], json=body)).json()["error"]["code"] == "invalid_permission"
    body |= {"allowed": ["users.block"], "reason": ""}
    assert (await client.put(url, headers=boss["headers"], json=body)).json()["error"]["code"] == "reason_required"


async def test_administrators_cannot_raise_themselves_or_touch_each_other(client):
    boss, admin, colleague = await make_admin(client, role="super_admin"), await make_admin(client), await make_admin(client)
    h = admin["headers"]
    body = {"allowed": sorted(CONFIGURABLE), "expected_revision": 0, "reason": "please"}
    assert (await client.put(f"{ADMINS}/{admin['id']}/permissions", headers=h, json=body)).status_code == 403
    assert (await client.put(f"{ADMINS}/{admin['id']}/role", headers=h, json={"role": "super_admin", "reason": "please"})).status_code == 403
    assert (await client.get(ADMINS, headers=h)).status_code == 403
    for victim in (colleague, boss):
        r = await client.put(f"/v1/admin/users/{victim['id']}/status", headers=h, json={"status": "blocked", "reason": "takeover"})
        assert r.status_code == 403 and r.json()["error"]["code"] == "protected_account"
        r = await client.post("/v1/admin/blacklist", headers=h, json={"email": victim["email"], "reason": "takeover"})
        assert r.status_code == 403
    assert (await client.put(f"/v1/admin/users/{admin['id']}/status", headers=h, json={"status": "active", "reason": "for me"})).status_code == 403
    assert one("SELECT count(*) FROM security_events WHERE type = 'privilege_escalation' AND user_id = :u", u=admin["id"]) >= 2
    # not through somebody's customer session, and not by changing one's own profile
    assert (await client.get("/v1/admin/auth/me", headers=admin["customer"])).status_code == 403


async def test_the_last_super_admin_stays(client):
    sql("UPDATE users SET site_role = 'admin' WHERE site_role = 'super_admin'")
    a, b = await make_admin(client, role="super_admin"), await make_admin(client, role="super_admin")
    role = lambda who, by: client.put(f"{ADMINS}/{who['id']}/role", headers=by["headers"], json={"role": "admin", "reason": "test"})  # noqa: E731
    answers = await asyncio.gather(role(a, b), role(b, a))  # at the same moment
    assert sorted(r.status_code for r in answers) in ([200, 401], [200, 403], [200, 409])
    assert one("SELECT count(*) FROM users WHERE site_role = 'super_admin'") == 1
    left = a if one("SELECT site_role FROM users WHERE id = :u", u=a["id"]) == "super_admin" else b
    for path, body in (("role", {"role": "admin", "reason": "test"}), ("disable", {"reason": "test"})):
        call = client.put if path == "role" else client.post
        assert (await call(f"{ADMINS}/{left['id']}/{path}", headers=left["headers"], json=body)).status_code == 403
    assert (await client.delete("/v1/account", headers=left["customer"])).status_code in (403, 404, 405, 409)
    assert one("SELECT count(*) FROM users WHERE site_role = 'super_admin'") == 1


async def test_sensitive_changes_need_a_fresh_code(client):
    boss, admin = await make_admin(client, role="super_admin"), await make_admin(client)
    url, body = f"{ADMINS}/{admin['id']}/disable", {"reason": "left the company"}
    sql("UPDATE user_sessions SET recent_auth_at = now() - interval '11 minutes' WHERE user_id = :u", u=boss["id"])
    r = await client.post(url, headers=boss["headers"], json=body)
    assert r.status_code == 403 and r.json()["error"]["code"] == "step_up_required"
    step = lambda value: client.post("/v1/admin/auth/step-up", headers=boss["headers"], json={"code": value})  # noqa: E731
    assert (await step("000000")).status_code == 401
    assert (await step(code(boss["secret"], boss["id"]))).status_code == 200
    r = await client.post(url, headers=boss["headers"], json=body)
    assert r.status_code == 200 and r.json()["status"] == "blocked"
    assert (await client.get("/v1/admin/auth/me", headers=admin["headers"])).status_code == 401  # out at once
    assert (await client.post("/v1/admin/auth/login", json={"email": admin["email"], "password": PASSWORD})).status_code == 403
    assert (await client.post(f"{ADMINS}/{admin['id']}/enable", headers=boss["headers"], json=body)).status_code == 200
    assert (await client.post("/v1/admin/auth/login", json={"email": admin["email"], "password": PASSWORD})).status_code == 200


async def test_role_change_ends_admin_sessions_and_removes_overrides(client):
    boss, admin = await make_admin(client, role="super_admin"), await make_admin(client, "blogs.view")
    r = await client.put(f"{ADMINS}/{admin['id']}/role", headers=boss["headers"], json={"role": "user", "reason": "left"})
    assert r.status_code == 200
    assert (await client.get("/v1/admin/auth/me", headers=admin["headers"])).status_code == 401
    assert one("SELECT count(*) FROM admin_permission_overrides WHERE user_id = :u", u=admin["id"]) == 0
    assert (await client.get("/v1/auth/me", headers=admin["customer"])).status_code == 200  # still a customer
    again = await client.put(f"{ADMINS}/{admin['id']}/role", headers=boss["headers"], json={"role": "admin", "reason": "not allowed"})
    assert again.status_code == 404  # only by invitation


async def test_admin_login_always_needs_2fa_and_hides_customers(client):
    customer = await register(client)
    url = "/v1/admin/auth/login"
    a = await client.post(url, json={"email": customer["email"], "password": PASSWORD})
    b = await client.post(url, json={"email": fresh_email(), "password": PASSWORD})
    assert a.status_code == b.status_code == 401 and a.json()["error"]["message"] == b.json()["error"]["message"]
    admin = await make_admin(client)
    r = (await client.post(url, json={"email": admin["email"], "password": PASSWORD})).json()
    assert r["two_factor"] == "verify" and "access_token" not in r
    done = await client.post("/v1/admin/auth/2fa/verify", json={"challenge": r["challenge"], "code": code(admin["secret"], admin["id"])})
    assert done.status_code == 200 and "dc_refresh" not in done.cookies
    assert (await client.get("/v1/auth/me", headers=bearer(done))).status_code == 403
    off = await client.post("/v1/account/2fa/disable", headers=admin["customer"], json={"code": code(admin["secret"], admin["id"])})
    assert off.status_code == 403
    # an administrator who signs in as a customer is asked for the code as well
    assert (await client.post("/v1/auth/login", json={"email": admin["email"], "password": PASSWORD})).json()["two_factor"] == "verify"


async def test_idle_and_logged_out_admin_sessions_end(client):
    admin = await make_admin(client)
    me = lambda: client.get("/v1/admin/auth/me", headers=admin["headers"])  # noqa: E731
    sql("UPDATE user_sessions SET last_seen_at = now() - interval '29 minutes' WHERE user_id = :u", u=admin["id"])
    assert (await me()).status_code == 200  # and this was activity
    sql("UPDATE user_sessions SET last_seen_at = now() - interval '31 minutes' WHERE user_id = :u", u=admin["id"])
    assert (await me()).status_code == 401
    other = await make_admin(client)
    assert (await client.post("/v1/admin/auth/logout", headers=other["headers"])).status_code == 204
    assert (await client.get("/v1/admin/auth/me", headers=other["headers"])).status_code == 401


async def test_2fa_reset_by_a_super_admin(client):
    boss, admin = await make_admin(client, role="super_admin"), await make_admin(client)
    r = await client.post(f"{ADMINS}/{admin['id']}/reset-2fa", headers=boss["headers"], json={"reason": "lost phone"})
    assert r.status_code == 200 and (await client.get("/v1/admin/auth/me", headers=admin["headers"])).status_code == 401
    assert (await admin_login(client, admin["email"]))["secret"] != admin["secret"]


async def test_invitations_work_once_expire_and_do_not_take_over_accounts(client):
    boss = await make_admin(client, role="super_admin")
    url, accept = f"{ADMINS}/invitations", "/v1/admin/auth/invitations/accept"

    async def invite(email):
        r = await client.post(url, headers=boss["headers"], json={"email": email, "name": "New Colleague"})
        assert r.status_code == 201, r.text
        return r.json()["link"].split("token=")[1]

    email = fresh_email("invited")
    old, token = await invite(email.upper()), await invite(email)  # the second replaces the first
    assert token not in str(sql("SELECT * FROM admin_invitations"))
    body = {"password": "a-long-new-password", "name": "New Colleague"}
    assert (await client.post(accept, json={**body, "token": old})).status_code == 400
    assert (await client.post(accept, json={**body, "token": token, "password": "short"})).status_code == 422
    assert (await client.post(accept, json={**body, "token": token})).status_code == 200
    assert (await client.post(accept, json={**body, "token": token})).status_code == 400
    assert (await admin_login(client, email, "a-long-new-password"))["headers"]

    member = await register(client)
    token = await invite(member["email"])
    assert (await client.post(accept, json={"token": token, "password": "a-long-new-password"})).status_code == 401
    assert one("SELECT site_role FROM users WHERE id = :u", u=member["id"]) == "user"
    sql("UPDATE admin_invitations SET expires_at = now() - interval '1 second' WHERE email = :e", e=member["email"])
    assert (await client.post(accept, json={"token": token, "password": PASSWORD + "x"})).status_code == 400
    listed = (await client.get(url, headers=boss["headers"])).json()
    row = next(i for i in listed if i["email"] == member["email"])
    assert row["expired"] and "token" not in str(row)
    assert (await client.delete(f"{url}/{row['id']}", headers=boss["headers"])).status_code == 204


async def test_list_of_administrators(client):
    boss, admin = await make_admin(client, role="super_admin"), await make_admin(client, "blogs.view")
    await register(client, fresh_email("not-staff"))
    r = (await client.get(ADMINS, headers=boss["headers"], params={"q": admin["email"]})).json()
    assert r["total"] == 1 and r["items"][0]["two_factor"] and r["items"][0]["active_sessions"] == 2 and r["items"][0]["permissions"] == 1
    everyone = (await client.get(ADMINS, headers=boss["headers"], params={"size": 2, "sort": "email", "descending": False})).json()
    assert len(everyone["items"]) == 2 < everyone["total"]
    assert all(i["role"] != "user" for i in everyone["items"])
    registry = (await client.get(f"{ADMINS}/registry", headers=boss["headers"])).json()
    assert "admins.manage" in str(registry)


async def test_blog_status_follows_the_publish_permission(client):
    writer = await make_admin(client, "blogs.view", "blogs.create", "blogs.edit")
    post = {"title": "Draft by a writer", "slug": fresh_email("post").split("@")[0], "content": "<p>Text</p>", "excerpt": "Short"}
    made = await client.post("/v1/admin/blogs", headers=writer["headers"], json=post)
    assert made.status_code == 201, made.text
    pid = made.json()["id"]
    live = await client.post("/v1/admin/blogs", headers=writer["headers"], json={**post, "slug": post["slug"] + "-2", "status": "published"})
    assert live.status_code == 403
    assert (await client.put(f"/v1/admin/blogs/{pid}", headers=writer["headers"], json={**post, "status": "published"})).status_code == 403
    for action in ("publish", "delete"):
        assert (await client.patch(f"/v1/admin/blogs/{pid}/status/{action}", headers=writer["headers"])).status_code == 403
        assert (await client.post("/v1/admin/blogs/bulk", headers=writer["headers"], json={"ids": [pid], "action": action})).status_code == 403
    assert (await client.put(f"/v1/admin/blogs/{pid}", headers=writer["headers"], json=post)).status_code == 200


async def test_administrators_manage_their_own_security(client):
    admin = await make_admin(client)
    auth, h = "/v1/admin/auth", admin["headers"]
    assert (await client.post(f"{auth}/recovery-codes", headers=h, json={"code": "000000"})).status_code == 401
    fresh = await client.post(f"{auth}/recovery-codes", headers=h, json={"code": code(admin["secret"], admin["id"])})
    assert fresh.status_code == 200 and not set(fresh.json()["recovery_codes"]) & set(admin["recovery_codes"])
    setup = await client.post(f"{auth}/device", headers=h, json={"code": code(admin["secret"], admin["id"])})
    moved = await client.post(f"{auth}/device/confirm", headers=h, json={"code": code(setup.json()["secret"])})
    assert moved.status_code == 200
    assert (await client.post(f"{auth}/step-up", headers=h, json={"code": code(admin["secret"], admin["id"])})).status_code == 401
    assert (await client.post(f"{auth}/step-up", headers=h, json={"code": code(setup.json()["secret"], admin["id"])})).status_code == 200
    assert (await client.get("/v1/auth/me", headers=admin["customer"])).status_code == 401  # every other session ended
    assert [s["current"] for s in (await client.get(f"{auth}/sessions", headers=h)).json()] == [True]
