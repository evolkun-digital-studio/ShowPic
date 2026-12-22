"""Integration tests run against real Postgres + Redis + S3 (MinIO in Docker). Celery runs tasks inline.

docker compose run --rm -e DATABASE_URL=... api pytest     (see README)
"""

import os

os.environ.setdefault("ENVIRONMENT", "test")
os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://studio:studio@localhost:5432/studio_test")
os.environ.setdefault("SYNC_DATABASE_URL", "postgresql+psycopg://studio:studio@localhost:5432/studio_test")
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/5")
os.environ.setdefault("BROKER_URL", "redis://localhost:6379/6")
os.environ.setdefault("S3_BUCKET", "studio-test")
os.environ["OPENAI_API_KEY"] = ""  # always the mock provider in tests
os.environ["SIGNUP_FREE_CREDITS"] = "20"
os.environ.setdefault("FILES_MODE", "proxy")  # browser file access through /v1/files (same-origin)

import io  # noqa: E402

import httpx  # noqa: E402
import pytest  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402
from sqlalchemy import text  # noqa: E402

from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from app.core import storage  # noqa: E402
from app.core.config import settings  # noqa: E402
from app.db.session import sync_engine  # noqa: E402
from app.workers.celery_app import app as celery_app  # noqa: E402

celery_app.conf.task_always_eager = True
celery_app.conf.task_eager_propagates = True

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture(scope="session", autouse=True)
def database():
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
def _no_real_metadata_cleaner(monkeypatch):
    """Keeping an image enqueues the clean task (inline in tests); never call a real cleaner service from tests.
    tests/test_cleaning.py overrides this per test."""
    from app.modules.shoots import cleaning

    monkeypatch.setattr(cleaning, "clean_image", lambda data, filename: data)


@pytest.fixture(autouse=True)
def _drain_unpublished_outbox():
    """Tests that deliberately leave outbox rows unpublished (broker down, enqueue suppressed) must not leave them
    behind: the API sheds new shoots once the oldest unpublished generation job is too old (backpressure)."""
    yield
    with sync_engine.begin() as conn:
        conn.execute(text("UPDATE job_outbox SET published_at = now() WHERE published_at IS NULL"))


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
