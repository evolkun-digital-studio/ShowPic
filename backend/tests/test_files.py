"""Same-origin file proxy (FILES_MODE=proxy): signed tokens, upload limits, byte-exact downloads."""

import time
import uuid

import jwt
import pytest

from app.core.config import settings
from app.core.errors import AppError
from app.core.filetokens import make_file_token, read_file_token
from tests.conftest import Apparel_photo, api_path, get_url, put_url, signup, upload

pytestmark = pytest.mark.asyncio(loop_scope="session")


async def sign(client, headers, content_type="image/jpeg", size=1000) -> dict:
    r = await client.post(
        "/v1/uploads/sign", headers=headers, json={"files": [{"content_type": content_type, "size": size}]}
    )
    assert r.status_code == 200, r.text
    return r.json()[0]


async def test_s3_client_timeouts_and_retries_are_bounded():
    """A failed S3 request must release a worker thread well before broker redelivery."""
    from app.core import storage

    config = storage.internal.meta.config
    assert config.connect_timeout == 5
    assert config.read_timeout == 60
    assert config.retries == {"mode": "standard", "total_max_attempts": 3}
    assert config.retries["total_max_attempts"] * (config.connect_timeout + config.read_timeout) < 3600


# ---------- tokens ----------
async def test_token_round_trip():
    key = "ws/abc/uploads/x.jpg"
    assert read_file_token(make_file_token(key, "get"), "get") == key
    assert read_file_token(make_file_token(key, "put", content_type="image/png"), "put") == key


async def test_expired_token_is_403():
    expired = jwt.encode({"k": "ws/abc/uploads/x.jpg", "p": "get", "exp": int(time.time()) - 5}, settings.jwt_secret)
    with pytest.raises(AppError) as exc:
        read_file_token(expired, "get")
    assert exc.value.status == 403


async def test_tampered_token_is_403():
    forged = jwt.encode({"k": "ws/other/uploads/x.jpg", "p": "get", "exp": int(time.time()) + 60}, "not-the-secret")
    with pytest.raises(AppError) as exc:
        read_file_token(forged, "get")
    assert exc.value.status == 403


async def test_get_token_cannot_be_used_for_put(client):
    token = make_file_token(f"ws/{uuid.uuid4()}/uploads/x.jpg", "get")
    r = await client.put(f"/v1/files/{token}", content=b"data", headers={"Content-Type": "image/jpeg"})
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "invalid_file_token"


async def test_put_token_cannot_be_used_for_get(client):
    token = make_file_token(f"ws/{uuid.uuid4()}/uploads/x.jpg", "put", content_type="image/jpeg")
    assert (await client.get(f"/v1/files/{token}")).status_code == 403


async def test_expired_token_over_http_is_403(client):
    expired = jwt.encode({"k": "ws/abc/uploads/x.jpg", "p": "get", "exp": int(time.time()) - 5}, settings.jwt_secret)
    assert (await client.get(f"/v1/files/{expired}")).status_code == 403


# ---------- uploads ----------
async def test_sign_returns_same_origin_url(client):
    h = await signup(client, f"files-{uuid.uuid4().hex[:6]}@example.com")
    signed = await sign(client, h)
    assert signed["url"].startswith(f"{settings.public_api_base.rstrip('/')}/v1/files/")
    assert "localhost" not in signed["url"] and ":9000" not in signed["url"]


async def test_put_over_max_size_is_413(client, monkeypatch):
    h = await signup(client, f"files-{uuid.uuid4().hex[:6]}@example.com")
    signed = await sign(client, h)
    monkeypatch.setattr(settings, "max_upload_bytes", 1024)

    # Declared too large
    r = await put_url(client, signed["url"], b"x" * 2048, "image/jpeg")
    assert r.status_code == 413, r.text

    # No Content-Length (chunked): the limit must hold while streaming
    async def body():
        for _ in range(4):
            yield b"x" * 512

    r = await client.put(api_path(signed["url"]), content=body(), headers={"Content-Type": "image/jpeg"})
    assert r.status_code == 413, r.text


async def test_put_wrong_content_type_is_415(client):
    h = await signup(client, f"files-{uuid.uuid4().hex[:6]}@example.com")
    signed = await sign(client, h)
    r = await put_url(client, signed["url"], b"<svg/>", "image/svg+xml")
    assert r.status_code == 415, r.text
    # An allowed type that differs from the one the link was issued for is also refused
    r = await put_url(client, signed["url"], b"png", "image/png")
    assert r.status_code == 415, r.text


async def test_get_returns_exact_uploaded_bytes(client):
    h = await signup(client, f"files-{uuid.uuid4().hex[:6]}@example.com")
    data = Apparel_photo()
    key = await upload(client, h, data)

    from app.core import storage

    r = await get_url(client, storage.presign_get(key))
    assert r.status_code == 200
    assert r.content == data
    assert r.headers["content-type"] == "image/jpeg"
    assert r.headers["cache-control"] == "private, max-age=600"


async def test_Apparel_image_urls_are_served(client):
    h = await signup(client, f"files-{uuid.uuid4().hex[:6]}@example.com")
    key = await upload(client, h, Apparel_photo())
    r = await client.post("/v1/Apparels", headers=h, json={"name": "proxy", "category": "shirt", "source_keys": [key]})
    g = (await client.get(f"/v1/Apparels/{r.json()['id']}", headers=h)).json()
    for url in (g["image_url"], g["clean_url"]):
        assert url.startswith(settings.public_api_base)
        img = await get_url(client, url)
        assert img.status_code == 200
        assert img.content[:2] == b"\xff\xd8" or img.content[:4] == b"\x89PNG"  # JPEG or PNG


async def test_missing_object_is_404(client):
    token = make_file_token(f"ws/{uuid.uuid4()}/uploads/missing.jpg", "get")
    assert (await client.get(f"/v1/files/{token}")).status_code == 404
