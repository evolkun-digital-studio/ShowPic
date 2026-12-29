"""CMS image slots for the studio screens: admin upload/reset, public list and serve."""

import uuid

import pytest

from tests.conftest import Apparel_photo, signup, admin_headers

pytestmark = pytest.mark.asyncio(loop_scope="session")


async def test_upload_list_serve_and_reset(client):
    headers = await admin_headers(client)
    slot = f"test-{uuid.uuid4().hex[:8]}"
    data = Apparel_photo(size=(300, 400))

    r = await client.put(f"/v1/admin/homepage/images/{slot}", headers=headers, files={"file": ("a.jpg", data, "image/jpeg")})
    assert r.status_code == 200, r.text

    listed = (await client.get("/v1/homepage/images")).json()
    assert slot in listed and isinstance(listed[slot], int)

    served = await client.get(f"/v1/homepage/images/{slot}")
    assert served.status_code == 200
    assert served.content == data
    assert served.headers["content-type"] == "image/jpeg"

    r = await client.delete(f"/v1/admin/homepage/images/{slot}", headers=headers)
    assert r.status_code == 200
    assert slot not in (await client.get("/v1/homepage/images")).json()
    assert (await client.get(f"/v1/homepage/images/{slot}")).status_code == 404


async def test_non_admin_cannot_upload(client):
    headers = await signup(client, f"user-{uuid.uuid4().hex[:8]}@example.com")
    r = await client.put("/v1/admin/homepage/images/home-canvas", headers=headers, files={"file": ("a.jpg", Apparel_photo(), "image/jpeg")})
    assert r.status_code == 403


async def test_rejects_bad_slot_and_bad_file(client):
    headers = await admin_headers(client)
    r = await client.put("/v1/admin/homepage/images/Bad..Slot", headers=headers, files={"file": ("a.jpg", Apparel_photo(), "image/jpeg")})
    assert r.status_code == 404
    r = await client.put("/v1/admin/homepage/images/home-canvas", headers=headers, files={"file": ("a.jpg", b"not an image", "image/jpeg")})
    assert r.status_code == 400
