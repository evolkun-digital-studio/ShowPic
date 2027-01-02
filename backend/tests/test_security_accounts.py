"""Registration, login tracking, sessions and two-factor authentication for customers."""

import asyncio
import uuid
from datetime import timedelta

import pyotp
import pytest

from app.core import redis as limits
from app.core.config import settings
from tests.security_helpers import PASSWORD, bearer, code, enroll, fresh_email, one, register, sql

pytestmark = pytest.mark.asyncio(loop_scope="session")
REFRESH = {"X-Requested-With": "drapecam"}


async def login(client, email, password=PASSWORD):
    return await client.post("/v1/auth/login", json={"email": email, "password": password})


async def me(client, headers):
    return (await client.get("/v1/auth/me", headers=headers)).status_code


async def enable_2fa(client, person) -> tuple[str, list[str]]:
    setup = await client.post("/v1/account/2fa/enroll", headers=person["headers"], json={"password": PASSWORD})
    assert setup.status_code == 200, setup.text
    secret = setup.json()["secret"]
    done = await client.post("/v1/account/2fa/confirm", headers=person["headers"], json={"code": code(secret)})
    assert done.status_code == 200, done.text
    return secret, done.json()["recovery_codes"]


# ---------------------------------------------------------------- accounts
async def test_one_account_per_email_whatever_its_case(client):
    email = fresh_email("Case")
    assert (await client.post("/v1/auth/signup", json={"email": email.upper(), "password": PASSWORD, "brand_name": "B"})).status_code == 201
    again = await client.post("/v1/auth/signup", json={"email": email.lower(), "password": PASSWORD, "brand_name": "B"})
    assert again.status_code == 409
    assert one("SELECT count(*) FROM users WHERE lower(email) = :e", e=email.lower()) == 1
    assert (await login(client, email.title())).status_code == 200


async def test_simultaneous_signups_create_one_account(client):
    email = fresh_email("race")
    answers = await asyncio.gather(*(client.post("/v1/auth/signup", json={"email": e, "password": PASSWORD, "brand_name": "B"})
                                     for e in (email, email.upper(), email, email.title())))
    assert sorted(r.status_code for r in answers) == [201, 409, 409, 409]
    assert one("SELECT count(*) FROM users WHERE lower(email) = :e", e=email) == 1
    user = one("SELECT id FROM users WHERE email = :e", e=email)
    assert one("SELECT count(*) FROM members WHERE user_id = :u", u=user) == 1


async def test_logins_are_recorded_without_secrets_and_registration_time_stays(client):
    person = await register(client)
    created = one("SELECT created_at FROM users WHERE id = :u", u=person["id"])
    assert created.utcoffset() == timedelta(0)
    assert (await login(client, person["email"], "wrong-password")).status_code == 401
    assert (await login(client, person["email"])).status_code == 200
    row = sql("SELECT created_at, last_login_at FROM users WHERE id = :u", u=person["id"])[0]
    assert row["created_at"] == created and row["last_login_at"] > created
    rows = sql("SELECT * FROM login_events WHERE user_id = :u ORDER BY created_at", u=person["id"])
    assert [(r["event"], r["success"], r["reason"]) for r in rows][-2:] == [("login", False, "invalid_credentials"), ("login", True, None)]
    assert {r["event"] for r in rows[:-2]} == {"signup", "login"}
    assert "wrong-password" not in str(rows) and person["email"] not in str(rows)


async def test_unknown_email_and_wrong_password_look_the_same(client):
    person = await register(client)
    a, b = await login(client, person["email"], "nope-nope"), await login(client, fresh_email(), "nope-nope")
    assert a.status_code == b.status_code == 401 and a.json()["error"]["message"] == b.json()["error"]["message"]


async def test_repeated_wrong_passwords_become_one_event_but_no_block(client):
    person = await register(client)
    for _ in range(7):
        await login(client, person["email"], "wrong-wrong")
    events = sql("SELECT severity, occurrences, status FROM security_events WHERE user_id = :u AND type = 'failed_logins'", u=person["id"])
    assert len(events) == 1 and events[0]["occurrences"] == 3 and events[0]["status"] == "open"
    assert (await login(client, person["email"])).status_code == 200  # never blocked automatically


async def test_login_rate_limit_reaches_the_security_monitor(client):
    from app.security.jobs import run

    person = await register(client)
    answers = [(await login(client, person["email"], "wrong-wrong")).status_code for _ in range(12)]
    assert answers[-1] == 429
    run()
    assert one("SELECT count(*) FROM security_events WHERE user_id = :u AND type = 'login_rate_limited'", u=person["id"]) == 1


# ---------------------------------------------------------------- sessions
async def test_logout_ends_the_session_at_once(client):
    person = await register(client)
    assert await me(client, person["headers"]) == 200
    assert (await client.post("/v1/auth/logout", headers=person["headers"])).status_code == 204
    assert await me(client, person["headers"]) == 401


async def test_sessions_are_listed_and_ended_by_their_owner_only(client):
    person, stranger = await register(client), await register(client)
    second = bearer(await login(client, person["email"]))
    listed = (await client.get("/v1/account/sessions", headers=person["headers"])).json()
    assert len(listed) == 2 and sum(s["current"] for s in listed) == 1
    assert not {"refresh_hash", "previous_refresh_hash"} & set(listed[0])
    other = next(s["id"] for s in listed if not s["current"])
    assert (await client.delete(f"/v1/account/sessions/{other}", headers=stranger["headers"])).status_code == 404
    assert (await client.delete(f"/v1/account/sessions/{other}", headers=person["headers"])).status_code == 204
    assert await me(client, second) == 401 and await me(client, person["headers"]) == 200
    third = bearer(await login(client, person["email"]))
    assert (await client.post("/v1/account/sessions/revoke-others", headers=person["headers"])).json() == {"ended": 1}
    assert await me(client, third) == 401


async def refresh(client, token):
    client.cookies.clear()
    return await client.post("/v1/auth/refresh", headers={**REFRESH, "Cookie": f"dc_refresh={token}"})


async def test_refresh_rotates_and_reuse_ends_the_session(client):
    person = await register(client)
    first = person["cookie"]
    client.cookies.clear()
    assert (await client.post("/v1/auth/refresh", headers={"Cookie": f"dc_refresh={first}"})).status_code == 403  # CSRF
    r = await refresh(client, first)
    second = r.cookies["dc_refresh"]
    assert r.status_code == 200 and second != first and await me(client, bearer(r)) == 200
    assert "httponly" in r.headers["set-cookie"].lower() and "samesite=strict" in r.headers["set-cookie"].lower()
    assert (await refresh(client, first)).status_code == 200  # a second tab, moments later
    sql("UPDATE user_sessions SET rotated_at = now() - interval '5 minutes' WHERE user_id = :u", u=person["id"])
    assert (await refresh(client, first)).status_code == 401
    assert (await refresh(client, second)).status_code == 401 and await me(client, bearer(r)) == 401
    assert one("SELECT severity FROM security_events WHERE user_id = :u AND type = 'refresh_token_reuse'", u=person["id"]) == "high"
    assert one("SELECT count(*) FROM user_sessions WHERE refresh_hash = :t OR previous_refresh_hash = :t", t=first.split(".")[1]) == 0


async def test_expired_sessions_and_forged_tokens_are_refused(client):
    import jwt

    person = await register(client)
    sql("UPDATE user_sessions SET expires_at = now() - interval '1 second' WHERE user_id = :u", u=person["id"])
    assert await me(client, person["headers"]) == 401 and (await refresh(client, person["cookie"])).status_code == 401
    other = await register(client)
    claims = jwt.decode(other["headers"]["Authorization"][7:], options={"verify_signature": False})
    for forged in (jwt.encode(claims, "x" * 40, algorithm="HS256"),
                   jwt.encode({**claims, "sub": person["id"]}, settings.jwt_secret, algorithm="HS256"),
                   jwt.encode({k: v for k, v in claims.items() if k != "sid"}, settings.jwt_secret, algorithm="HS256")):
        assert await me(client, {"Authorization": f"Bearer {forged}"}) == 401


async def test_password_reset_ends_every_session(client, monkeypatch):
    from app.core import mailer

    sent = []
    monkeypatch.setattr(mailer, "configured", lambda: True)
    monkeypatch.setattr(mailer, "send", lambda to, subject, body: sent.append(body) or True)
    person = await register(client)
    await client.post("/v1/auth/password/forgot", json={"email": person["email"]})
    token = sent[-1].split("token=")[1].split()[0]
    r = await client.post("/v1/auth/password/reset", json={"token": token, "password": "another-password1"})
    assert r.status_code in (200, 204), r.text
    assert await me(client, person["headers"]) == 401 and (await refresh(client, person["cookie"])).status_code == 401
    assert (await login(client, person["email"], "another-password1")).status_code == 200


# ---------------------------------------------------------------- two-factor authentication
async def test_enrolment_needs_the_password_and_a_working_code(client):
    person = await register(client)
    url = "/v1/account/2fa/enroll"
    assert (await client.post(url, headers=person["headers"], json={"password": "wrong-wrong"})).status_code == 401
    setup = await client.post(url, headers=person["headers"], json={"password": PASSWORD})
    secret = setup.json()["secret"]
    assert setup.headers["cache-control"] == "no-store" and setup.json()["qr_svg"]
    assert (await client.post("/v1/account/2fa/confirm", headers=person["headers"], json={"code": "000000"})).status_code == 401
    assert not (await client.get("/v1/account/2fa", headers=person["headers"])).json()["enabled"]
    assert (await login(client, person["email"])).json().get("access_token")  # unfinished setup changes nothing
    stored = str(sql("SELECT * FROM user_two_factor WHERE user_id = :u", u=person["id"]))
    assert secret not in stored
    done = await client.post("/v1/account/2fa/confirm", headers=person["headers"], json={"code": code(secret)})
    codes = done.json()["recovery_codes"]
    assert len(codes) == len(set(codes)) >= 8
    assert not any(c in str(sql("SELECT * FROM two_factor_recovery_codes WHERE user_id = :u", u=person["id"])) for c in codes)
    status = (await client.get("/v1/account/2fa", headers=person["headers"])).json()
    assert status["enabled"] and "secret" not in str(status)


async def test_login_with_2fa_codes_work_once_and_challenges_give_no_access(client):
    person = await register(client)
    secret, _ = await enable_2fa(client, person)
    r = await login(client, person["email"])
    challenge = r.json()["challenge"]
    assert r.json()["two_factor"] == "verify" and "access_token" not in r.json() and "dc_refresh" not in r.cookies
    assert await me(client, {"Authorization": f"Bearer {challenge}"}) == 401
    url, right = "/v1/auth/2fa/verify", code(secret, person["id"])
    assert (await client.post(url, json={"challenge": challenge, "code": "000000"})).status_code == 401
    ok = await client.post(url, json={"challenge": challenge, "code": right})
    assert ok.status_code == 200 and await me(client, bearer(ok)) == 200
    assert (await client.post(url, json={"challenge": challenge, "code": right})).status_code == 401  # challenge used
    again = (await login(client, person["email"])).json()["challenge"]
    replay = await client.post(url, json={"challenge": again, "code": right})
    assert replay.status_code == 401 and replay.json()["error"]["code"] == "invalid_code"
    # a user challenge cannot be used on the admin surface
    assert (await client.post("/v1/admin/auth/2fa/verify", json={"challenge": again, "code": code(secret, person["id"])})).status_code == 401


async def test_challenges_end_after_five_wrong_codes_and_after_five_minutes(client):
    person = await register(client)
    secret, _ = await enable_2fa(client, person)
    url = "/v1/auth/2fa/verify"
    challenge = (await login(client, person["email"])).json()["challenge"]
    for _ in range(5):
        assert (await client.post(url, json={"challenge": challenge, "code": "000000"})).json()["error"]["code"] == "invalid_code"
    r = await client.post(url, json={"challenge": challenge, "code": code(secret, person["id"])})
    assert r.json()["error"]["code"] == "challenge_expired"
    assert one("SELECT severity FROM security_events WHERE user_id = :u AND type = 'failed_2fa'", u=person["id"]) == "high"
    late = (await login(client, person["email"])).json()["challenge"]
    sql("UPDATE login_challenges SET expires_at = now() - interval '1 second' WHERE user_id = :u", u=person["id"])
    assert (await client.post(url, json={"challenge": late, "code": code(secret, person["id"])})).json()["error"]["code"] == "challenge_expired"


async def test_codes_are_limited_across_challenges(client):
    person = await register(client)
    await enable_2fa(client, person)
    await limits.async_redis.delete(*(await limits.async_redis.keys(f"rl:2fa:{person['id']}*")))
    seen = set()
    for _ in range(5):
        challenge = (await login(client, person["email"])).json()["challenge"]
        for _ in range(5):
            seen.add((await client.post("/v1/auth/2fa/verify", json={"challenge": challenge, "code": "000000"})).status_code)
    assert 429 in seen


async def test_recovery_codes_work_once_and_can_be_replaced(client):
    person = await register(client)
    secret, codes = await enable_2fa(client, person)

    async def use(value):
        challenge = (await login(client, person["email"])).json()["challenge"]
        return await client.post("/v1/auth/2fa/verify", json={"challenge": challenge, "code": value})

    assert (await use(codes[0])).status_code == 200 and (await use(codes[0])).status_code == 401
    assert (await use(codes[1].lower())).status_code == 200
    url = "/v1/account/2fa/recovery-codes"
    assert (await client.post(url, headers=person["headers"], json={"password": PASSWORD})).status_code == 401  # needs a code
    fresh = (await client.post(url, headers=person["headers"], json={"code": code(secret, person["id"])})).json()["recovery_codes"]
    assert (await use(codes[2])).status_code == 401 and (await use(fresh[0])).status_code == 200


async def test_disabling_needs_a_code(client):
    person = await register(client)
    secret, _ = await enable_2fa(client, person)
    url = "/v1/account/2fa/disable"
    assert (await client.post(url, headers=person["headers"], json={"password": PASSWORD})).status_code == 401
    assert (await client.post(url, headers=person["headers"], json={"code": code(secret, person["id"])})).status_code == 200
    assert "access_token" in (await login(client, person["email"])).json()


async def test_policy_can_require_2fa_from_everyone(client):
    person = await register(client)
    sql("UPDATE security_settings SET config = config || '{\"require_user_2fa\": true}'")
    try:
        r = (await login(client, person["email"])).json()
        assert r["two_factor"] == "enroll" and "access_token" not in r
        secret, done = await enroll(client, r["challenge"], area="/v1/auth")
        assert await me(client, bearer(done)) == 200 and done.json()["recovery_codes"]
        off = await client.post("/v1/account/2fa/disable", headers=bearer(done), json={"code": code(secret, person["id"])})
        assert off.status_code == 403
    finally:
        sql("UPDATE security_settings SET config = config || '{\"require_user_2fa\": false}'")


async def test_codes_of_neighbouring_steps_only(client):
    from app.security import totp

    plain, stored = totp.new_secret()
    now = 1_800_000_000
    import time
    real, time.time = time.time, lambda: now
    try:
        codes = {shift: pyotp.TOTP(plain).at(now + shift * 30) for shift in (-2, -1, 0, 1, 2)}
        found = {shift: totp.matching_step(stored, value, 0) is not None for shift, value in codes.items()}
    finally:
        time.time = real
    assert found == {-2: False, -1: True, 0: True, 1: True, 2: False}


async def test_request_ids_from_outside_are_checked(client):
    good, bad = "abc-123", "evil\tINFO forged line " + uuid.uuid4().hex
    assert (await client.get("/v1/auth/me", headers={"X-Request-ID": good})).headers["x-request-id"] == good
    r = await client.get("/v1/auth/me", headers={"X-Request-ID": bad})
    assert r.headers["x-request-id"] != bad and r.headers["x-content-type-options"] == "nosniff"
