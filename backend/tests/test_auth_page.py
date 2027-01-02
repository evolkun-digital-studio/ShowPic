"""Appearance -> Authentication page, Continue with Google and password resets. No request leaves the test process."""

import io
import json
import time
import uuid
from urllib.parse import parse_qs, urlparse

import pytest
from PIL import Image
from sqlalchemy import func, select, text

from app.core import mailer, storage
from app.core.config import settings
from app.db.models import AuditLog, AuthPageSettings, User, UserIdentity
from app.db.session import sync_engine, sync_session
from app.modules.auth import google
from tests.conftest import admin_headers, signup

ADMIN, PUBLIC = "/v1/admin/appearance/auth-page", "/v1/auth/page"
pytestmark = pytest.mark.asyncio(loop_scope="session")


@pytest.fixture(autouse=True)
def reset(database):
    with sync_session() as db:
        row = db.get(AuthPageSettings, 1)
        row.published = row.draft = row.published_at = None
        row.revision = 1


def photo(size=(3000, 2000), exif=None, fmt="JPEG") -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, (200, 60, 90)).save(out, fmt, **({"exif": exif} if exif else {}))
    return out.getvalue()


async def send(client, headers, revision, data=None, mime="image/jpeg", *, device="desktop", pictures=None):
    return await client.post(f"{ADMIN}/image", params={"expected_revision": revision, "device": device}, headers=headers,
                             data={"pictures": json.dumps(pictures)} if pictures is not None else None,
                             files={"file": ("a.jpg", data or photo(), mime)})


def picture(image, revision, **crop):
    return {"image": image, "focus_x": 50, "focus_y": 50, "zoom": 1, "expected_revision": revision, **crop}


async def test_upload_stays_private_until_published_then_replaces_and_cleans_up(client):
    headers = await admin_headers(client)
    assert (await client.get(PUBLIC)).json()["picture"]["image"] == "default"
    state = (await send(client, headers, 1)).json()
    first = state["draft"]["image"]
    assert state["published"]["image"] == "default" and state["revision"] == 2
    assert (await client.get(PUBLIC)).json()["picture"]["image"] == "default"
    assert (await client.get(f"{PUBLIC}/image/{first}")).status_code == 404
    assert (await client.get(f"{ADMIN}/image/{first}")).status_code == 401
    assert (await client.get(f"{ADMIN}/image/{first}", headers=headers)).status_code == 200

    state = (await client.post(f"{ADMIN}/publish", headers=headers,
                               json=picture(first, 2, focus_x=20, focus_y=80, zoom=1.5))).json()
    assert state["draft"] is None and state["published_at"]
    assert (await client.get(PUBLIC)).json()["picture"] == {"image": first, "focus_x": 20, "focus_y": 80, "zoom": 1.5}
    served = await client.get(f"{PUBLIC}/image/{first}")
    assert served.headers["content-type"] == "image/webp" and "immutable" in served.headers["cache-control"]

    # A replacement keeps the live picture until it is published, then the old file goes
    second = (await send(client, headers, 3)).json()["draft"]["image"]
    assert (await client.get(f"{PUBLIC}/image/{first}")).status_code == 200
    await client.post(f"{ADMIN}/publish", headers=headers, json=picture(second, 4))
    assert storage.head(f"site/auth-page/{first}.webp") is None
    # Restore the default
    state = (await client.post(f"{ADMIN}/publish", headers=headers, json=picture("default", 5))).json()
    assert state["published"]["image"] == "default" and storage.head(f"site/auth-page/{second}.webp") is None
    with sync_session() as db:
        published = select(func.count()).select_from(AuditLog).where(AuditLog.action == "auth_page_published")
        assert db.scalar(published) >= 3


async def test_discarding_a_draft_deletes_its_file_and_keeps_the_live_picture(client):
    headers = await admin_headers(client)
    live = (await send(client, headers, 1)).json()["draft"]["image"]
    await client.post(f"{ADMIN}/publish", headers=headers, json=picture(live, 2))
    draft = (await send(client, headers, 3)).json()["draft"]["image"]
    state = (await client.delete(f"{ADMIN}/draft", params={"expected_revision": 4}, headers=headers)).json()
    assert state["draft"] is None and state["published"]["image"] == live
    assert storage.head(f"site/auth-page/{draft}.webp") is None and storage.head(f"site/auth-page/{live}.webp")


async def test_device_uploads_keep_other_crops_and_publish_together(client):
    headers = await admin_headers(client)
    state = (await send(client, headers, 1, device="tablet")).json()
    tablet = {**state["draft"]["tablet"], "focus_x": 20, "zoom": 2}
    response = await send(client, headers, 2, device="mobile", pictures={**state["draft"], "tablet": tablet})
    assert response.status_code == 201, response.text
    draft = response.json()["draft"]
    mobile = draft["mobile"]
    assert draft["image"] == "default" and draft["tablet"] == tablet
    assert mobile["image"] != tablet["image"]

    assert (await client.get(PUBLIC)).json()["tablet"] is None
    for photo in (tablet, mobile):
        assert (await client.get(f"{PUBLIC}/image/{photo['image']}")).status_code == 404

    published = await client.post(f"{ADMIN}/publish", headers=headers, json={**draft, "expected_revision": 3})
    assert published.status_code == 200
    public = (await client.get(PUBLIC)).json()
    assert public["tablet"] == tablet and public["mobile"] == mobile
    for photo in (tablet, mobile):
        assert (await client.get(f"{PUBLIC}/image/{photo['image']}")).status_code == 200

    # The tablet file can still be used on mobile after clearing the tablet override.
    published = await client.post(f"{ADMIN}/publish", headers=headers, json={
        **draft, "tablet": None, "mobile": tablet, "expected_revision": 4,
    })
    assert published.status_code == 200
    assert storage.head(f"site/auth-page/{tablet['image']}.webp")
    assert storage.head(f"site/auth-page/{mobile['image']}.webp") is None


async def test_words_are_drafted_published_and_kept_when_a_photo_is_uploaded(client):
    headers = await admin_headers(client)
    default = (await client.get(PUBLIC)).json()["text"]
    assert default["heading"] == "Your Clothes."
    words = {"heading": "  New season. ", "highlight": "", "description": "Shot on <b>our</b> models."}
    saved = {**words, "heading": "New season."}
    put = await client.put(f"{ADMIN}/draft", headers=headers, json=picture("default", 1, text=words))
    assert put.json()["draft"]["text"] == saved
    assert (await client.get(PUBLIC)).json()["text"] == default  # drafts stay private
    draft = (await send(client, headers, 2)).json()["draft"]
    assert draft["text"] == saved
    published = await client.post(f"{ADMIN}/publish", headers=headers, json={**draft, "expected_revision": 3})
    assert published.status_code == 200
    public = (await client.get(PUBLIC)).json()
    assert public["text"] == saved and public["picture"]["image"] == draft["image"]
    for bad in ({"heading": "  "}, {"heading": "x" * 61}, {"description": "x" * 201}, {"extra": "x"}):
        body = picture("default", 4, text={**saved, **bad})
        response = await client.put(f"{ADMIN}/draft", headers=headers, json=body)
        assert response.status_code == 422


async def test_a_page_published_before_words_could_be_edited_shows_the_default_words(client):
    with sync_session() as db:
        db.get(AuthPageSettings, 1).published = {"image": "none", "focus_x": 50, "focus_y": 50, "zoom": 1}
    public = (await client.get(PUBLIC)).json()
    assert public["picture"]["image"] == "none" and public["text"]["highlight"] == "Endless Possibilities."
    state = (await client.get(ADMIN, headers=await admin_headers(client))).json()
    assert state["published"]["text"] == public["text"]


async def test_uploads_are_turned_upright_shrunk_and_stripped_of_metadata(client):
    exif = Image.Exif()
    exif[0x0112], exif[0x010F] = 6, "SecretCamera"  # rotated 90 degrees
    headers = await admin_headers(client)
    image_id = (await send(client, headers, 1, photo(exif=exif))).json()["draft"]["image"]
    with Image.open(io.BytesIO(storage.get_bytes(f"site/auth-page/{image_id}.webp"))) as stored:
        assert stored.size == (1333, 2000) and not stored.getexif()


async def test_bad_input_and_stale_edits_are_refused(client):
    headers = await admin_headers(client)
    assert (await send(client, headers, 1, b"not an image")).status_code == 400
    assert (await send(client, headers, 1, b"GIF89a", "image/gif")).status_code == 415
    assert (await send(client, headers, 9)).json()["error"]["code"] == "stale_revision"
    put = lambda body: client.put(f"{ADMIN}/draft", headers=headers, json=body)  # noqa: E731
    assert (await put(picture(str(uuid.uuid4()), 1))).json()["error"]["code"] == "unknown_image"
    for bad in ({"zoom": 4}, {"focus_x": -1}, {"extra": 1}):
        assert (await put(picture("default", 1, **bad))).status_code == 422
    assert (await put(picture("../secret", 1))).status_code == 422
    assert (await put(picture("none", 1))).json()["draft"]["image"] == "none"
    assert (await put(picture("none", 1))).status_code == 409


async def test_only_administrators_manage_the_page(client):
    customer = await signup(client, f"ap-{uuid.uuid4().hex[:8]}@example.com")
    for headers, status in ((None, 401), (customer, 403)):
        assert (await client.get(ADMIN, headers=headers)).status_code == status
        assert (await send(client, headers, 1)).status_code == status
        assert (await client.post(f"{ADMIN}/publish", headers=headers, json=picture("none", 1))).status_code == status


async def test_everything_else_works_before_the_migration(client):
    """The API may run before 0035: the page shows the default and password accounts keep working."""
    headers = await admin_headers(client)
    with sync_engine.begin() as conn:
        conn.execute(text("ALTER TABLE auth_page_settings RENAME TO aps_hidden; "
                          "ALTER TABLE user_identities RENAME TO ui_hidden"))
    try:
        assert (await client.get(PUBLIC)).json()["picture"]["image"] == "default"
        assert (await client.get(ADMIN, headers=headers)).status_code == 503
        email = f"pre-{uuid.uuid4().hex[:8]}@example.com"
        await signup(client, email)
        login = await client.post("/v1/auth/login", json={"email": email, "password": "password123"})
        assert login.status_code == 200
    finally:
        with sync_engine.begin() as conn:
            conn.execute(text("ALTER TABLE aps_hidden RENAME TO auth_page_settings; "
                              "ALTER TABLE ui_hidden RENAME TO user_identities"))


# ---------------------------------------------------------------- password reset
@pytest.fixture
def outbox(monkeypatch):
    sent = []
    monkeypatch.setattr(settings, "smtp_host", "smtp.test")
    monkeypatch.setattr(settings, "smtp_from", "no-reply@example.com")
    monkeypatch.setattr(mailer, "send", lambda to, subject, body: sent.append((to, body)))
    return sent


async def test_reset_link_works_once_and_never_reveals_accounts(client, outbox):
    email = f"reset-{uuid.uuid4().hex[:8]}@example.com"
    headers = await signup(client, email)
    unknown = await client.post("/v1/auth/password/forgot", json={"email": f"nobody-{uuid.uuid4().hex}@example.com"})
    known = await client.post("/v1/auth/password/forgot", json={"email": email.upper()})
    assert (unknown.status_code, unknown.json()) == (known.status_code, known.json()) == (202, {"ok": True})
    assert [to for to, _ in outbox] == [email]
    token = outbox[0][1].split("#token=")[1].split()[0]
    assert (await client.get("/v1/auth/me", headers={"Authorization": f"Bearer {token}"})).status_code in (401, 403)

    send_reset = lambda t, p="new-password-1": client.post("/v1/auth/password/reset", json={"token": t, "password": p})  # noqa: E731
    assert (await send_reset(token, "short")).status_code == 422
    assert (await send_reset(headers["Authorization"].split()[1])).status_code == 400  # a session is not a reset link
    assert (await send_reset(token)).status_code == 200
    assert (await send_reset(token)).json()["error"]["code"] == "invalid_reset_token"
    login = lambda p: client.post("/v1/auth/login", json={"email": email, "password": p})  # noqa: E731
    assert (await login("password123")).status_code == 401 and (await login("new-password-1")).status_code == 200


async def test_reset_says_so_when_email_is_not_set_up(client):
    assert (await client.get(PUBLIC)).json()["password_reset"] is False
    assert (await client.post("/v1/auth/password/forgot", json={"email": "a@example.com"})).status_code == 503


# ---------------------------------------------------------------- Continue with Google
@pytest.fixture
def google_on(monkeypatch):
    monkeypatch.setattr(settings, "google_client_id", "client-id")
    monkeypatch.setattr(settings, "google_client_secret", "client-secret")


async def google_login(client, monkeypatch, email, sub, **override):
    client.cookies.clear()
    start = await client.get("/v1/auth/google/start", params={"next": "/shoot?a=1"})
    query = {k: v[0] for k, v in parse_qs(urlparse(start.headers["location"]).query).items()}
    assert query["redirect_uri"] == "http://localhost:3000/api/v1/auth/google/callback"

    async def exchange(code):
        return {"iss": "https://accounts.google.com", "aud": "client-id", "exp": time.time() + 60, "sub": sub,
                "nonce": query["nonce"], "email": email, "email_verified": True, "name": "Asha", **override}

    monkeypatch.setattr(google, "exchange_code", exchange)
    done = await client.get("/v1/auth/google/callback", params={"code": "c", "state": query["state"]})
    return {k: v[0] for k, v in parse_qs(urlparse(done.headers["location"]).query).items()}


async def test_google_creates_an_account_once_and_signs_in_again(client, google_on, monkeypatch):
    email, sub = f"g-{uuid.uuid4().hex[:8]}@example.com", uuid.uuid4().hex
    users = set()
    for _ in range(2):
        assert await google_login(client, monkeypatch, email, sub) == {"google": "1", "next": "/shoot?a=1"}
        token = (await client.post("/v1/auth/google/session")).json()["access_token"]
        me = (await client.get("/v1/auth/me", headers={"Authorization": f"Bearer {token}"})).json()
        assert me["email"] == email and me["role"] == "owner"
        users.add(me["user_id"])
        assert (await client.post("/v1/auth/google/session")).status_code == 400  # handed over once
    assert len(users) == 1
    with sync_session() as db:
        assert db.scalar(select(func.count()).select_from(UserIdentity).where(UserIdentity.subject == sub)) == 1


async def test_google_never_takes_over_a_password_account(client, google_on, monkeypatch):
    email = f"taken-{uuid.uuid4().hex[:8]}@example.com"
    await signup(client, email)
    assert (await google_login(client, monkeypatch, email, "s1"))["error"] == "google_email_exists"


@pytest.mark.parametrize("override", [{"aud": "other"}, {"iss": "https://evil.test"}, {"exp": 1}, {"nonce": "x"},
                                      {"email_verified": False}])
async def test_google_rejects_tokens_not_meant_for_this_sign_in(client, google_on, monkeypatch, override):
    email = f"bad-{uuid.uuid4().hex[:8]}@example.com"
    assert (await google_login(client, monkeypatch, email, uuid.uuid4().hex, **override))["error"] == "google_failed"
    with sync_session() as db:
        assert db.scalar(select(User.id).where(User.email == email)) is None


async def test_google_requires_the_browser_that_started(client, google_on):
    start = await client.get("/v1/auth/google/start", params={"next": "//evil.test"})
    state = parse_qs(urlparse(start.headers["location"]).query)["state"][0]
    client.cookies.clear()
    done = await client.get("/v1/auth/google/callback", params={"code": "c", "state": state})
    assert done.headers["location"] == "http://localhost:3000/login?error=google_failed"
    assert google.safe_next("//evil.test") is None


async def test_google_is_off_without_credentials(client):
    assert (await client.get(PUBLIC)).json()["google"] is False
    assert "google_unavailable" in (await client.get("/v1/auth/google/start")).headers["location"]
