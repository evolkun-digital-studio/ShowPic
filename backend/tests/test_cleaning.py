"""Kept images -> metadata cleaner -> downloads serve only the clean copy (the cleaner HTTP call is mocked)."""

import io
import uuid
import zipfile

import httpx
import pytest
from PIL import Image, PngImagePlugin
from sqlalchemy import select, update

from app.core import cleaner as cleaner_client
from app.core import storage
from app.core.cleaner import CleanerError
from app.core.config import settings
from app.db.models import Output
from app.db.session import sync_session
from app.modules.shoots import cleaning
from tests.conftest import signup
from tests.test_flow import ready_Apparel

pytestmark = pytest.mark.asyncio(loop_scope="session")

PNG_SIG = b"\x89PNG\r\n\x1a\n"


def fake_clean(data: bytes, filename: str) -> bytes:
    """Stands in for the cleaner: same pixels and size, re-encoded with a marker so the copy is recognisable."""
    with Image.open(io.BytesIO(data)) as im:
        info = PngImagePlugin.PngInfo()
        info.add_text("test", "cleaned")
        buf = io.BytesIO()
        im.save(buf, "PNG", pnginfo=info)
    return buf.getvalue()


def cleaner_down(data: bytes, filename: str) -> bytes:
    raise CleanerError("cleaner unreachable: ConnectError")


@pytest.fixture
def fake_cleaner(monkeypatch):
    monkeypatch.setattr(cleaning, "clean_image", fake_clean)


async def make_shoot(client, n: int = 3):
    h = await signup(client, f"clean-{uuid.uuid4().hex[:6]}@example.com")
    g = await ready_Apparel(client, h)
    presets = (await client.get("/v1/presets", headers=h)).json()
    studio = next(p for p in presets if p["slug"] == "studio-white")
    r = await client.post(
        "/v1/shoots",
        headers={**h, "Idempotency-Key": f"clean-{uuid.uuid4().hex}"},
        json={"Apparel_id": g["id"], "preset_id": studio["id"], "num_images": n},
    )
    assert r.status_code == 201, r.text
    shoot = (await client.get(f"/v1/shoots/{r.json()['id']}", headers=h)).json()
    assert shoot["status"] == "done", shoot
    usable = [o for o in shoot["outputs"] if o["status"] in ("ready", "needs_review")]
    assert len(usable) >= 2
    return h, shoot, usable


def db_output(output_id) -> Output:
    with sync_session() as db:
        return db.get(Output, uuid.UUID(output_id))


def api_path(url: str) -> str:
    base = settings.public_api_base.rstrip("/")
    return url[len(base) :] if base and url.startswith(base + "/") else url


async def keep(client, h, shoot, o) -> dict:
    r = await client.post(f"/v1/shoots/{shoot['id']}/outputs/{o['id']}/keep", headers=h)
    assert r.status_code == 200, r.text
    return r.json()


async def test_keep_cleans_and_download_serves_clean_copy(client, fake_cleaner):
    h, shoot, usable = await make_shoot(client)
    kept, other = usable[0], usable[1]

    out = await keep(client, h, shoot, kept)  # Celery runs inline in tests: the clean task already ran
    assert out["kept"] and out["download_url"]

    row = db_output(kept["id"])
    assert row.clean_status == "clean" and row.cleaned_at is not None and row.clean_error is None
    assert row.clean_key.startswith(f"ws/{row.workspace_id}/clean/{row.shoot_id}/{row.position}-")
    assert row.clean_key != row.image_key

    fresh = (await client.get(f"/v1/shoots/{shoot['id']}", headers=h)).json()
    view = next(o for o in fresh["outputs"] if o["id"] == kept["id"])
    assert view["clean_status"] == "clean"
    assert row.image_key not in (view["download_url"] or "")  # download links never carry the raw key
    assert next(o for o in fresh["outputs"] if o["id"] == other["id"])["download_url"] is None

    r = await client.get(api_path(view["download_url"]), headers=h)
    assert r.status_code == 200, r.text
    assert r.content == storage.get_bytes(row.clean_key)
    assert r.content != storage.get_bytes(row.image_key)
    assert b"cleaned" in r.content
    cd = r.headers["content-disposition"]
    assert cd == f'attachment; filename="navy-stripe-shirt_studio-white_{row.position + 1}.png"'


async def test_download_of_unkept_output_is_403(client, fake_cleaner):
    h, shoot, usable = await make_shoot(client, n=2)
    r = await client.get(f"/v1/shoots/{shoot['id']}/outputs/{usable[0]['id']}/download", headers=h)
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "not_kept"


async def test_download_from_other_workspace_is_404(client, fake_cleaner):
    h, shoot, usable = await make_shoot(client, n=2)
    await keep(client, h, shoot, usable[0])
    stranger = await signup(client, f"stranger-{uuid.uuid4().hex[:6]}@example.com")
    r = await client.get(f"/v1/shoots/{shoot['id']}/outputs/{usable[0]['id']}/download", headers=stranger)
    assert r.status_code == 404
    r = await client.post(f"/v1/shoots/{shoot['id']}/download-zip", headers=stranger)
    assert r.status_code == 404


async def test_cleaner_down_is_503_and_never_serves_raw(client, monkeypatch):
    monkeypatch.setattr(cleaning, "clean_image", cleaner_down)
    h, shoot, usable = await make_shoot(client, n=2)
    o = usable[0]
    await keep(client, h, shoot, o)  # keeping still succeeds; the first clean attempt fails and schedules a retry
    assert db_output(o["id"]).clean_status == "cleaning"  # UI shows "Removing metadata..." during retries

    # Eager Celery raises Retry instead of re-running, so play the broker: deliver the retries 1..MAX_RETRIES
    from celery.exceptions import Retry

    from app.workers.tasks import MAX_RETRIES, clean_output

    for attempt in range(1, MAX_RETRIES):
        with pytest.raises(Retry):
            clean_output.apply(args=[o["id"]], retries=attempt)
        assert db_output(o["id"]).clean_status == "cleaning"
    assert clean_output.apply(args=[o["id"]], retries=MAX_RETRIES).get() == "failed"  # last attempt gives up

    row = db_output(o["id"])
    assert row.kept_at is not None
    assert row.clean_status == "failed" and "unreachable" in row.clean_error and row.clean_key is None

    r = await client.get(f"/v1/shoots/{shoot['id']}/outputs/{o['id']}/download", headers=h)
    assert r.status_code == 503
    assert r.json()["error"]["code"] == "cleaning_failed"
    assert PNG_SIG not in r.content and storage.get_bytes(row.image_key)[:64] not in r.content
    r = await client.post(f"/v1/shoots/{shoot['id']}/download-zip", headers=h)
    assert r.status_code == 503

    # cleaner back: the next download cleans synchronously and serves the clean copy
    monkeypatch.setattr(cleaning, "clean_image", fake_clean)
    r = await client.get(f"/v1/shoots/{shoot['id']}/outputs/{o['id']}/download", headers=h)
    assert r.status_code == 200
    row = db_output(o["id"])
    assert row.clean_status == "clean" and r.content == storage.get_bytes(row.clean_key)


async def test_zip_has_one_clean_file_per_kept_output(client, fake_cleaner):
    h, shoot, usable = await make_shoot(client, n=3)
    for o in usable[:2]:
        await keep(client, h, shoot, o)
    # one copy "missing" (e.g. kept before this feature): the zip endpoint must clean it first
    with sync_session() as db:
        db.execute(
            update(Output)
            .where(Output.id == uuid.UUID(usable[1]["id"]))
            .values(clean_status="none", clean_key=None, cleaned_at=None)
        )

    r = await client.post(f"/v1/shoots/{shoot['id']}/download-zip", headers=h)
    assert r.status_code == 200, r.text
    assert r.headers["content-disposition"] == 'attachment; filename="navy-stripe-shirt_studio-white.zip"'
    zf = zipfile.ZipFile(io.BytesIO(r.content))
    with sync_session() as db:
        rows = db.scalars(
            select(Output).where(Output.shoot_id == uuid.UUID(shoot["id"]), Output.kept_at.is_not(None))
        ).all()
    assert len(zf.namelist()) == len(rows) == 2
    for row in rows:
        assert row.clean_status == "clean"
        name = f"navy-stripe-shirt_studio-white_{row.position + 1}.png"
        assert zf.read(name) == storage.get_bytes(row.clean_key) != storage.get_bytes(row.image_key)


async def test_zip_without_kept_images_is_409(client, fake_cleaner):
    h, shoot, _ = await make_shoot(client, n=2)
    r = await client.post(f"/v1/shoots/{shoot['id']}/download-zip", headers=h)
    assert r.status_code == 409


async def test_sweep_requeues_never_cleaned_outputs(client, fake_cleaner):
    from datetime import UTC, datetime, timedelta

    from app.workers.tasks import sweep

    h, shoot, usable = await make_shoot(client, n=2)
    await keep(client, h, shoot, usable[0])
    oid = uuid.UUID(usable[0]["id"])
    with sync_session() as db:  # as if the enqueue was lost 5 minutes ago
        db.execute(
            update(Output)
            .where(Output.id == oid)
            .values(clean_status="none", clean_key=None, kept_at=datetime.now(UTC) - timedelta(minutes=5))
        )
    sweep()
    assert db_output(str(oid)).clean_status == "clean"


# ---------------------------------------------------------------- the HTTP client itself (httpx MockTransport)
def png(size=(40, 60)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, (9, 9, 9)).save(buf, "PNG")
    return buf.getvalue()


@pytest.fixture
def no_sleep(monkeypatch):
    monkeypatch.setattr(cleaner_client.time, "sleep", lambda s: None)
    monkeypatch.setattr(settings, "cleaner_token", "tok")
    monkeypatch.setattr(settings, "ai_label", "iptc")


def test_client_sends_token_and_label_and_retries_5xx(no_sleep):
    calls = []

    def handler(req: httpx.Request):
        calls.append(req)
        if len(calls) == 1:
            return httpx.Response(502)
        return httpx.Response(200, content=png(), headers={"X-Tags-Before": "9", "X-Tags-After": "2"})

    out = cleaner_client.clean_image(png(), "a.png", transport=httpx.MockTransport(handler))
    assert out[:8] == PNG_SIG and len(calls) == 2
    assert calls[0].headers["X-Cleaner-Token"] == "tok"
    assert calls[0].url.path == "/api/clean"
    assert b'name="ai_label"' in calls[0].content and b"iptc" in calls[0].content


def test_client_retries_connection_errors_then_gives_up(no_sleep):
    calls = []

    def handler(req):
        calls.append(req)
        raise httpx.ConnectError("refused")

    with pytest.raises(CleanerError, match="unreachable"):
        cleaner_client.clean_image(png(), "a.png", transport=httpx.MockTransport(handler))
    assert len(calls) == 1 + cleaner_client.RETRIES


def test_client_does_not_retry_4xx(no_sleep):
    calls = []

    def handler(req):
        calls.append(req)
        return httpx.Response(401)

    with pytest.raises(CleanerError, match="401"):
        cleaner_client.clean_image(png(), "a.png", transport=httpx.MockTransport(handler))
    assert len(calls) == 1


def test_client_rejects_resized_or_broken_output(no_sleep):
    with pytest.raises(CleanerError, match="size"):
        cleaner_client.clean_image(
            png((40, 60)), "a.png", transport=httpx.MockTransport(lambda r: httpx.Response(200, content=png((41, 60))))
        )
    with pytest.raises(CleanerError, match="unreadable"):
        cleaner_client.clean_image(
            png(), "a.png", transport=httpx.MockTransport(lambda r: httpx.Response(200, content=b"not an image"))
        )
