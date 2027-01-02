"""Shared fixtures and helpers. Imported by conftest.py only after the test-database guard has passed; test files
keep importing these names from tests.conftest."""

import io
import os
import uuid

import httpx
import pytest
from PIL import Image, ImageDraw
from sqlalchemy import text

from alembic import command
from alembic.config import Config
from app.core import storage
from app.core.config import settings
from app.db.session import sync_engine
from app.workers.celery_app import app as celery_app
from tests.db_guard import refuse_non_test_database

celery_app.conf.task_always_eager = True
celery_app.conf.task_eager_propagates = True

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture(scope="session", autouse=True)
def database():
    # Again, against the URL the engine actually uses (settings may also come from a .env file)
    refuse_non_test_database(sync_engine.url.render_as_string(hide_password=False), settings.database_url)
    with sync_engine.begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public;"))
    cfg = Config(os.path.join(HERE, "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(HERE, "alembic"))
    command.upgrade(cfg, "head")
    from app.scripts.seed import main as seed

    seed()
    try:
        storage.internal.create_bucket(Bucket=settings.s3_bucket)
    except Exception:
        pass
    yield


@pytest.fixture(autouse=True)
def _mock_garment_vision(monkeypatch):
    """All integration tests use explicit vision fixtures and never call paid providers."""
    from app.ai import garment_analysis
    from app.workers import garment_analysis as worker
    from tests.vision_fixtures import mock_infer
    monkeypatch.setattr(settings, "garment_vision_model", "test-vision")
    monkeypatch.setattr(garment_analysis, "infer", mock_infer)
    # Do not let a cached observation cross a test's provider override.
    monkeypatch.setattr(worker, "_infer_cached", lambda images, workspace, details=False:
                        garment_analysis.infer(images, details=details))


@pytest.fixture(autouse=True)
def _no_real_metadata_cleaner(monkeypatch):
    """Keeping an image enqueues the clean task (inline in tests); never call a real cleaner service from tests.
    tests/test_cleaning.py overrides this per test."""
    from app.modules.shoots import cleaning

    monkeypatch.setattr(cleaning, "clean_image", lambda data, filename: data)


@pytest.fixture(autouse=True)
def _functional_qa_mask(request, monkeypatch):
    """Workflow tests use synthetic rectangles/provider images, not a segmentation benchmark.

    Preserve real QA mathematics and all processing tools; replace only the unrelated output-mask
    model in state/credit/export tests. Dedicated mask/quality/reference tests keep their own setup.
    This fixture is never imported by the application or claimed as neural inference evidence.
    """
    module = request.module.__name__.split('.')[-1]
    workflow = module.startswith('test_tool_') or module in {
        'test_flow', 'test_cleaning', 'test_credit_state', 'test_outbox_leases',
        'test_dataset_export', 'test_ledger', 'test_files', 'test_previews', 'test_garment_back',
    }
    if module == 'test_generation_speed':
        workflow = request.node.originalname in {
            'test_retry_only_below_the_retry_threshold', 'test_inputs_sent_at_the_configured_size_and_format',
            'test_partials_show_while_rendering_and_are_replaced', 'test_failed_try_never_leaves_a_partial_frame',
        }
    if module == 'test_image_quality' and request.node.originalname == (
            'test_download_serves_the_lossless_master_by_default_and_a_444_jpeg_on_request'):
        workflow = True
    if workflow:
        from app.ai import imaging
        monkeypatch.setattr(imaging, 'output_Apparel_mask',
                            lambda image, category: (imaging.Apparel_mask(image), 'synthetic_workflow_fixture'))


@pytest.fixture
async def client():
    from app.main import app

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        yield c


def Apparel_photo(colour=(20, 40, 120), size=(1200, 1600)) -> bytes:
    """A navy 'shirt' with a white stripe and some texture on a light background."""
    img = Image.new("RGB", size, (240, 240, 238))
    d = ImageDraw.Draw(img)
    w, h = size
    d.rectangle([w * 0.2, h * 0.15, w * 0.8, h * 0.85], fill=colour)
    d.rectangle([w * 0.2, h * 0.45, w * 0.8, h * 0.5], fill=(250, 250, 250))
    for x in range(int(w * 0.2), int(w * 0.8), 12):
        d.line([(x, h * 0.15), (x, h * 0.85)], fill=tuple(min(255, c + 25) for c in colour))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=92)
    return buf.getvalue()


async def signup(client, email: str, brand: str = "Test Brand") -> dict:
    r = await client.post("/v1/auth/signup", json={"email": email, "password": "password123", "brand_name": brand})
    assert r.status_code == 201, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


async def admin_from_user(client, website_headers: dict) -> dict:
    """Grant the site role in the test database, then use the separate admin login."""
    from app.db.models import User
    from app.db.session import sync_session

    me = (await client.get("/v1/auth/me", headers=website_headers)).json()
    with sync_session() as db:
        db.get(User, uuid.UUID(me["user_id"])).site_role = "admin"
    response = await client.post("/v1/admin/auth/login", json={"email": me["email"], "password": "password123"})
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


async def admin_headers(client) -> dict:
    website_headers = await signup(client, f"site-admin-{uuid.uuid4().hex[:8]}@example.com")
    return await admin_from_user(client, website_headers)


async def upload(client, headers, data: bytes, content_type="image/jpeg") -> str:
    r = await client.post(
        "/v1/uploads/sign", headers=headers, json={"files": [{"content_type": content_type, "size": len(data)}]}
    )
    assert r.status_code == 200, r.text
    signed = r.json()[0]
    put = await put_url(client, signed["url"], data, content_type)
    assert put.status_code in (200, 204), put.text
    return signed["key"]


def api_path(url: str) -> str:
    """A same-origin file URL ("/api/v1/files/...") as the path the ASGI test client serves ("/v1/files/...")."""
    base = settings.public_api_base.rstrip("/")
    return url[len(base) :] if base and url.startswith(base + "/") else url


async def put_url(client, url: str, data: bytes, content_type: str):
    if url.startswith("http"):  # FILES_MODE=presigned: straight to S3
        async with httpx.AsyncClient() as raw:
            return await raw.put(url, content=data, headers={"Content-Type": content_type})
    return await client.put(api_path(url), content=data, headers={"Content-Type": content_type})


async def get_url(client, url: str):
    if url.startswith("http"):
        async with httpx.AsyncClient() as raw:
            return await raw.get(url)
    return await client.get(api_path(url))
